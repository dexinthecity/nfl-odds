"""Settle prop paper bets from nflverse weekly player stats.
Usage: python -m oddsbot.props_settle DB games.csv stats_*.parquet"""
import datetime as dt, sys
from . import db, props, props_backtest

if __name__ == '__main__':
    con = db.connect(sys.argv[1])
    gm = props_backtest.game_map(con, sys.argv[2])
    stats = props_backtest.load_stats(sys.argv[3:])
    n, unmatched = props.settle(con, stats, gm, dt.datetime.now(dt.timezone.utc))
    print(f'props settled {n}; unmatched player names {unmatched}; events mapped {len(gm)}')
