# NFL line-shop report (lineshop_v2)
Generated 2026-12-13T21:28:27Z

**Verdict: PAPER ONLY**

## Data health (last 7 days)
- Collector runs: {'DEGRADED': 18, 'OK': 10}; failure rate 0.0%
- Last failure: ('2026-11-01T09:20:36Z', 'requested 2026-11-01T09:25:00Z; snapshot 2026-11-01T09:20:36Z; sharp book pinnacle absent from all events')
- API credits remaining: 3813254
- Decision runs: {}

## Paper bets
- Logged: 455; past kickoff: 455; settled: 453
- Close status: {'CLV_OK': 394, 'CLV_ADJ': 59, 'CLOSE_UNRELIABLE': 2}
- Mean CLV (EV at close): 1.79% 
- CLV 95% CI: [1.11%, 2.49%]
- Moved-line CLV (estimated, not used by gate): n=59, mean 0.09%
- All CLV incl. estimated: n=453, mean 1.57%, 95% CI [0.92%, 2.20%], capture 99.6%
- Mean EV at decision: 3.22%
- Results: -17.61 units, ROI -3.9% (noisy; CLV is the primary signal)
- CLV by market (n, mean%): {'h2h': (330, 1.99), 'spreads': (58, 0.76), 'totals': (6, 0.66)}
- CLV by book (n, mean%): {'betmgm': (52, 2.3), 'betrivers': (56, 2.72), 'draftkings': (132, 1.92), 'fanatics': (7, 7.25), 'fanduel': (109, 1.1), 'williamhill_us': (38, 0.25)}

## Promotion gate
- [x] CLV bets >= 300
- [x] CLV 95% CI lower > 0
- [ ] close capture >= 90%
- [x] collector failure rate <= 5% (7d)

## Snapshot pulls
- {'DATA_SOURCE_FAILURE': 4, 'DEGRADED': 4285, 'OK': 3147}

## By season
```
{
 "2022": {
  "bets": 100,
  "clv_ok": 85,
  "mean_clv%": 1.21,
  "roi%": -3.7
 },
 "2023": {
  "bets": 82,
  "clv_ok": 71,
  "mean_clv%": 0.98,
  "roi%": 10.7
 },
 "2024": {
  "bets": 90,
  "clv_ok": 77,
  "mean_clv%": 1.21,
  "roi%": -25.7
 },
 "2025": {
  "bets": 120,
  "clv_ok": 106,
  "mean_clv%": 2.93,
  "roi%": 3.4
 },
 "2026": {
  "bets": 63,
  "clv_ok": 55,
  "mean_clv%": 2.33,
  "roi%": -6.4
 }
}
```
