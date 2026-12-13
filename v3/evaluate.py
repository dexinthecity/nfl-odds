"""v3 evaluation.  python -m v3.evaluate dev|holdout  (needs V3_DATA with pbp_*.parquet,
games.csv and pinnacle_lines.csv). 'dev' looks only at 2017-2021 vs closing lines.
'holdout' applies frozen rules_v3 to 2022-2026 vs Pinnacle 48h lines."""
import json, os, sys, hashlib
import numpy as np, pandas as pd
from statistics import NormalDist
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from v3.features import build
from oddsbot.strategy import devig, dec
from oddsbot.clv import adjust_to_point
from oddsbot.backtest import TEAMS

D = os.environ.get('V3_DATA', '/home/claude/v3data')
RULES = json.load(open(os.path.join(os.path.dirname(__file__), '..', 'rules_v3.json')))
M, S = RULES['model'], RULES['strategy']
N = NormalDist()

def walk_forward(g, seasons):
    out = []
    for s in seasons:
        tr = g[(g.season >= 2016) & (g.season < s) & g.result.notna()]
        te = g[g.season == s].copy()
        X = np.c_[np.ones(len(tr)) * (1 - tr.neutral), tr[M['features']].values]
        w, *_ = np.linalg.lstsq(X, tr.result.values, rcond=None)
        te['pred'] = np.c_[np.ones(len(te)) * (1 - te.neutral), te[M['features']].values] @ w
        te['coef'] = [np.round(w, 2).tolist()] * len(te)
        out.append(te)
    return pd.concat(out)

def boot(x, n=2000):
    r = np.random.default_rng(0); x = np.asarray(x)
    m = [r.choice(x, len(x)).mean() for _ in range(n)]
    return np.percentile(m, [2.5, 97.5])

def dev(g):
    d = walk_forward(g, RULES['dev_seasons']); d = d[d.result.notna()]
    print('coefs (last fit) [hfa, epa, qb, rest, neutral]:', d.coef.iloc[-1])
    for s, x in d.groupby('season'):
        print(s, 'MAE model %.2f  close line %.2f  blend %.2f' % (
            np.abs(x.result - x.pred).mean(), np.abs(x.result - x.spread_line).mean(),
            np.abs(x.result - (x.pred + x.spread_line) / 2).mean()))
    print('ALL MAE model %.3f close %.3f | corr(pred,line) %.3f' % (
        np.abs(d.result - d.pred).mean(), np.abs(d.result - d.spread_line).mean(), np.corrcoef(d.pred, d.spread_line)[0, 1]))
    e = d.pred - d.spread_line
    for T in (1.5, 2.5, 3.5):
        b = d[np.abs(e) >= T]; home = (b.pred > b.spread_line)
        cov = np.where(home, b.result - b.spread_line, b.spread_line - b.result)
        dec_ = cov[cov != 0]
        print(f'  ATS vs close |edge|>={T}: n={len(dec_)} win%={100*(dec_>0).mean():.1f} (52.4% = breakeven at -110)')

def lines():
    l = pd.read_csv(os.path.join(D, 'pinnacle_lines.csv'))
    inv = {v: k for k, v in TEAMS.items()}
    l['home_team'] = l.home.map(inv); l['away_team'] = l.away.map(inv)
    l['gameday_utc'] = pd.to_datetime(l.commence_utc)
    e = l[(l.offset == '48h') & (l.mins_before <= S['decision_max_mins_before'])]
    c = l[(l.offset == 'close') & (l.mins_before <= S['close_max_mins_before'])]
    cols = ['event_id', 'home_team', 'away_team', 'gameday_utc', 'home_spread', 'home_spread_price', 'away_spread_price']
    return e[cols].merge(c[['event_id', 'home_spread', 'home_spread_price', 'away_spread_price']],
                         on='event_id', suffixes=('_e', '_c'))

