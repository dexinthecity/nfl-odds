"""Push alerts to your phone via ntfy (free iOS app). Set secret NTFY_TOPIC to a long random string.

Alerts:
  - collector goes into DATA_SOURCE_FAILURE (only on the transition, not every 30 min)
  - collector recovers after a failure
  - new paper bets logged by the latest decision run
"""
import os, requests
from . import db

def messages(con):
    out = []
    runs = con.execute("SELECT status, reason FROM runs ORDER BY started_utc DESC LIMIT 2").fetchall()
    if runs:
        cur = runs[0][0]; prev = runs[1][0] if len(runs) > 1 else None
        if cur == 'DATA_SOURCE_FAILURE' and prev != 'DATA_SOURCE_FAILURE':
            out.append(('DATA SOURCE FAILURE', runs[0][1] or 'see REPORT.md', 'high', 'warning'))
        if prev == 'DATA_SOURCE_FAILURE' and cur in ('OK', 'DEGRADED'):
            out.append(('Odds feed recovered', f'latest run: {cur}', 'default', 'white_check_mark'))
    mx = con.execute("SELECT MAX(decided_utc) FROM strategy_runs").fetchone()[0]
    bets = con.execute("SELECT away, home, market, outcome, point, book, price, ev, rules_version FROM paper_bets "
                       "WHERE decided_utc >= strftime('%Y-%m-%dT%H:%M:%SZ', ?, '-2 minutes')", (mx,)).fetchall() if mx else []
    if bets:
        lines = []
        for away, home, m, o, pt, book, price, ev, ver in bets:
            line = '' if pt is None else (f' {pt:+g}' if m == 'spreads' else f' {pt:g}')
            lines.append(f'{away} @ {home}: {o}{line} {price:+d} at {book} (EV {ev:.1%}, {ver})')
        out.append((f'{len(bets)} new PAPER bet(s) - not a real-money signal', '\n'.join(lines), 'default', 'memo'))
    return out

def send(topic, msgs, post=requests.post):
    for title, body, prio, tag in msgs:
        post(f'https://ntfy.sh/{topic}', data=body.encode(), timeout=15,
             headers={'Title': title, 'Priority': prio, 'Tags': tag})
    return len(msgs)

if __name__ == '__main__':
    topic = os.environ.get('NTFY_TOPIC')
    con = db.connect(os.environ.get('DB', 'data/odds.sqlite'))
    if topic:
        print('sent', send(topic, messages(con)))
    else:
        print('NTFY_TOPIC not set; no alerts sent')
