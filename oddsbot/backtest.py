"""Historical replay of lineshop_v1 using The Odds API historical snapshots.

The same collector/strategy/CLV code runs as live, with "now" set to each snapshot's own
timestamp, so a decision can only see odds that existed at that moment.

Snapshot plan per distinct kickoff time K:
  decision snapshots at K-72h, -48h, -24h, -12h, -6h, -3h, -2h, -1h, -30m, -15m
  closing snapshots at K-5m and K-1m
Cost: 10 credits x markets x regions per snapshot (60 with the default rules).

Usage:
  python -m oddsbot.backtest --games games.csv --from 2022-09-01 --to 2026-12-12 --dry-run
  python -m oddsbot.backtest --games games.csv --from 2022-09-01 --to 2026-12-12 --max-credits 400000
Resumable: snapshots already in the DB are skipped, so a run cut off by the budget can continue.
games.csv = nflverse games file (github.com/nflverse/nfldata/blob/master/data/games.csv).
"""
import argparse, csv, datetime as dt, json, os, statistics as st, time
from concurrent.futures import ThreadPoolExecutor
import requests
from zoneinfo import ZoneInfo
from . import db, collector, strategy, clv, report
from .collector import iso, parse_t

HIST = 'https://api.the-odds-api.com/v4/historical/sports/americanfootball_nfl/odds'
OFFSETS_MIN = [72 * 60, 48 * 60, 24 * 60, 12 * 60, 6 * 60, 180, 120, 60, 30, 15, 5, 1]

TEAMS = {'ARI': 'Arizona Cardinals', 'ATL': 'Atlanta Falcons', 'BAL': 'Baltimore Ravens', 'BUF': 'Buffalo Bills',
         'CAR': 'Carolina Panthers', 'CHI': 'Chicago Bears', 'CIN': 'Cincinnati Bengals', 'CLE': 'Cleveland Browns',
         'DAL': 'Dallas Cowboys', 'DEN': 'Denver Broncos', 'DET': 'Detroit Lions', 'GB': 'Green Bay Packers',
         'HOU': 'Houston Texans', 'IND': 'Indianapolis Colts', 'JAX': 'Jacksonville Jaguars', 'KC': 'Kansas City Chiefs',
         'LV': 'Las Vegas Raiders', 'LAC': 'Los Angeles Chargers', 'LA': 'Los Angeles Rams', 'MIA': 'Miami Dolphins',
         'MIN': 'Minnesota Vikings', 'NE': 'New England Patriots', 'NO': 'New Orleans Saints', 'NYG': 'New York Giants',
         'NYJ': 'New York Jets', 'PHI': 'Philadelphia Eagles', 'PIT': 'Pittsburgh Steelers', 'SF': 'San Francisco 49ers',
         'SEA': 'Seattle Seahawks', 'TB': 'Tampa Bay Buccaneers', 'TEN': 'Tennessee Titans', 'WAS': 'Washington Commanders'}

def load_games(path, start, end):
    et = ZoneInfo('America/New_York')
    out = []
    for r in csv.DictReader(open(path)):
        if not (start <= r['gameday'] <= end) or r['game_type'] not in ('REG', 'WC', 'DIV', 'CON', 'SB'):
            continue
        ko = dt.datetime.strptime(f"{r['gameday']} {r['gametime']}", '%Y-%m-%d %H:%M').replace(tzinfo=et)
        out.append({'ko': ko.astimezone(dt.timezone.utc), 'home': TEAMS[r['home_team']], 'away': TEAMS[r['away_team']],
                    'hs': r['home_score'], 'as': r['away_score'], 'season': int(r['season'])})
    return out

def snapshot_times(games):
    ts = {g['ko'] - dt.timedelta(minutes=m) for g in games for m in OFFSETS_MIN}
    return sorted(t.replace(second=0, microsecond=0) for t in ts)

def fetch_snapshot(api_key, cfg, when, tries=5):
    import time
    for i in range(tries):
        r = requests.get(HIST, timeout=60, params={'apiKey': api_key, 'regions': cfg['regions'], 'markets': cfg['markets'],
                                               'oddsFormat': 'american', 'dateFormat': 'iso', 'date': iso(when)})
        if r.status_code not in (429, 500, 502, 503, 504):
            break
        time.sleep(2 ** i)
    if r.status_code != 200:
        return r.status_code, None, r.content, r.headers
    p = r.json()
    return 200, parse_t(p['timestamp']), json.dumps(p['data']).encode(), r.headers

def fetch_with_retry(key, cfg, when, tries=6):
    for i in range(tries):
        try:
            res = fetch_snapshot(key, cfg, when)
        except requests.RequestException as ex:
            res = (599, None, str(ex).encode(), {})
        if res[0] not in (429, 500, 502, 503, 504, 599):
            return res
        time.sleep(min(30, 2 ** i))
    return res

def prefetch(snaps, get, workers):
    """Download snapshots in parallel (network-bound). Replay itself stays strictly sequential."""
    cache = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for when, res in zip(snaps, ex.map(get, snaps)):
            cache[when] = res
    return cache

