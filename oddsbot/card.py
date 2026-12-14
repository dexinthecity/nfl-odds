"""Betting card: one page showing what the system says right now, built only from stored data.
Every number traces to a collector run in the DB. Writes CARD.md.
Default answer is NO BET; a strategy's bets are labeled PAPER unless its gate has passed
(status in rules file 'live_status')."""
import datetime as dt, json, os, statistics as st
from zoneinfo import ZoneInfo
from . import db
from .collector import parse_t, iso, utcnow
from .strategy import fair_probs, dec

PT = ZoneInfo('America/Los_Angeles')
VERSIONS = [('rules_v2_1.json', 'Moneyline line-shop v2.1'), ('rules_v2.json', 'Line-shop v2 (ML/spread/total)'),
            ('rules_props_v1.json', 'Player props v1')]

def fmt_pt(s):
    return parse_t(s).astimezone(PT).strftime('%a %-I:%M%p').replace('AM', 'a').replace('PM', 'p')

def build(con, rules_dir='.', now=None, horizon_h=72):
    now = now or utcnow()
    US_BOOKS = json.load(open(os.path.join(rules_dir, 'rules_v2.json')))['strategy']['soft_books']
    out = [f"# NFL betting card", f"Generated {now.astimezone(PT).strftime('%a %b %-d, %-I:%M %p PT')}", ""]
    last = con.execute("SELECT run_id, started_utc, status, reason, n_books, credits_remaining FROM runs "
                       "WHERE code_version LIKE 'collector%' ORDER BY started_utc DESC LIMIT 1").fetchone()
    lastp = con.execute("SELECT started_utc, status FROM runs WHERE code_version LIKE 'props%' "
                        "ORDER BY started_utc DESC LIMIT 1").fetchone()
    if not last:
        return '\n'.join(out + ['**DATA_SOURCE_FAILURE: no collector runs.**'])
    age = (now - parse_t(last[1])).total_seconds() / 60
    data_ok = last[2] in ('OK', 'DEGRADED') and age <= 45
    out += ['## Data', f"- Game odds: **{last[2]}** at {fmt_pt(last[1])} ({age:.0f} min old, {last[4]} books)"
            + (f" — {last[3]}" if last[3] else ''),
            f"- Props: **{lastp[1]}** at {fmt_pt(lastp[0])}" if lastp else '- Props: no pulls yet',
            f"- API credits left: {last[5]}", '']
    if not data_ok:
        out += ['**DATA_STALE / DATA_SOURCE_FAILURE — this card is not valid for decisions. NO BET.**', '']

    # ---- verdict per strategy ----
    out += ['## Verdict', '| Strategy | Status | Open bets |', '|---|---|---|']
    open_bets = {}
    for f, name in VERSIONS:
        r = json.load(open(os.path.join(rules_dir, f)))
        b = con.execute("SELECT market, outcome, point, book, price, fair_prob, ev, away, home, commence_utc, decided_utc "
                        "FROM paper_bets WHERE rules_version=? AND commence_utc > ? ORDER BY commence_utc",
                        (r['rules_version'], iso(now))).fetchall()
        open_bets[name] = (r, b)
        live = r.get('live_status', 'PAPER')
        out.append(f"| {name} | {'REAL (small stakes)' if live == 'REAL' else 'PAPER ONLY'} | "
                   f"{len(b) if b else '0 — NO BET'} |")
    out += ['', '_PAPER ONLY = logged to measure the strategy; not a recommendation to bet._', '']

    # ---- open bets ----
    for name, (r, bets) in open_bets.items():
        if not bets:
            continue
        out += [f"## {name} — open {'paper ' if r.get('live_status', 'PAPER') != 'REAL' else ''}bets",
                '| Kickoff | Bet | Book | Price | Fair | EV | ¼-Kelly |', '|---|---|---|---|---|---|---|']
        for m, o, pt, book, price, fp, ev, away, home, ko, dec_t in bets:
            if m.startswith('player_'):
                player, side = o.rsplit('|', 1)
                label = f"{player} {side} {pt:g} {m.replace('player_', '').replace('_', ' ')}"
            elif m == 'h2h':
                label = f"{o} ML ({away} @ {home})"
            elif m == 'spreads':
                label = f"{o} {pt:+g} ({away} @ {home})"
            else:
                label = f"{o} {pt:g} ({away} @ {home})"
            b = dec(price) - 1
            kelly = max(0.0, (b * fp - (1 - fp)) / b) * 0.25
            out.append(f"| {fmt_pt(ko)} | {label} | {book} | {price:+d} | {fp:.1%} | {ev:+.1%} | {kelly:.2%} of bankroll |")
        out.append('')

    # ---- market board ----
    rows = con.execute("SELECT event_id, commence_utc, home, away, book, market, outcome, point, price FROM odds "
                       "WHERE run_id=? AND commence_utc > ? AND commence_utc <= ? AND market IN ('h2h','spreads')",
                       (last[0], iso(now), iso(now + dt.timedelta(hours=horizon_h)))).fetchall()
    ev = {}
    for e in rows:
        ev.setdefault(e[0], []).append(e)
    if ev:
        out += [f"## Market board (next {horizon_h}h)",
                '| Kickoff | Game | Pinnacle fair (Shin) | Best ML away | Best ML home | Spread (Pinnacle) |',
                '|---|---|---|---|---|---|']
        for eid, rs in sorted(ev.items(), key=lambda x: x[1][0][1]):
            ko, home, away = rs[0][1], rs[0][2], rs[0][3]
            pin = [(r[5], r[6], r[7], r[8]) for r in rs if r[4] == 'pinnacle']
            fair = fair_probs(pin, 'shin')
            fh = fair.get(('h2h', home, None)); fa = fair.get(('h2h', away, None))
            def best(team):
                c = [(r[8], r[4]) for r in rs if r[5] == 'h2h' and r[6] == team and r[4] in US_BOOKS]
                return f"{max(c)[0]:+d} {max(c)[1]}" if c else '-'
            sp = next((f"{home.split()[-1]} {r[2]:+g}" for r in pin if r[0] == 'spreads' and r[1] == home), '-')
            fair_s = f"{away.split()[-1]} {fa:.0%} / {home.split()[-1]} {fh:.0%}" if fh else 'no Pinnacle'
            out.append(f"| {fmt_pt(ko)} | {away} @ {home} | {fair_s} | {best(away)} | {best(home)} | {sp} |")
        out.append('')
    out += ['## Rules', '- Default is NO BET. A strategy bets real money only after its frozen gate passes AND its live paper '
            'record confirms the backtest.', '- Stakes: ¼-Kelly with a hard bankroll cap. Check the price is still available before acting.',
            '- Not financial advice.']
    return '\n'.join(out)

if __name__ == '__main__':
    con = db.connect(os.environ.get('DB', 'data/odds.sqlite'))
    md = build(con)
    open(os.environ.get('CARD', 'CARD.md'), 'w').write(md)
    print(md)
