"""Player-prop line shopping (props_v1). Same discipline as the game-line system:
timestamped pulls, explicit run states, insert-once paper bets, CLV vs the close.

Fair price: for one (market, player, line), every book quoting BOTH Over and Under is
de-vigged (Shin). Fair for a candidate book = Pinnacle's if Pinnacle quotes that exact line,
else the median of the OTHER books (leave-one-out), requiring >= min_consensus_books.
Odds rows store outcome as "Player Name|Over" so the shared odds table can hold props.
"""
import datetime as dt, hashlib, json, os, statistics as st
from collections import defaultdict
import requests
from . import db
from .collector import parse_t, iso, utcnow
from .strategy import devig, dec

LIVE = 'https://api.the-odds-api.com/v4/sports/americanfootball_nfl/events/{eid}/odds'
HIST = 'https://api.the-odds-api.com/v4/historical/sports/americanfootball_nfl/events/{eid}/odds'
CODE_VERSION = 'props-collector-v1'
STAT = {'player_pass_yds': 'passing_yards', 'player_rush_yds': 'rushing_yards',
        'player_reception_yds': 'receiving_yards', 'player_receptions': 'receptions'}

def rows_from_event(e, run_id, fetched):
    for b in e.get('bookmakers', []):
        for m in b.get('markets', []):
            for o in m.get('outcomes', []):
                if o.get('description') is None or o.get('point') is None or o['name'] not in ('Over', 'Under'):
                    continue
                yield (run_id, fetched, e['id'], e['commence_time'], e['home_team'], e['away_team'], b['key'],
                       m.get('last_update', b.get('last_update')), m['key'], f"{o['description']}|{o['name']}",
                       float(o['point']), int(o['price']))

def fetch_live(api_key, cfg, eid):
    r = requests.get(LIVE.format(eid=eid), timeout=30, params={'apiKey': api_key, 'regions': cfg['regions'],
                     'markets': ','.join(cfg['markets']), 'oddsFormat': 'american', 'dateFormat': 'iso'})
    return r.status_code, (r.json() if r.status_code == 200 else None), r.headers

def fetch_hist(api_key, cfg, eid, when, tries=5):
    import time
    for i in range(tries):
        r = requests.get(HIST.format(eid=eid), timeout=60, params={'apiKey': api_key, 'regions': cfg['regions'],
                         'markets': ','.join(cfg['markets']), 'oddsFormat': 'american', 'dateFormat': 'iso',
                         'date': iso(when)})
        if r.status_code not in (429, 500, 502, 503, 504):
            break
        time.sleep(2 ** i)
    if r.status_code != 200:
        return r.status_code, None, None, r.headers
    p = r.json()
    return 200, parse_t(p['timestamp']), p.get('data'), r.headers

def record_pass(con, results, now, note=''):
    """results: list of (event_id, http_status, event_json_or_None, headers). One `runs` row per pass."""
    run_id = now.strftime('%Y%m%dT%H%M%SZ') + '-p' + hashlib.sha1(note.encode()).hexdigest()[:5]
    ok = [x for x in results if x[1] == 200 and x[2]]
    failed = [x for x in results if x[1] != 200]
    n_rows = 0; books = set()
    for eid, _, e, _ in ok:
        rows = list(rows_from_event(e, run_id, iso(now)))
        books |= {r[6] for r in rows}
        con.executemany('INSERT OR IGNORE INTO odds VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', rows)
        n_rows += len(rows)
    if not results:
        status, reason = 'NO_GAMES_EXPECTED', 'no events in props window'
    elif not ok or n_rows == 0:
        status, reason = 'DATA_SOURCE_FAILURE', f'{len(failed)} HTTP failures, {n_rows} prop quotes'
    elif failed or len(books) < 3:
        status, reason = 'DEGRADED', f'{len(failed)} failed events; {len(books)} books'
    else:
        status, reason = 'OK', ''
    hdr = results[-1][3] if results else {}
    con.execute('INSERT INTO runs (run_id, started_utc, finished_utc, status, reason, http_status, n_events, n_books, '
                'sharp_present, credits_remaining, credits_used, raw_path, raw_sha256, code_version) '
                'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (run_id, iso(now), iso(utcnow()), status, (note + '; ' + reason).strip('; '),
                 200 if ok else (failed[0][1] if failed else None), len(ok), len(books), 0,
                 (hdr or {}).get('x-requests-remaining'), (hdr or {}).get('x-requests-used'), None, None, CODE_VERSION))
    con.commit()
    return run_id, status

