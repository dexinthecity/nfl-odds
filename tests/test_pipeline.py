import datetime as dt, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import pytest
from oddsbot import db, collector, strategy, clv, report
from oddsbot.collector import iso

RULES = json.load(open(os.path.join(os.path.dirname(__file__), '..', 'rules_v1.json')))
T0 = dt.datetime(2026, 12, 13, 15, 0, tzinfo=dt.timezone.utc)
KO = T0 + dt.timedelta(hours=3)

def bk(key, t, h2h=None, spreads=None, totals=None):
    markets = []
    if h2h: markets.append({'key': 'h2h', 'outcomes': [{'name': 'Green Bay Packers', 'price': h2h[0]}, {'name': 'Buffalo Bills', 'price': h2h[1]}]})
    if spreads: markets.append({'key': 'spreads', 'outcomes': [{'name': 'Green Bay Packers', 'price': spreads[1], 'point': spreads[0]},
                                                               {'name': 'Buffalo Bills', 'price': spreads[2], 'point': -spreads[0]}]})
    if totals: markets.append({'key': 'totals', 'outcomes': [{'name': 'Over', 'price': totals[1], 'point': totals[0]},
                                                             {'name': 'Under', 'price': totals[2], 'point': totals[0]}]})
    return {'key': key, 'title': key, 'last_update': iso(t - dt.timedelta(minutes=5)), 'markets': markets}

def slate(t, pin_h2h=(-150, 130), pin_tot=(44.5, -110, -110), sharp=True):
    books = [bk('draftkings', t, (-170, 150), (-3, 100, -120), (44.5, 115, -140)),
             bk('fanduel', t, (-160, 135), (-3, 105, -125), (44.5, -110, -110)),
             bk('betmgm', t, (-155, 130), (-2.5, 100, -120), (44.5, -110, -110)),
             bk('williamhill_us', t, (-155, 130), (-3, -110, -110), (44.5, -180, 140))]
    if sharp:
        books.append(bk('pinnacle', t, pin_h2h, (-3, -105, -115), pin_tot))
    return [{'id': 'evt1', 'sport_key': 'americanfootball_nfl', 'commence_time': iso(KO),
             'home_team': 'Green Bay Packers', 'away_team': 'Buffalo Bills', 'bookmakers': books}]

def fetcher_for(payload, status=200):
    return lambda k, r, m: (status, json.dumps(payload).encode(), {'x-requests-remaining': '19000', 'x-requests-used': '6'})

@pytest.fixture
def con(tmp_path):
    return db.connect(str(tmp_path / 't.sqlite'))

def collect(con, tmp_path, t, payload, status=200, key='k'):
    return collector.run(RULES['collector'], con, str(tmp_path / 'raw'), key, fetcher_for(payload, status), now=t)

def test_ok_run_and_bets(con, tmp_path):
    rec = collect(con, tmp_path, T0, slate(T0))
    assert rec['status'] == 'OK' and rec['raw_sha256'] and os.path.exists(rec['raw_path'])
    log = strategy.decide(con, RULES, now=T0 + dt.timedelta(minutes=2))
    assert log['status'] == 'BETS_LOGGED'
    bets = con.execute("SELECT market, outcome, point, book, price, round(ev,4) FROM paper_bets ORDER BY market").fetchall()
    # DK Bills +150 vs fair 42.0% -> +5.0% EV; DK Over 44.5 +115 vs fair 50% -> +7.5%
    # Caesars Under +140 (+20% EV) rejected as a bad quote; BetMGM -2.5 has no matching sharp line
    assert bets == [('h2h', 'Buffalo Bills', None, 'draftkings', 150, 0.0504),
                    ('totals', 'Over', 44.5, 'draftkings', 115, 0.075)]
    # same decision rerun never re-logs or overwrites
    assert strategy.decide(con, RULES, now=T0 + dt.timedelta(minutes=4))['n_new_bets'] == 0

def test_empty_response_with_games_expected_is_failure_not_nobet(con, tmp_path):
    collect(con, tmp_path, T0, slate(T0))
    rec = collect(con, tmp_path, T0 + dt.timedelta(minutes=30), [])
    assert rec['status'] == 'DATA_SOURCE_FAILURE'
    log = strategy.decide(con, RULES, now=T0 + dt.timedelta(minutes=31))
    assert log['status'] == 'DATA_SOURCE_FAILURE' and log['n_new_bets'] == 0

def test_empty_response_off_day(con, tmp_path):
    assert collect(con, tmp_path, T0, [])['status'] == 'NO_GAMES_EXPECTED'

