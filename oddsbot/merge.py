"""Merge per-chunk backtest DBs into one and print the combined report + season split.
Usage: python -m oddsbot.merge out.sqlite chunk1.sqlite chunk2.sqlite ...
Bets are de-duplicated by bet_id. If two chunks logged the same bet, the copy with a CLV_OK close wins."""
import json, os, sys
from . import db, report, backtest

def merge(out, paths):
    con = db.connect(out)
    for i, p in enumerate(paths):
        con.execute(f"ATTACH DATABASE ? AS c{i}", (p,))
        con.execute(f"INSERT OR IGNORE INTO runs SELECT * FROM c{i}.runs")
        con.execute(f"INSERT OR IGNORE INTO paper_bets SELECT * FROM c{i}.paper_bets WHERE clv_status='CLV_OK'")
        con.commit()
    for i, p in enumerate(paths):
        con.execute(f"INSERT OR IGNORE INTO paper_bets SELECT * FROM c{i}.paper_bets")
        con.commit()
    for i in range(len(paths)):
        con.execute(f"DETACH DATABASE c{i}")
    return con

if __name__ == '__main__':
    rules = json.load(open(os.environ.get('RULES', 'rules_v1.json')))
    con = merge(sys.argv[1], sys.argv[2:])
    st = dict(con.execute("SELECT status, COUNT(*) FROM runs GROUP BY status").fetchall())
    md, verdict = report.build(con, rules)
    print(md)
    print(f"\n## Snapshot pulls\n- {st}")
    print("\n## By season\n```\n" + json.dumps(backtest.season_split(con), indent=1) + "\n```")
