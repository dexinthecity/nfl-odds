"""Line-shopping paper strategy (frozen by rules_v1.json).

Fair probability = Pinnacle quote with vig removed. A soft-book price is a candidate when
EV = fair_prob * decimal_price - 1 is between min_ev and max_ev, both quotes are fresh,
and kickoff is inside the decision window. The first qualifying price per
(rules_version, event, market, outcome) is locked; later runs never overwrite it.
If the newest collector run is not usable, the decision run is logged as
DATA_SOURCE_FAILURE (or DATA_STALE) and no bets are made. That is not the same as NO_BET.
"""
import datetime as dt, hashlib, json, os
from collections import defaultdict
from . import db
from .collector import parse_t, iso, utcnow

def dec(a):
    return 1 + a / 100 if a > 0 else 1 + 100 / abs(a)

def devig(prices, method='multiplicative'):
    """Remove the vig. prices: {outcome_key: american}. Returns {outcome_key: prob}.
    multiplicative: scale implied probs to sum to 1 (overstates longshots).
    shin: Shin (1993) model; assigns more of the margin to longshots."""
    inv = {k: 1 / dec(v) for k, v in prices.items()}
    s = sum(inv.values())
    if method == 'multiplicative' or s <= 1:
        return {k: v / s for k, v in inv.items()}
    if method != 'shin':
        raise ValueError(method)
    def probs(z):
        return {k: ((z * z + 4 * (1 - z) * v * v / s) ** 0.5 - z) / (2 * (1 - z)) for k, v in inv.items()}
    lo, hi = 0.0, 0.5
    for _ in range(100):              # bisection: find z with probabilities summing to 1
        z = (lo + hi) / 2
        if sum(probs(z).values()) > 1:
            lo = z
        else:
            hi = z
    p = probs((lo + hi) / 2)
    t = sum(p.values())
    return {k: v / t for k, v in p.items()}

def okey(market, outcome, point):
    """Key that identifies the same bet across books. Spreads/totals must match the point exactly."""
    return (market, outcome, None if market == 'h2h' else float(point))

def fair_probs(quotes, method='multiplicative'):
    """quotes: list of (market, outcome, point, price) from the sharp book for one event.
    Pairs the two sides of each market/line and de-vigs them."""
    groups = defaultdict(dict)
    for m, o, pt, pr in quotes:
        if m == 'h2h':
            g = ('h2h',)
        elif m == 'spreads':
            g = ('spreads', abs(float(pt)))
        else:
            g = ('totals', float(pt))
        groups[g][okey(m, o, pt)] = pr
    out = {}
    for g, prices in groups.items():
        if len(prices) == 2:          # need both sides, otherwise no fair price
            if g[0] == 'spreads' and sum(k[2] for k in prices) != 0:
                continue              # sides must be +x / -x of the same line
            out.update(devig(prices, method))
    return out

def latest_usable_run(con):
    return con.execute("SELECT run_id, started_utc, status FROM runs ORDER BY started_utc DESC LIMIT 1").fetchone()

def decide(con, rules, now=None):
    now = now or utcnow()
    S, ver, sharp = rules['strategy'], rules['rules_version'], rules['collector']['sharp_book']
    log = dict(decided_utc=iso(now), rules_version=ver, data_run_id=None, status=None, reason='',
               n_events_checked=0, n_new_bets=0)
    last = latest_usable_run(con)
    if last is None:
        log.update(status='DATA_SOURCE_FAILURE', reason='no collector runs')
    elif last[2] not in ('OK', 'DEGRADED'):
        log.update(status='DATA_SOURCE_FAILURE', data_run_id=last[0], reason=f'latest collector run is {last[2]}')
    elif (now - parse_t(last[1])).total_seconds() / 60 > S['max_data_age_min']:
        log.update(status='DATA_STALE', data_run_id=last[0], reason='latest run older than max_data_age_min')
    else:
        run_id = last[0]
        log['data_run_id'] = run_id
        rows = con.execute("SELECT event_id, commence_utc, home, away, book, book_last_update, market, outcome, point, price "
                           "FROM odds WHERE run_id=?", (run_id,)).fetchall()
        by_event = defaultdict(list)
        for r in rows:
            by_event[r[0]].append(r)
        new = 0
        for eid, rs in by_event.items():
            ko = parse_t(rs[0][1])
            mins = (ko - now).total_seconds() / 60
            if not (S['decide_min_minutes_before_kickoff'] <= mins <= S['decide_max_hours_before_kickoff'] * 60):
                continue
            log['n_events_checked'] += 1
            sq = [r for r in rs if r[4] == sharp]
            if not sq:
                continue
            sharp_age = (now - parse_t(sq[0][5])).total_seconds() / 60
            if sharp_age > S['max_sharp_age_min']:
                continue
            fair = fair_probs([(r[6], r[7], r[8], r[9]) for r in sq], S['devig'])
            best = {}
            for r in rs:
                if r[4] not in S['soft_books'] or r[6] not in S.get('bet_markets', ['h2h', 'spreads', 'totals']):
                    continue
                if (now - parse_t(r[5])).total_seconds() / 60 > S['max_soft_age_min']:
                    continue
                k = okey(r[6], r[7], r[8])
                if k not in fair:
                    continue
                ev = fair[k] * dec(r[9]) - 1
                if S['min_ev'] <= ev <= S['max_ev'] and (k not in best or ev > best[k][0]):
                    best[k] = (ev, r)
            for k, (ev, r) in best.items():
                bet_id = hashlib.sha256(f'{ver}|{eid}|{k[0]}|{k[1]}'.encode()).hexdigest()[:16]
                cur = con.execute(
                    "INSERT OR IGNORE INTO paper_bets (bet_id, rules_version, decided_utc, decision_run_id, event_id, "
                    "commence_utc, home, away, market, outcome, point, book, price, fair_prob, ev, sharp_age_min, stake_units) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (bet_id, ver, iso(now), run_id, eid, r[1], r[2], r[3], r[6], r[7], r[8], r[4], r[9],
                     round(fair[k], 5), round(ev, 5), round(sharp_age, 1), S['stake_units']))
                new += cur.rowcount
        log.update(status='BETS_LOGGED' if new else 'NO_BET', n_new_bets=new)
    cols = ','.join(log)
    con.execute(f'INSERT INTO strategy_runs ({cols}) VALUES ({",".join("?" * len(log))})', list(log.values()))
    con.commit()
    return log

if __name__ == '__main__':
    rules = json.load(open(os.environ.get('RULES', 'rules_v1.json')))
    print(json.dumps(decide(db.connect(os.environ.get('DB', 'data/odds.sqlite')), rules)))