def test_http_error_and_missing_key(con, tmp_path):
    assert collect(con, tmp_path, T0, {'message': 'bad key'}, status=401)['status'] == 'DATA_SOURCE_FAILURE'
    rec = collect(con, tmp_path, T0, slate(T0), key=None)
    assert rec['status'] == 'DATA_SOURCE_FAILURE' and 'ODDS_API_KEY' in rec['reason']

def test_missing_sharp_book_is_failure(con, tmp_path):
    rec = collect(con, tmp_path, T0, slate(T0, sharp=False))
    assert rec['status'] == 'DATA_SOURCE_FAILURE' and 'pinnacle' in rec['reason']

def test_stale_data_blocks_decisions(con, tmp_path):
    collect(con, tmp_path, T0, slate(T0))
    assert strategy.decide(con, RULES, now=T0 + dt.timedelta(minutes=90))['status'] == 'DATA_STALE'

def test_clv_and_settlement(con, tmp_path):
    collect(con, tmp_path, T0, slate(T0))
    strategy.decide(con, RULES, now=T0 + dt.timedelta(minutes=2))
    tc = KO - dt.timedelta(minutes=10)   # closing snapshot: Bills drift to +120, total moves to 45.5
    collect(con, tmp_path, tc, slate(tc, pin_h2h=(-140, 120), pin_tot=(45.5, -110, -110)))
    clv.compute_clv(con, RULES, now=KO + dt.timedelta(minutes=5))
    r = dict(con.execute("SELECT market, clv_status FROM paper_bets").fetchall())
    assert r == {'h2h': 'CLV_OK', 'totals': 'CLV_ADJ'}
    # Over 44.5 +115 vs close 45.5 at 50/50 -> P(T>44.5)=0.5295 -> EV +13.8%
    assert con.execute("SELECT round(clv_ev,3), close_point FROM paper_bets WHERE market='totals'").fetchone() == (0.138, 45.5)
    assert con.execute("SELECT round(clv_ev,3), close_gap_min FROM paper_bets WHERE market='h2h'").fetchone() == (0.095, 10.0)
    scores = [{'id': 'evt1', 'completed': True, 'home_team': 'Green Bay Packers', 'away_team': 'Buffalo Bills',
               'scores': [{'name': 'Green Bay Packers', 'score': '20'}, {'name': 'Buffalo Bills', 'score': '24'}]}]
    assert clv.settle(con, scores) == 2
    assert dict(con.execute("SELECT market, result || ':' || pnl_units FROM paper_bets").fetchall()) == \
        {'h2h': 'WIN:1.5', 'totals': 'LOSS:-1.0'}
    md, verdict = report.build(con, RULES, now=KO + dt.timedelta(hours=4))
    assert verdict == 'PAPER ONLY' and 'CLV bets >= 300' in md

def test_missed_close_is_unreliable(con, tmp_path):
    collect(con, tmp_path, T0, slate(T0))
    strategy.decide(con, RULES, now=T0 + dt.timedelta(minutes=2))
    clv.compute_clv(con, RULES, now=KO + dt.timedelta(minutes=5))   # last sharp snapshot was ~3h before kickoff
    assert {s for (s,) in con.execute("SELECT clv_status FROM paper_bets")} == {'CLOSE_UNRELIABLE'}

def test_grading():
    assert clv.grade('spreads', 'Green Bay Packers', -3, 'Green Bay Packers', 'Buffalo Bills', 24, 21) == 'PUSH'
    assert clv.grade('spreads', 'Buffalo Bills', 3, 'Green Bay Packers', 'Buffalo Bills', 24, 22) == 'WIN'
    assert clv.grade('totals', 'Under', 44.5, 'Green Bay Packers', 'Buffalo Bills', 20, 24) == 'WIN'
    assert clv.grade('h2h', 'Green Bay Packers', None, 'Green Bay Packers', 'Buffalo Bills', 17, 17) == 'PUSH'

from oddsbot import notify