def book_probs(rows):
    """rows: (book, market, outcome 'Player|Side', point, price). -> {(market, player, point): {book: p_over}}"""
    q = defaultdict(dict)
    for book, m, o, pt, pr in rows:
        player, side = o.rsplit('|', 1)
        q[(m, player, pt, book)][side] = pr
    out = defaultdict(dict)
    for (m, player, pt, book), sides in q.items():
        if 'Over' in sides and 'Under' in sides:
            out[(m, player, pt)][book] = devig({'o': sides['Over'], 'u': sides['Under']}, 'shin')['o']
    return out

def fair_over(probs_by_book, exclude, sharp, min_books):
    if sharp in probs_by_book and sharp != exclude:
        return probs_by_book[sharp]
    others = [p for b, p in probs_by_book.items() if b != exclude]
    return st.median(others) if len(others) >= min_books else None

def decide(con, rules, run_id, now):
    S, ver = rules['strategy'], rules['rules_version']
    rows = con.execute("SELECT event_id, commence_utc, home, away, book, book_last_update, market, outcome, point, price "
                       "FROM odds WHERE run_id=?", (run_id,)).fetchall()
    by_event = defaultdict(list)
    for r in rows:
        by_event[r[0]].append(r)
    new = checked = 0
    for eid, rs in by_event.items():
        mins = (parse_t(rs[0][1]) - now).total_seconds() / 60
        if not (S['decide_min_minutes_before_kickoff'] <= mins <= S['decide_max_hours_before_kickoff'] * 60):
            continue
        checked += 1
        probs = book_probs([(r[4], r[6], r[7], r[8], r[9]) for r in rs])
        fresh = {(r[4], r[6], r[7], r[8]): r for r in rs
                 if r[5] and (now - parse_t(r[5])).total_seconds() / 60 <= S['max_quote_age_min']}
        best = {}
        for (m, player, pt), pb in probs.items():
            for book in pb:
                if book not in S['soft_books']:
                    continue
                f = fair_over(pb, book, S['sharp_book'], S['min_consensus_books'])
                if f is None:
                    continue
                for side, p in (('Over', f), ('Under', 1 - f)):
                    r = fresh.get((book, m, f'{player}|{side}', pt))
                    if not r:
                        continue
                    ev = p * dec(r[9]) - 1
                    k = (m, player, side)
                    if S['min_ev'] <= ev <= S['max_ev'] and (k not in best or ev > best[k][0]):
                        best[k] = (ev, p, r)
        for (m, player, side), (ev, p, r) in best.items():
            bet_id = hashlib.sha256(f'{ver}|{eid}|{m}|{player}|{side}'.encode()).hexdigest()[:16]
            cur = con.execute(
                "INSERT OR IGNORE INTO paper_bets (bet_id, rules_version, decided_utc, decision_run_id, event_id, "
                "commence_utc, home, away, market, outcome, point, book, price, fair_prob, ev, sharp_age_min, stake_units) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (bet_id, ver, iso(now), run_id, eid, r[1], r[2], r[3], m, f'{player}|{side}', r[8], r[4], r[9],
                 round(p, 5), round(ev, 5), None, S['stake_units']))
            new += cur.rowcount
    con.execute("INSERT INTO strategy_runs VALUES (?,?,?,?,?,?,?)",
                (iso(now), ver, run_id, 'BETS_LOGGED' if new else 'NO_BET', '', checked, new))
    con.commit()
    return new

