"""Recompute CLV on existing backtest chunk DBs with the current CLV code (no API credits).
Usage: RULES=rules_v2.json python -m oddsbot.recompute chunk1.sqlite chunk2.sqlite ...
Decisions and prices are untouched; only close/CLV columns are rewritten."""
import datetime as dt, json, os, sys
from . import db, clv

if __name__ == '__main__':
    rules = json.load(open(os.environ.get('RULES', 'rules_v1.json')))
    for p in sys.argv[1:]:
        con = db.connect(p)
        con.execute("UPDATE paper_bets SET close_run_id=NULL, close_gap_min=NULL, close_point=NULL, "
                    "close_fair_prob=NULL, clv_ev=NULL, clv_status=NULL WHERE rules_version=?", (rules['rules_version'],))
        n = clv.compute_clv(con, rules, now=dt.datetime.now(dt.timezone.utc))
        print(p, 'recomputed', n, dict(con.execute("SELECT clv_status, COUNT(*) FROM paper_bets GROUP BY 1").fetchall()))
