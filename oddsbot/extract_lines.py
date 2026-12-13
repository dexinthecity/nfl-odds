"""Extract Pinnacle lines at fixed offsets before kickoff from backtest chunk DBs (no API credits).
Usage: python -m oddsbot.extract_lines out.csv chunk1.sqlite ...
Each row: one event x one offset (72h, 48h, 24h, close). Snapshot = latest one at or before
kickoff - offset, so a row never contains information from after that moment."""
import csv, sqlite3, sys, datetime as dt
from .collector import parse_t, iso

OFFSETS = {'72h': 72 * 60, '48h': 48 * 60, '24h': 24 * 60, 'close': 0}

def extract(paths, out):
    seen = set()
    w = csv.writer(open(out, 'w', newline=''))
    w.writerow(['event_id', 'commence_utc', 'home', 'away', 'offset', 'snapshot_utc', 'mins_before',
                'home_spread', 'home_spread_price', 'away_spread_price', 'home_ml', 'away_ml',
                'total', 'over_price', 'under_price'])
    for p in paths:
        con = sqlite3.connect(p)
        evs = con.execute("SELECT DISTINCT event_id, commence_utc, home, away FROM odds WHERE book='pinnacle'").fetchall()
        for eid, ko, home, away in evs:
            if eid in seen:
                continue
            seen.add(eid)
            for name, off in OFFSETS.items():
                cutoff = iso(parse_t(ko) - dt.timedelta(minutes=off)) if off else ko
                snap = con.execute("SELECT MAX(fetched_utc) FROM odds WHERE event_id=? AND book='pinnacle' "
                                   "AND fetched_utc < ?" if not off else
                                   "SELECT MAX(fetched_utc) FROM odds WHERE event_id=? AND book='pinnacle' "
                                   "AND fetched_utc <= ?", (eid, cutoff)).fetchone()[0]
                if not snap:
                    continue
                q = {(m, o): (pt, pr) for m, o, pt, pr in con.execute(
                    "SELECT market, outcome, point, price FROM odds WHERE event_id=? AND book='pinnacle' AND fetched_utc=?",
                    (eid, snap))}
                hs = q.get(('spreads', home)); as_ = q.get(('spreads', away))
                hm = q.get(('h2h', home)); am = q.get(('h2h', away))
                ov = q.get(('totals', 'Over')); un = q.get(('totals', 'Under'))
                w.writerow([eid, ko, home, away, name, snap,
                            round((parse_t(ko) - parse_t(snap)).total_seconds() / 60),
                            hs[0] if hs else '', hs[1] if hs else '', as_[1] if as_ else '',
                            hm[1] if hm else '', am[1] if am else '',
                            ov[0] if ov else '', ov[1] if ov else '', un[1] if un else ''])
    return len(seen)

if __name__ == '__main__':
    print('events', extract(sys.argv[2:], sys.argv[1]))
