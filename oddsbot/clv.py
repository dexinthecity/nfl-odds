"""Closing-line value and settlement for paper bets.

Close = last usable collector run with a Pinnacle quote for the event BEFORE kickoff.
clv_ev = close_fair_prob * decimal(bet price) - 1   (expected value judged by the closing market)
clv_status:
  CLV_OK            close found within max_close_gap_min of kickoff, same line available
  CLOSE_UNRELIABLE  last sharp snapshot too long before kickoff (missed capture) - excluded from gate
  CLOSE_POINT_MOVED spread/total line moved; same-point close price unavailable - excluded, counted
  CLOSE_MISSING     no sharp snapshot at all
Missed snapshots are never back-filled after the fact.
"""
import json, os, sys
import requests
from . import db
from .collector import parse_t, iso, utcnow
from .strategy import fair_probs, okey, dec

SCORES = 'https://api.the-odds-api.com/v4/sports/americanfootball_nfl/scores'

def compute_clv(con, rules, now=None):
    now = now or utcnow()
    sharp, gap_max = rules['collector']['sharp_book'], rules['clv']['max_close_gap_min']
    todo = con.execute("SELECT bet_id, event_id, commence_utc, market, outcome, point, price FROM paper_bets "
                       "WHERE clv_status IS NULL AND commence_utc <= ? AND rules_version=?",
                       (iso(now), rules['rules_version'])).fetchall()
    for bet_id, eid, ko, m, o, pt, price in todo:
        last = con.execute(
            "SELECT o.run_id, MAX(o.fetched_utc) FROM odds o JOIN runs r ON r.run_id=o.run_id "
            "WHERE o.event_id=? AND o.book=? AND o.fetched_utc < ? AND r.status IN ('OK','DEGRADED')",
            (eid, sharp, ko)).fetchone()
        if not last or last[0] is None:
            con.execute("UPDATE paper_bets SET clv_status='CLOSE_MISSING' WHERE bet_id=?", (bet_id,))
            continue
        run_id, t = last
        gap = (parse_t(ko) - parse_t(t)).total_seconds() / 60
        q = con.execute("SELECT market, outcome, point, price FROM odds WHERE run_id=? AND event_id=? AND book=?",
                        (run_id, eid, sharp)).fetchall()
        fair = fair_probs(q, rules['strategy']['devig'])
        k = okey(m, o, pt)
        close_pt = next((r[2] for r in q if r[0] == m and r[1] == o), None)
        if gap > gap_max:
            st, fp, ev = 'CLOSE_UNRELIABLE', fair.get(k), None
        elif k not in fair:
            st, fp, ev = 'CLOSE_POINT_MOVED', None, None
        else:
            st, fp = 'CLV_OK', fair[k]
            ev = round(fp * dec(price) - 1, 5)
        con.execute("UPDATE paper_bets SET close_run_id=?, close_gap_min=?, close_point=?, close_fair_prob=?, "
                    "clv_ev=?, clv_status=? WHERE bet_id=?",
                    (run_id, round(gap, 1), close_pt, fp, ev, st, bet_id))
    con.commit()
    return len(todo)

def grade(market, outcome, point, home, away, hs, as_):
    if market == 'h2h':
        mine, theirs = (hs, as_) if outcome == home else (as_, hs)
        diff = mine - theirs
    elif market == 'spreads':
        mine, theirs = (hs, as_) if outcome == home else (as_, hs)
        diff = mine - theirs + point
    else:
        diff = (hs + as_ - point) * (1 if outcome == 'Over' else -1)
    return 'WIN' if diff > 0 else ('LOSS' if diff < 0 else 'PUSH')

def settle(con, scores, now=None):
    """scores: Odds API /scores payload. Only completed games are settled."""
    now = now or utcnow()
    done = {}
    for e in scores:
        if e.get('completed') and e.get('scores'):
            s = {x['name']: int(x['score']) for x in e['scores']}
            done[e['id']] = (s[e['home_team']], s[e['away_team']])
    n = 0
    for bet_id, eid, m, o, pt, price, home, away, stake in con.execute(
            "SELECT bet_id, event_id, market, outcome, point, price, home, away, stake_units "
            "FROM paper_bets WHERE result IS NULL").fetchall():
        if eid not in done:
            continue
        hs, as_ = done[eid]
        res = grade(m, o, pt, home, away, hs, as_)
        pnl = {'WIN': stake * (dec(price) - 1), 'LOSS': -stake, 'PUSH': 0.0}[res]
        con.execute("UPDATE paper_bets SET home_score=?, away_score=?, result=?, pnl_units=?, settled_utc=? WHERE bet_id=?",
                    (hs, as_, res, round(pnl, 4), iso(now), bet_id))
        n += 1
    con.commit()
    return n

if __name__ == '__main__':
    rules = json.load(open(os.environ.get('RULES', 'rules_v1.json')))
    con = db.connect(os.environ.get('DB', 'data/odds.sqlite'))
    print('clv computed for', compute_clv(con, rules))
    key = os.environ.get('ODDS_API_KEY')
    if key:
        r = requests.get(SCORES, params={'apiKey': key, 'daysFrom': 3, 'dateFormat': 'iso'}, timeout=30)
        if r.status_code != 200:
            print('SCORES DATA_SOURCE_FAILURE', r.status_code); sys.exit(1)
        print('settled', settle(con, r.json()))
