import datetime as dt, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import pytest
from oddsbot import db, props, props_backtest
from oddsbot.collector import iso

RULES = json.load(open(os.path.join(os.path.dirname(__file__), '..', 'rules_props_v1.json')))
KO = dt.datetime(2026, 12, 13, 21, 25, tzinfo=dt.timezone.utc)

def book(key, t, over, under, point=249.5, player='Sam Darnold'):
    return {'key': key, 'title': key, 'last_update': iso(t), 'markets': [{'key': 'player_pass_yds', 'last_update': iso(t - dt.timedelta(minutes=3)),
            'outcomes': [{'name': 'Over', 'description': player, 'price': over, 'point': point},
                         {'name': 'Under', 'description': player, 'price': under, 'point': point}]}]}

def event(t, dk_over=-110, close=False):
    bks = [book('fanduel', t, -115, -105), book('betmgm', t, -112, -108), book('williamhill_us', t, -114, -106),
           book('betrivers', t, -113, -107), book('draftkings', t, dk_over, -130 if dk_over > 0 else -110)]
    if close:
        bks = [book(b, t, -125, 105) for b in ('fanduel', 'betmgm', 'williamhill_us', 'betrivers', 'draftkings')]
    return {'id': 'e1', 'commence_time': iso(KO), 'home_team': 'Seattle Seahawks', 'away_team': 'New York Giants', 'bookmakers': bks}

@pytest.fixture
def con(tmp_path):
    return db.connect(str(tmp_path / 'p.sqlite'))

def test_fair_is_leave_one_out_median(con):
    t = KO - dt.timedelta(hours=6)
    run_id, st = props.record_pass(con, [('e1', 200, event(t, dk_over=105), {})], t, 'x')
    assert st == 'OK'
    rows = con.execute("SELECT book, market, outcome, point, price FROM odds").fetchall()
    pb = props.book_probs(rows)[('player_pass_yds', 'Sam Darnold', 249.5)]
    f = props.fair_over(pb, 'draftkings', 'pinnacle', 3)
    import statistics
    assert f == statistics.median(v for b, v in pb.items() if b != 'draftkings') and 0.50 < f < 0.54
    assert props.fair_over(pb, 'draftkings', 'pinnacle', 5) is None   # needs 5 others, only 4

def test_decide_lock_clv_and_settle(con):
    t = KO - dt.timedelta(hours=6)
    run_id, _ = props.record_pass(con, [('e1', 200, event(t, dk_over=105), {})], t, 'x')
    assert props.decide(con, RULES, run_id, t) == 1
    b = con.execute("SELECT book, outcome, point, price, round(ev,3) FROM paper_bets").fetchone()
    assert b[:4] == ('draftkings', 'Sam Darnold|Over', 249.5, 105) and b[4] >= 0.03
    run2, _ = props.record_pass(con, [('e1', 200, event(t, dk_over=110), {})], t + dt.timedelta(minutes=30), 'y')
    assert props.decide(con, RULES, run2, t + dt.timedelta(minutes=30)) == 0      # locked, no re-log
    tc = KO - dt.timedelta(minutes=2)
    props.record_pass(con, [('e1', 200, event(tc, close=True), {})], tc, 'close')
    props.compute_clv(con, RULES, KO + dt.timedelta(minutes=1))
    st, ev = con.execute("SELECT clv_status, clv_ev FROM paper_bets").fetchone()
    assert st == 'CLV_OK' and ev > 0.05          # market moved to Over -125: bet at +105 beat the close
    stats = {('2026_14_NYG_SEA', 'sam darnold'): {'passing_yards': 262, 'rushing_yards': 0, 'receiving_yards': 0, 'receptions': 0}}
    assert props.settle(con, stats, {'e1': '2026_14_NYG_SEA'}, KO) == (1, 0)
    assert con.execute("SELECT result, pnl_units FROM paper_bets").fetchone() == ('WIN', 1.05)

def test_failure_states(con):
    t = KO - dt.timedelta(hours=6)
    assert props.record_pass(con, [('e1', 401, None, {})], t, 'a')[1] == 'DATA_SOURCE_FAILURE'
    assert props.record_pass(con, [], t, 'b')[1] == 'NO_GAMES_EXPECTED'
    e = event(t); e['bookmakers'] = []
    assert props.record_pass(con, [('e1', 200, e, {})], t, 'c')[1] == 'DATA_SOURCE_FAILURE'

def test_historical_replay_resume(con):
    evs = {'e1': (iso(KO), 'Seattle Seahawks', 'New York Giants')}
    calls = []
    def get(eid, when):
        calls.append(when); s = when - dt.timedelta(minutes=1)
        return 200, s, event(s, dk_over=105), {}
    props_backtest.replay(con, RULES, evs, get, max_credits=40 * 3)
    assert len(calls) == 3
    props_backtest.replay(con, RULES, evs, get, max_credits=10 ** 6)
    assert len(calls) == 8 and len(set(calls)) == 8
    assert con.execute("SELECT COUNT(*) FROM paper_bets").fetchone()[0] == 1

def test_name_norm():
    assert props.norm_name("Kenneth Walker III") == props.norm_name('Kenneth Walker')
    assert props.norm_name("Amon-Ra St. Brown") == 'amon ra st brown'

def test_game_settlement_ignores_props(con):
    from oddsbot import clv
    t = KO - dt.timedelta(hours=6)
    run_id, _ = props.record_pass(con, [('e1', 200, event(t, dk_over=105), {})], t, 'x')
    props.decide(con, RULES, run_id, t)
    scores = [{'id': 'e1', 'completed': True, 'home_team': 'Seattle Seahawks', 'away_team': 'New York Giants',
               'scores': [{'name': 'Seattle Seahawks', 'score': '20'}, {'name': 'New York Giants', 'score': '17'}]}]
    assert clv.settle(con, scores) == 0

def test_card_renders_and_flags_stale(tmp_path):
    from oddsbot import card, db as _db
    import test_pipeline as T
    c = _db.connect(str(tmp_path / 'c.sqlite'))
    T.collect(c, tmp_path, T.T0, T.slate(T.T0))
    from oddsbot import strategy
    strategy.decide(c, json.load(open('rules_v2_1.json')), now=T.T0 + dt.timedelta(minutes=2))
    md = card.build(c, now=T.T0 + dt.timedelta(minutes=5))
    assert 'Buffalo Bills ML' in md and 'PAPER ONLY' in md and 'not valid' not in md
    assert 'not valid for decisions' in card.build(c, now=T.T0 + dt.timedelta(hours=3))