def test_alerts_fire_once_on_failure_and_on_bets(con, tmp_path):
    collect(con, tmp_path, T0, slate(T0))
    strategy.decide(con, RULES, now=T0 + dt.timedelta(minutes=2))
    m = notify.messages(con)
    assert len(m) == 1 and 'PAPER' in m[0][0] and 'Buffalo Bills +150 at draftkings' in m[0][1]
    collect(con, tmp_path, T0 + dt.timedelta(minutes=30), [])
    strategy.decide(con, RULES, now=T0 + dt.timedelta(minutes=31))
    assert [x[0] for x in notify.messages(con)] == ['DATA SOURCE FAILURE']
    collect(con, tmp_path, T0 + dt.timedelta(minutes=60), [])           # still failing: no repeat alert
    strategy.decide(con, RULES, now=T0 + dt.timedelta(minutes=61))
    assert notify.messages(con) == []
    collect(con, tmp_path, T0 + dt.timedelta(minutes=90), slate(T0 + dt.timedelta(minutes=90)))
    assert 'Odds feed recovered' in [x[0] for x in notify.messages(con)]
    sent = []
    assert notify.send('topic', [('t', 'b', 'high', 'warning')], post=lambda *a, **k: sent.append((a, k))) == 1
    assert sent[0][0][0] == 'https://ntfy.sh/topic' and sent[0][1]['headers']['Priority'] == 'high'

from oddsbot import backtest

def test_historical_replay(con, tmp_path):
    os.environ['RAW_DIR'] = str(tmp_path / 'bt_raw')
    games = [{'ko': KO, 'home': 'Green Bay Packers', 'away': 'Buffalo Bills', 'hs': '20', 'as': '24', 'season': 2026}]
    snaps = backtest.snapshot_times(games)
    assert len(snaps) == 12 and snaps[-1] == KO - dt.timedelta(minutes=1)
    calls = []
    def get(when):
        calls.append(when)
        snap_t = when - dt.timedelta(minutes=2)               # API returns the snapshot at/before the request
        payload = slate(snap_t, pin_h2h=(-140, 120)) if when > KO - dt.timedelta(minutes=10) else slate(snap_t)
        return 200, snap_t, json.dumps(payload).encode(), {}
    spent = backtest.replay(con, RULES, snaps, get, max_credits=60 * 5)   # budget: 5 snapshots
    assert spent == 300 and len(calls) == 5
    # decisions use the snapshot's own timestamp, never the requested time
    first = con.execute("SELECT decided_utc FROM paper_bets ORDER BY decided_utc LIMIT 1").fetchone()[0]
    assert first == iso(snaps[1] - dt.timedelta(minutes=2))   # snaps[0] is 72h+2m out: outside window
    backtest.replay(con, RULES, snaps, get, max_credits=10 ** 6)          # resume: no repeats
    assert len(calls) == 12 and len(set(calls)) == 12
    clv.compute_clv(con, RULES, now=KO + dt.timedelta(hours=1))
    assert dict(con.execute("SELECT market, clv_status FROM paper_bets").fetchall())['h2h'] == 'CLV_OK'
    assert backtest.settle_from_games(con, games) == 2
    s = backtest.season_split(con)[2026]
    assert s['bets'] == 2 and s['clv_ok'] >= 1 and s['roi%'] == 25.0

def test_prefetch_keeps_order_and_replay_sequential():
    snaps = [T0 + dt.timedelta(minutes=i) for i in range(20)]
    cache = backtest.prefetch(snaps, lambda w: (200, w, b'[]', {}), workers=8)
    assert list(cache) == snaps and all(cache[w][1] == w for w in snaps)

def test_shin_devig():
    m = strategy.devig({'a': -110, 'b': -110}, 'shin')
    assert abs(m['a'] - 0.5) < 1e-9
    mult = strategy.devig({'fav': -500, 'dog': 400})
    shin = strategy.devig({'fav': -500, 'dog': 400}, 'shin')
    assert abs(sum(shin.values()) - 1) < 1e-9 and shin['dog'] < mult['dog']


def test_adjust_to_point_symmetry():
    # same point -> unchanged; spread moving against you lowers your cover prob
    assert abs(clv.adjust_to_point('spreads', 'X', -3, 0.5, -3) - 0.5) < 1e-9
    assert clv.adjust_to_point('spreads', 'X', -3.5, 0.5, -3) > 0.5     # you got -3, close -3.5: you beat it
    assert clv.adjust_to_point('totals', 'Under', 45.5, 0.5, 44.5) < 0.5 # you took Under 44.5, close 45.5: worse
    assert abs(clv.adjust_to_point('totals', 'Over', 45.5, 0.5, 44.5) + clv.adjust_to_point('totals', 'Under', 45.5, 0.5, 44.5) - 1) < 1e-9

def test_next_week_without_pinnacle_is_not_degraded():
    t = T0
    evs = slate(t)
    late = json.loads(json.dumps(slate(t, sharp=False)[0])); late['id'] = 'evt2'
    late['commence_time'] = iso(t + dt.timedelta(days=6))
    st, reason, stats = collector.validate(evs + [late], RULES['collector'], t, True)
    assert st == 'OK' and stats['sharp_events'] == 1
