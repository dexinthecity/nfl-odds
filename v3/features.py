"""v3 features: leakage-safe EPA team ratings + QB adjustment, computed strictly from games
played BEFORE each game. Inputs: nflverse play-by-play parquet files + nflverse games.csv.

Per-game summaries (from pbp, garbage time removed: in-game wp outside 5-95% dropped):
  off_epa  = offense EPA/play (pass + run)      def_epa = EPA/play allowed
  qb_epa   = EPA/dropback for each QB (passer/scrambler id)
Ratings are exponentially weighted (ALPHA per game) and regressed toward league mean
between seasons (CARRY). QB ratings are shrunk toward replacement level by K_QB dropbacks.
All parameters are fixed a priori in rules_v3.json; none are tuned on holdout seasons.
Note: the starting QB comes from games.csv (who actually started). That is usually known
before a 48h decision, but a late QB change would make this slightly optimistic.
"""
import glob, os
import numpy as np, pandas as pd

def load_pbp(folder):
    cols = ['game_id', 'season', 'week', 'season_type', 'game_date', 'home_team', 'away_team', 'posteam',
            'defteam', 'play_type', 'epa', 'wp', 'qb_dropback', 'id']
    parts = [pd.read_parquet(f, columns=cols) for f in sorted(glob.glob(os.path.join(folder, 'pbp_*.parquet')))]
    p = pd.concat(parts, ignore_index=True)
    p = p[p.play_type.isin(['pass', 'run']) & p.epa.notna() & p.posteam.notna()]
    p = p[(p.wp >= 0.05) & (p.wp <= 0.95)]
    return p

def game_summaries(p):
    team = (p.groupby(['game_id', 'season', 'game_date', 'posteam', 'defteam'])
              .agg(off_epa=('epa', 'mean'), plays=('epa', 'size')).reset_index())
    db = p[p.qb_dropback == 1]
    teamqb = db.groupby(['game_id', 'posteam']).agg(team_db_epa=('epa', 'mean'), dropbacks=('epa', 'size')).reset_index()
    qb = (db[db.id.notna()].groupby(['game_id', 'season', 'game_date', 'posteam', 'id'])
            .agg(qb_epa=('epa', 'mean'), qb_db=('epa', 'size')).reset_index())
    team = team.merge(teamqb, on=['game_id', 'posteam'], how='left')
    return team, qb

def norm_team(t):
    return {'OAK': 'LV', 'SD': 'LAC', 'STL': 'LA', 'LAR': 'LA'}.get(t, t)

def build(games_csv, pbp_folder, R):
    """Return games dataframe with pre-game features. R = rules_v3['model'] params."""
    p = load_pbp(pbp_folder)
    for c in ('home_team', 'away_team', 'posteam', 'defteam'):
        p[c] = p[c].map(norm_team)
    team, qb = game_summaries(p)
    g = pd.read_csv(games_csv)
    g = g[g.game_type.isin(['REG', 'WC', 'DIV', 'CON', 'SB']) & (g.season >= p.season.min())].copy()
    for c in ('home_team', 'away_team'):
        g[c] = g[c].map(norm_team)
    g = g.sort_values(['gameday', 'gametime', 'game_id']).reset_index(drop=True)
    lg_off = team.groupby('season').off_epa.mean().to_dict()
    lg_db = team.groupby('season').team_db_epa.mean().to_dict()
    repl = qb[qb.qb_db >= 10].groupby('season').qb_epa.quantile(R['qb_replacement_pct']).to_dict()

    off, dfn, tqb = {}, {}, {}             # team ratings (deviation from league mean)
    qbr, qbn = {}, {}                      # QB rating (EWMA deviation) and dropback count
    season_seen = None
    team_idx = team.set_index(['game_id', 'posteam'])
    qb_by_game = {k: v for k, v in qb.groupby('game_id')}
    A, C, K = R['alpha'], R['carry'], R['k_qb']
    rows = []
    for r in g.itertuples():
        if r.season != season_seen:
            off = {t: v * C for t, v in off.items()}; dfn = {t: v * C for t, v in dfn.items()}
            tqb = {t: v * C for t, v in tqb.items()}
            season_seen = r.season
        h, a = r.home_team, r.away_team
        def qb_val(pid, season):
            base = repl.get(season, repl.get(season - 1, -0.15)) - lg_db.get(season, lg_db.get(season - 1, 0.0))
            if not isinstance(pid, str) or pid not in qbr:
                return base
            n = qbn[pid]
            return (n * qbr[pid] + K * base) / (n + K)
        hq, aq = qb_val(r.home_qb_id, r.season), qb_val(r.away_qb_id, r.season)
        rows.append({'game_id': r.game_id,
                     'h_off': off.get(h, 0.0), 'h_def': dfn.get(h, 0.0), 'a_off': off.get(a, 0.0), 'a_def': dfn.get(a, 0.0),
                     # QB delta: starter today vs what the team's recent passing rating already assumes
                     'h_qb_delta': hq - tqb.get(h, 0.0), 'a_qb_delta': aq - tqb.get(a, 0.0)})
        # ---- update AFTER recording pre-game features (no leakage) ----
        if pd.isna(r.result):
            continue
        for t, o in ((h, a), (a, h)):
            if (r.game_id, t) not in team_idx.index:
                continue
            s = team_idx.loc[(r.game_id, t)]
            s = s.iloc[0] if isinstance(s, pd.DataFrame) else s
            lo = lg_off.get(r.season, 0.0)
            off[t] = (1 - A) * off.get(t, 0.0) + A * (s.off_epa - lo)
            dfn[o] = (1 - A) * dfn.get(o, 0.0) + A * (s.off_epa - lo)     # what opponent allowed
            if not pd.isna(s.team_db_epa):
                tqb[t] = (1 - A) * tqb.get(t, 0.0) + A * (s.team_db_epa - lg_db.get(r.season, 0.0))
        for q in qb_by_game.get(r.game_id, pd.DataFrame()).itertuples():
            dev = q.qb_epa - lg_db.get(r.season, 0.0)
            w = min(1.0, A * q.qb_db / 35.0)                               # weight by volume
            qbr[q.id] = (1 - w) * qbr.get(q.id, dev) + w * dev if q.id in qbr else dev
            qbn[q.id] = qbn.get(q.id, 0) + q.qb_db          # career dropbacks: shrink only small samples
    f = pd.DataFrame(rows)
    g = g.merge(f, on='game_id')
    P, D = R['plays_per_team'], R['dropbacks_per_team']
    # expected EPA margin in points: my offense vs their defense, minus the reverse, plus QB deltas
    g['epa_margin'] = P * ((g.h_off + g.a_def) - (g.a_off + g.h_def))
    g['qb_margin'] = D * (g.h_qb_delta - g.a_qb_delta)
    g['rest_diff'] = (g.home_rest - g.away_rest).clip(-7, 7)
    g['neutral'] = (g.location == 'Neutral').astype(int)
    return g