def compute_clv(con, rules, now):
    S, ver, gap_max = rules['strategy'], rules['rules_version'], rules['clv']['max_close_gap_min']
    todo = con.execute("SELECT bet_id, event_id, commence_utc, market, outcome, point, price, book FROM paper_bets "
                       "WHERE clv_status IS NULL AND commence_utc <= ? AND rules_version=?", (iso(now), ver)).fetchall()
    for bet_id, eid, ko, m, o, pt, price, book in todo:
        last = con.execute("SELECT o.run_id, MAX(o.fetched_utc) FROM odds o JOIN runs r ON r.run_id=o.run_id "
                           "WHERE o.event_id=? AND o.market=? AND o.fetched_utc < ? AND r.status IN ('OK','DEGRADED')",
                           (eid, m, ko)).fetchone()
        if not last or last[0] is None:
            con.execute("UPDATE paper_bets SET clv_status='CLOSE_MISSING' WHERE bet_id=?", (bet_id,)); continue
        run_id, t = last
        gap = (parse_t(ko) - parse_t(t)).total_seconds() / 60
        player, side = o.rsplit('|', 1)
        rows = con.execute("SELECT book, market, outcome, point, price FROM odds WHERE run_id=? AND event_id=? AND market=? "
                           "AND outcome LIKE ?", (run_id, eid, m, player.replace('%', '') + '|%')).fetchall()
        pb = book_probs(rows).get((m, player, pt), {})
        f = fair_over(pb, None, S['sharp_book'], S['min_consensus_books'])
        if gap > gap_max:
            st_, fp, ev = 'CLOSE_UNRELIABLE', None, None
        elif f is None:
            st_, fp, ev = 'CLOSE_POINT_MOVED', None, None
        else:
            fp = f if side == 'Over' else 1 - f
            st_, ev = 'CLV_OK', round(fp * dec(price) - 1, 5)
        con.execute("UPDATE paper_bets SET close_run_id=?, close_gap_min=?, close_point=?, close_fair_prob=?, clv_ev=?, "
                    "clv_status=? WHERE bet_id=?", (run_id, round(gap, 1), pt if f is not None else None, fp, ev, st_, bet_id))
    con.commit()
    return len(todo)

def norm_name(s):
    import re, unicodedata
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
    s = re.sub(r"[^a-z ]", '', s.replace('-', ' '))
    return ' '.join(w for w in s.split() if w not in ('jr', 'sr', 'ii', 'iii', 'iv', 'v'))

def settle(con, stats, game_map, now):
    """stats: {(nflverse_game_id, norm_name): {stat_col: value}}; game_map: {event_id: nflverse_game_id}."""
    n = 0; unmatched = 0
    for bet_id, eid, m, o, pt, price, stake in con.execute(
            "SELECT bet_id, event_id, market, outcome, point, price, stake_units FROM paper_bets "
            "WHERE result IS NULL AND market LIKE 'player_%'").fetchall():
        gid = game_map.get(eid)
        if not gid:
            continue
        player, side = o.rsplit('|', 1)
        s = stats.get((gid, norm_name(player)))
        if s is None:
            unmatched += 1; continue
        val = s[STAT[m]]
        diff = (val - pt) * (1 if side == 'Over' else -1)
        res = 'WIN' if diff > 0 else ('LOSS' if diff < 0 else 'PUSH')
        pnl = {'WIN': stake * (dec(price) - 1), 'LOSS': -stake, 'PUSH': 0.0}[res]
        con.execute("UPDATE paper_bets SET result=?, pnl_units=?, settled_utc=? WHERE bet_id=?",
                    (res, round(pnl, 4), iso(now), bet_id))
        n += 1
    con.commit()
    return n, unmatched

def live_pass(con, rules, api_key, now=None, fetch=fetch_live):
    """Collect props for events kicking off within the window, then decide + CLV."""
    now = now or utcnow()
    S, C = rules['strategy'], rules['collector']
    evs = con.execute("SELECT DISTINCT event_id FROM odds WHERE market='h2h' AND commence_utc > ? AND commence_utc <= ?",
                      (iso(now), iso(now + dt.timedelta(hours=S['decide_max_hours_before_kickoff'])))).fetchall()
    results = []
    for (eid,) in evs:
        try:
            status, data, hdr = fetch(api_key, C, eid)
        except Exception as ex:
            status, data, hdr = 0, None, {}
        results.append((eid, status, data, hdr))
    run_id, status = record_pass(con, results, now, 'live props')
    new = decide(con, rules, run_id, now) if status in ('OK', 'DEGRADED') else 0
    compute_clv(con, rules, now)
    return {'run_id': run_id, 'status': status, 'events': len(evs), 'new_bets': new}

if __name__ == '__main__':
    rules = json.load(open(os.environ.get('PROPS_RULES', 'rules_props_v1.json')))
    con = db.connect(os.environ.get('DB', 'data/odds.sqlite'))
    print(json.dumps(live_pass(con, rules, os.environ.get('ODDS_API_KEY'))))
