"""Health + performance report and promotion-gate check. Writes reports/latest.md."""
import json, os, random, statistics as st
from . import db
from .collector import iso, utcnow
import datetime as dt

def boot_ci(xs, n=2000, seed=0):
    if len(xs) < 2:
        return (None, None)
    rnd = random.Random(seed)
    ms = sorted(st.mean(rnd.choices(xs, k=len(xs))) for _ in range(n))
    return (ms[int(0.025 * n)], ms[int(0.975 * n)])

def build(con, rules, now=None):
    now = now or utcnow()
    G, ver = rules['promotion_gate'], rules['rules_version']
    since = iso(now - dt.timedelta(days=7))
    runs = con.execute("SELECT status, COUNT(*) FROM runs WHERE started_utc>=? GROUP BY status", (since,)).fetchall()
    total = sum(c for _, c in runs) or 1
    fail_rate = sum(c for s, c in runs if s == 'DATA_SOURCE_FAILURE') / total
    last_fail = con.execute("SELECT started_utc, reason FROM runs WHERE status='DATA_SOURCE_FAILURE' "
                            "ORDER BY started_utc DESC LIMIT 1").fetchone()
    credits = con.execute("SELECT credits_remaining FROM runs WHERE credits_remaining IS NOT NULL "
                          "ORDER BY started_utc DESC LIMIT 1").fetchone()
    srun = con.execute("SELECT status, COUNT(*) FROM strategy_runs WHERE decided_utc>=? GROUP BY status", (since,)).fetchall()

    bets = con.execute("SELECT market, book, ev, clv_ev, clv_status, result, pnl_units, stake_units FROM paper_bets "
                       "WHERE rules_version=?", (ver,)).fetchall()
    graded = [b for b in bets if b[4] is not None]
    clv = [b[3] for b in graded if b[4] == 'CLV_OK']
    clv_adj = [b[3] for b in graded if b[4] == 'CLV_ADJ']
    clv_all = clv + clv_adj
    lo2, hi2 = boot_ci(clv_all)
    capture = len(clv) / len(graded) if graded else 0.0
    lo, hi = boot_ci(clv)
    settled = [b for b in bets if b[5] is not None]
    pnl = sum(b[6] for b in settled); staked = sum(b[7] for b in settled if b[5] != 'PUSH') or 1
    status_counts = {}
    for b in graded:
        status_counts[b[4]] = status_counts.get(b[4], 0) + 1

    gate = {
        f"CLV bets >= {G['min_clv_bets']}": len(clv) >= G['min_clv_bets'],
        'CLV 95% CI lower > 0': lo is not None and lo > G['clv_ci95_lower_gt'],
        f"close capture >= {G['min_close_capture_rate']:.0%}": capture >= G['min_close_capture_rate'],
        f"collector failure rate <= {G['max_collector_failure_rate']:.0%} (7d)": fail_rate <= G['max_collector_failure_rate'],
    }
    verdict = 'ELIGIBLE FOR SMALL REAL STAKES' if all(gate.values()) else 'PAPER ONLY'

    def seg(idx):
        out = {}
        for b in graded:
            if b[4] == 'CLV_OK':
                out.setdefault(b[idx], []).append(b[3])
        return {k: (len(v), round(100 * st.mean(v), 2)) for k, v in sorted(out.items())}

    md = [f"# NFL line-shop report ({ver})", f"Generated {iso(now)}", "",
          f"**Verdict: {verdict}**", "", "## Data health (last 7 days)",
          f"- Collector runs: {dict(runs)}; failure rate {fail_rate:.1%}",
          f"- Last failure: {last_fail if last_fail else 'none'}",
          f"- API credits remaining: {credits[0] if credits else 'unknown'}",
          f"- Decision runs: {dict(srun)}", "", "## Paper bets",
          f"- Logged: {len(bets)}; past kickoff: {len(graded)}; settled: {len(settled)}",
          f"- Close status: {status_counts}",
          f"- Mean CLV (EV at close): {100*st.mean(clv):.2f}% " if clv else "- Mean CLV: n/a",
          f"- CLV 95% CI: [{100*lo:.2f}%, {100*hi:.2f}%]" if lo is not None else "- CLV 95% CI: n/a",
          (f"- Moved-line CLV (estimated, not used by gate): n={len(clv_adj)}, mean {100*st.mean(clv_adj):.2f}%" if clv_adj else "- Moved-line CLV: none"),
          (f"- All CLV incl. estimated: n={len(clv_all)}, mean {100*st.mean(clv_all):.2f}%, 95% CI [{100*lo2:.2f}%, {100*hi2:.2f}%], capture {len(clv_all)/len(graded):.1%}" if lo2 is not None else "- All CLV incl. estimated: n/a"),
          f"- Mean EV at decision: {100*st.mean([b[2] for b in bets]):.2f}%" if bets else "",
          f"- Results: {pnl:+.2f} units, ROI {100*pnl/staked:+.1f}% (noisy; CLV is the primary signal)" if settled else "- Results: none settled",
          f"- CLV by market (n, mean%): {seg(0)}", f"- CLV by book (n, mean%): {seg(1)}", "",
          "## Promotion gate"] + [f"- [{'x' if v else ' '}] {k}" for k, v in gate.items()]
    return '\n'.join(md), verdict

if __name__ == '__main__':
    rules = json.load(open(os.environ.get('RULES', 'rules_v1.json')))
    md, verdict = build(db.connect(os.environ.get('DB', 'data/odds.sqlite')), rules)
    os.makedirs('reports', exist_ok=True)
    open('reports/latest.md', 'w').write(md)
    print(md)
