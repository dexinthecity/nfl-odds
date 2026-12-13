"""Historical replay of props_v1. Events come from the game-line backtest's Pinnacle lines file
(stable Odds API event ids). Snapshots per event at kickoff minus 24h, 12h, 6h, 3h, 1h, 30m, 15m, 1m.
Cost: 10 x 4 markets x 1 region = 40 credits per snapshot (~320 per game).
Usage: python -m oddsbot.props_backtest --lines pinnacle_lines.csv --from 2023-09-01 --to 2023-11-15 --max-credits 60000"""
import argparse, csv, datetime as dt, json, os
from . import db, props
from .collector import parse_t, iso

OFFSETS_MIN = [24 * 60, 12 * 60, 6 * 60, 180, 60, 30, 15, 1]

def events(lines_csv, start, end):
    ev = {}
    for r in csv.DictReader(open(lines_csv)):
        if start <= r['commence_utc'][:10] <= end:
            ev[r['event_id']] = (r['commence_utc'], r['home'], r['away'])
    return ev

def replay(con, rules, evs, get, max_credits, log=print):
    per = 10 * len(rules['collector']['markets']) * len(rules['collector']['regions'].split(','))
    done = {r[0].split(';')[0] for r in con.execute(
        "SELECT reason FROM runs WHERE code_version=? AND status IN ('OK','DEGRADED','NO_GAMES_EXPECTED')", (props.CODE_VERSION,))}
    spent = 0
    for eid, (ko, home, away) in sorted(evs.items(), key=lambda x: x[1][0]):
        for off in OFFSETS_MIN:
            when = parse_t(ko) - dt.timedelta(minutes=off)
            tag = f'requested {eid} {iso(when)}'
            if tag in done:
                continue
            if spent + per > max_credits:
                log(f'budget reached after {spent} credits; rerun to resume'); return spent
            status, snap_t, data, hdr = get(eid, when)
            spent += per
            now = snap_t or when
            run_id, st = props.record_pass(con, [(eid, status, data, hdr)], now, tag)
            if st in ('OK', 'DEGRADED'):
                props.decide(con, rules, run_id, now)
    return spent

def load_stats(paths):
    import pandas as pd
    s = pd.concat([pd.read_parquet(p, columns=['game_id', 'player_display_name', 'passing_yards', 'rushing_yards',
                                               'receiving_yards', 'receptions']) for p in paths])
    return {(r.game_id, props.norm_name(r.player_display_name)):
            {'passing_yards': r.passing_yards, 'rushing_yards': r.rushing_yards,
             'receiving_yards': r.receiving_yards, 'receptions': r.receptions}
            for r in s.dropna(subset=['game_id', 'player_display_name']).fillna(0).itertuples()}

def game_map(con, games_csv):
    from .backtest import TEAMS
    inv = {v: k for k, v in TEAMS.items()}
    g = {}
    for r in csv.DictReader(open(games_csv)):
        g.setdefault((r['home_team'], r['away_team']), []).append((r['gameday'], r['game_id']))
    out = {}
    for eid, ko, home, away in con.execute("SELECT DISTINCT event_id, commence_utc, home, away FROM paper_bets"):
        cands = g.get((inv.get(home), inv.get(away)), [])
        d0 = parse_t(ko)
        best = [gid for day, gid in cands if abs((dt.date.fromisoformat(day) - d0.date()).days) <= 1]
        if best:
            out[eid] = best[0]
    return out

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--lines', required=True); ap.add_argument('--from', dest='start', required=True)
    ap.add_argument('--to', dest='end', required=True); ap.add_argument('--max-credits', type=int, default=60000)
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    rules = json.load(open(os.environ.get('PROPS_RULES', 'rules_props_v1.json')))
    evs = events(a.lines, a.start, a.end)
    per = 10 * len(rules['collector']['markets'])
    print(f'{len(evs)} events, {len(evs) * len(OFFSETS_MIN)} snapshots, ~{len(evs) * len(OFFSETS_MIN) * per:,} credits')
    if a.dry_run:
        raise SystemExit
    con = db.connect(os.environ.get('DB', 'props_chunk.sqlite'))
    key = os.environ['ODDS_API_KEY']
    spent = replay(con, rules, evs, lambda eid, w: props.fetch_hist(key, rules['collector'], eid, w), a.max_credits)
    props.compute_clv(con, rules, dt.datetime.now(dt.timezone.utc))
    print('credits this run', spent, dict(con.execute("SELECT status, COUNT(*) FROM runs GROUP BY 1").fetchall()))