def holdout(g):
    print('rules sha', hashlib.sha256(open(os.path.join(os.path.dirname(__file__), '..', 'rules_v3.json'), 'rb').read()).hexdigest()[:16])
    d = walk_forward(g, RULES['holdout_seasons'])
    d['ko'] = pd.to_datetime(d.gameday + ' ' + d.gametime).dt.tz_localize('America/New_York').dt.tz_convert('UTC')
    L = lines()
    m = d.merge(L, on=['home_team', 'away_team'])
    m = m[(m.gameday_utc - m.ko).abs() < pd.Timedelta('12h')].dropna(subset=['home_spread_e', 'home_spread_c'])
    m['early_exp'] = -m.home_spread_e          # expected home margin implied by 48h line
    m['close_exp'] = -m.home_spread_c
    done = m[m.result.notna()]
    print(f'matched games: {len(m)} (settled {len(done)})')
    print('MAE  model %.3f | 48h line %.3f | close %.3f' % (np.abs(done.result - done.pred).mean(),
          np.abs(done.result - done.early_exp).mean(), np.abs(done.result - done.close_exp).mean()))
    # line movement test: does the line move toward the model between 48h and close?
    mv = done.close_exp - done.early_exp; e = done.pred - done.early_exp
    print('corr(model edge vs 48h line, line move to close) %.3f' % np.corrcoef(e, mv)[0, 1])
    rows = []
    for r in m.itertuples():
        edge = r.pred - r.early_exp
        if abs(edge) < S['min_edge_points']:
            continue
        home = edge > 0
        pt = r.home_spread_e if home else -r.home_spread_e
        price = r.home_spread_price_e if home else r.away_spread_price_e
        fair_c = devig({'h': r.home_spread_price_c, 'a': r.away_spread_price_c}, S['devig'])
        pc = fair_c['h'] if home else fair_c['a']
        cpt = r.home_spread_c if home else -r.home_spread_c
        p_at_pt = adjust_to_point('spreads', 'x', cpt, pc, pt) if cpt != pt else pc
        clv = p_at_pt * dec(price) - 1
        if pd.isna(r.result):
            res = None; pnl = None
        else:
            cov = (r.result + r.home_spread_e) if home else (-r.result - r.home_spread_e)
            res = 'P' if cov == 0 else ('W' if cov > 0 else 'L')
            pnl = 0.0 if res == 'P' else (dec(price) - 1 if res == 'W' else -1.0)
        rows.append((r.season, r.game_id, round(edge, 1), pt, price, round(clv, 4), res, pnl,
                     round((r.close_exp - r.early_exp) * (1 if home else -1), 1)))
    b = pd.DataFrame(rows, columns=['season', 'game_id', 'edge', 'point', 'price', 'clv', 'res', 'pnl', 'pts_moved_our_way'])
    s = b[b.res.notna() & (b.res != 'P')]
    lo, hi = boot(b.clv)
    print(f'\nBETS (|edge|>={S["min_edge_points"]}): n={len(b)}  mean CLV {100*b.clv.mean():.2f}%  CI [{100*lo:.2f}, {100*hi:.2f}]'
          f'  avg pts moved our way {b.pts_moved_our_way.mean():+.2f}')
    print(f'  settled {len(s)}: win% {100*(s.res=="W").mean():.1f}  ROI {100*s.pnl.mean():+.1f}%')
    per = b.groupby('season').agg(n=('clv', 'size'), clv=('clv', 'mean'), moved=('pts_moved_our_way', 'mean'))
    per['roi'] = s.groupby('season').pnl.mean()
    print((per.assign(clv=100 * per.clv, roi=100 * per.roi)).round(2).to_string())
    for T in (1.5, 3.5, 5.0):
        bb = m[np.abs(m.pred - m.early_exp) >= T]
        print(f'  sensitivity |edge|>={T}: n={len(bb)}')
    G = RULES['promotion_gate']
    gate = {'model MAE < 48h line MAE': np.abs(done.result - done.pred).mean() < np.abs(done.result - done.early_exp).mean(),
            f'bets >= {G["min_bets"]}': len(b) >= G['min_bets'], 'CLV CI lower > 0': lo > 0,
            f'positive CLV in >= {G["min_positive_clv_seasons"]} seasons': (per.clv > 0).sum() >= G['min_positive_clv_seasons']}
    print('\nGATE:', {k: bool(v) for k, v in gate.items()}, '->', 'PASS' if all(gate.values()) else 'PAPER ONLY')
    b.to_csv(os.path.join(D, 'v3_holdout_bets.csv'), index=False)
    return b

if __name__ == '__main__':
    g = build(os.path.join(D, 'games.csv'), D, M)
    dev(g) if sys.argv[1] == 'dev' else holdout(g)
