# NFL line-shop pipeline (lineshop_v1)

Paper-only until the promotion gate in `rules_v1.json` passes. Default output is NO_BET.

## What it does
| Step | File | Output |
|---|---|---|
| Collect odds (h2h, spreads, totals; US books + Pinnacle) | `oddsbot/collector.py` | `runs`, `odds` tables + raw gzipped JSON with sha256 |
| Decide (paper) | `oddsbot/strategy.py` | `paper_bets` (insert-once), `strategy_runs` |
| Closing line value + settlement | `oddsbot/clv.py` | CLV status, results, P&L |
| Report + gate | `oddsbot/report.py` | `REPORT.md` on the `data` branch |
| Phone alerts | `oddsbot/notify.py` | ntfy push on failure, recovery, new paper bets (see IPHONE.md) |

**The strategy:** Pinnacle's no-vig price is "fair." A US-book price that beats it by 2–10% EV, with both quotes under 30 minutes old and 15 minutes to 72 hours before kickoff, is logged as a 1-unit paper bet. More than 10% EV is treated as a bad quote, not an edge.

## States (green workflow ≠ valid data)
- Collector: `OK` · `DEGRADED` · `DATA_SOURCE_FAILURE` (HTTP error, missing key, empty slate when games are expected, schema error, Pinnacle missing) · `NO_GAMES_EXPECTED`
- Decision: `BETS_LOGGED` · `NO_BET` · `DATA_SOURCE_FAILURE` · `DATA_STALE`
- CLV: `CLV_OK` · `CLOSE_UNRELIABLE` (missed close snapshot) · `CLOSE_POINT_MOVED` · `CLOSE_MISSING`. Missed snapshots are never back-filled.
- The workflow exits red on `DATA_SOURCE_FAILURE` after saving the failure row.

## Setup (about 15 minutes)
1. Get an API key at the-odds-api.com. Each collect call costs 6 credits (3 markets × 2 regions). The schedule here uses about 12–13k credits a month, so the 20K plan. Check current pricing.
2. Create a GitHub repo and push this folder. Add the secret `ODDS_API_KEY` (Settings → Secrets → Actions).
3. **Public repo recommended.** About 2,000 short jobs a month at 1 billed minute each roughly uses up a private repo's 2,000 free Actions minutes.
4. Run `collect-nfl-odds` once manually (Actions tab). Data lives on the `data` branch as one amended commit: `data/odds.sqlite`, `data/raw/*.json.gz`, `REPORT.md`.
5. Tests: `pip install pytest requests && python -m pytest -q tests`

## Known limits
- GitHub cron can run 5–20+ minutes late. The close gap is measured, and anything over 30 minutes is `CLOSE_UNRELIABLE` and excluded from the gate. If capture stays under 90%, move collection to an always-on box (a cheap VPS, or your PC with Task Scheduler).
- Pinnacle is the only sharp reference. If it disappears from the feed, the whole run is a `DATA_SOURCE_FAILURE` by design.
- Spread/total CLV only counts when the closing line has the same number. Line moves are counted separately.
- Soft books limit winning accounts. Paper results assume you could get the full stake down.

## Rules discipline
Any change to `rules_v1.json` (thresholds, books, windows, de-vig method) means copying it to `rules_v2.json`, changing `rules_version`, and starting a new paper record. Never edit a version after seeing its results.

## Promotion gate (all required)
300+ CLV_OK bets · CLV 95% CI lower bound > 0 · close capture ≥ 90% · collector failure rate ≤ 5% over 7 days. If it passes, use small stakes only: ≤ ¼ Kelly with a hard bankroll cap. ROI by itself never promotes a strategy.

## Historical backtest (oddsbot/backtest.py)
This replays past seasons through the same collector/strategy/CLV code, using The Odds API historical snapshots. Each decision only sees the snapshot as it existed at that timestamp.

```
python -m oddsbot.backtest --games games.csv --from 2022-09-01 --to 2026-12-12 --dry-run   # credit estimate
ODDS_API_KEY=... python -m oddsbot.backtest --games games.csv --from 2022-09-01 --to 2026-12-12 --max-credits 450000
```
- About 12 snapshots per kickoff time, roughly 93–98k credits per season and about 446k for Sept 2022 to now. One month of the 5M plan covers it; then drop back to 20K for live collection. Check current pricing.
- **From GitHub/phone:** Actions → historical-backtest → Run workflow. Do a dry run first, then untick it. Results appear in the run summary, on the `backtest` branch, and as an ntfy alert.
- It's resumable: rerunning skips snapshots already pulled, so a budget cutoff loses nothing.
- Results go to `data/backtest.sqlite`, separate from the live paper record, with a per-season split.
- rules_v1 was frozen before any of this data was seen, so the whole replay is out-of-sample for v1. If you change anything afterward, that's v2. Tune v2 on 2022–2024 only, and keep 2025–26 as the untouched holdout.
- Limits: posted prices aren't guaranteed fills (limits, quote lag). Decisions happen at 12 fixed times per game, not every 30 minutes. Keep running live paper alongside it: the backtest says whether the edge existed, and live says whether it still exists and whether you can actually get it.