def replay(con, rules, snaps, get, max_credits, log=print):
    """get(when) -> (status, snapshot_time, body_bytes, headers). Injected so it can be tested offline."""
    cfg = rules['collector']
    per = 10 * len(cfg['markets'].split(',')) * len(cfg['regions'].split(','))
    # only successful pulls count as done; failed snapshots are retried on resume
    done = {r[0].split(';')[0] for r in con.execute(
        "SELECT reason FROM runs WHERE reason LIKE 'requested %' AND status IN ('OK','DEGRADED','NO_GAMES_EXPECTED')")}
    spent = 0
    for when in snaps:
        tag = f'requested {iso(when)}'
        if tag in done:
            continue
        if spent + per > max_credits:
            log(f'budget reached after {spent} credits; rerun to resume'); break
        status, snap_t, body, headers = get(when)
        spent += per
        now = snap_t or when
        fetcher = lambda k, r, m, b=body, s=status, h=headers: (s, b, h)
        rec = collector.run(cfg, con, os.environ.get('RAW_DIR', 'data/bt_raw'), 'historical', fetcher, now=now)
        note = f"{tag}; snapshot {iso(now)}" + (f"; {rec['reason']}" if rec['reason'] else '')
        con.execute("UPDATE runs SET reason=? WHERE run_id=?", (note, rec['run_id'])); con.commit()
        if rec['status'] in ('OK', 'DEGRADED'):
            strategy.decide(con, rules, now=now)
    return spent

def settle_from_games(con, games):
    payload = []
    for g in games:
        if g['hs'] == '' or g['as'] == '':
            continue
        for (eid,) in con.execute("SELECT DISTINCT event_id FROM paper_bets WHERE home=? AND away=? AND "
                                  "abs(julianday(commence_utc) - julianday(?)) < 0.5",
                                  (g['home'], g['away'], iso(g['ko']))).fetchall():
            payload.append({'id': eid, 'completed': True, 'home_team': g['home'], 'away_team': g['away'],
                            'scores': [{'name': g['home'], 'score': g['hs']}, {'name': g['away'], 'score': g['as']}]})
    return clv.settle(con, payload)

def season_split(con):
    rows = con.execute("SELECT commence_utc, clv_status, clv_ev, result, pnl_units FROM paper_bets").fetchall()
    out = {}
    for ko, cs, ev, res, pnl in rows:
        t = parse_t(ko); s = t.year if t.month >= 8 else t.year - 1
        d = out.setdefault(s, {'bets': 0, 'clv': [], 'pnl': 0.0, 'risked': 0})
        d['bets'] += 1
        if cs == 'CLV_OK': d['clv'].append(ev)
        if res: d['pnl'] += pnl; d['risked'] += res != 'PUSH'
    return {s: {'bets': d['bets'], 'clv_ok': len(d['clv']),
                'mean_clv%': round(100 * st.mean(d['clv']), 2) if d['clv'] else None,
                'roi%': round(100 * d['pnl'] / d['risked'], 1) if d['risked'] else None}
            for s, d in sorted(out.items())}

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--games', required=True); ap.add_argument('--from', dest='start', required=True)
    ap.add_argument('--to', dest='end', required=True); ap.add_argument('--max-credits', type=int, default=100000)
    ap.add_argument('--dry-run', action='store_true'); ap.add_argument('--workers', type=int, default=12)
    a = ap.parse_args()
    rules = json.load(open(os.environ.get('RULES', 'rules_v1.json')))
    games = load_games(a.games, a.start, a.end); snaps = snapshot_times(games)
    per = 10 * len(rules['collector']['markets'].split(',')) * len(rules['collector']['regions'].split(','))
    print(f'{len(games)} games, {len(snaps)} snapshots, ~{len(snaps) * per:,} credits total')
    if a.dry_run:
        raise SystemExit
    con = db.connect(os.environ.get('DB', 'data/backtest.sqlite'))   # never mixed with the live paper DB
    key = os.environ['ODDS_API_KEY']
    # only successful pulls count as done; failed snapshots are retried on resume
    done = {r[0].split(';')[0] for r in con.execute(
        "SELECT reason FROM runs WHERE reason LIKE 'requested %' AND status IN ('OK','DEGRADED','NO_GAMES_EXPECTED')")}
    todo = [w for w in snaps if f'requested {iso(w)}' not in done][: a.max_credits // per]
    t0 = time.time()
    cache = prefetch(todo, lambda w: fetch_with_retry(key, rules['collector'], w), a.workers)
    print(f'fetched {len(cache)} snapshots in {time.time() - t0:.0f}s')
    spent = replay(con, rules, todo, lambda w: cache[w], a.max_credits)
    clv.compute_clv(con, rules, now=dt.datetime.now(dt.timezone.utc))
    print('settled', settle_from_games(con, games), '| credits this run', spent)
    md, verdict = report.build(con, rules)
    print(md); print('\nBy season:', json.dumps(season_split(con), indent=1))
