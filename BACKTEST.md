# NFL line-shop report (lineshop_v1)
Generated 2026-12-13T21:28:22Z

**Verdict: ELIGIBLE FOR SMALL REAL STAKES**

## Data health (last 7 days)
- Collector runs: {'DEGRADED': 18, 'OK': 10}; failure rate 0.0%
- Last failure: ('2026-11-01T09:20:36Z', 'requested 2026-11-01T09:25:00Z; snapshot 2026-11-01T09:20:36Z; sharp book pinnacle absent from all events')
- API credits remaining: 4353914
- Decision runs: {}

## Paper bets
- Logged: 650; past kickoff: 650; settled: 645
- Close status: {'CLV_OK': 595, 'CLV_ADJ': 50, 'CLOSE_UNRELIABLE': 5}
- Mean CLV (EV at close): 2.29% 
- CLV 95% CI: [1.61%, 2.95%]
- Moved-line CLV (estimated, not used by gate): n=50, mean 0.76%
- All CLV incl. estimated: n=645, mean 2.17%, 95% CI [1.51%, 2.80%], capture 99.2%
- Mean EV at decision: 3.61%
- Results: -52.35 units, ROI -8.2% (noisy; CLV is the primary signal)
- CLV by market (n, mean%): {'h2h': (531, 2.48), 'spreads': (58, 0.68), 'totals': (6, 0.59)}
- CLV by book (n, mean%): {'betmgm': (90, 2.64), 'betrivers': (94, 3.05), 'draftkings': (180, 2.09), 'fanatics': (9, 4.21), 'fanduel': (175, 2.19), 'williamhill_us': (47, 0.84)}

## Promotion gate
- [x] CLV bets >= 300
- [x] CLV 95% CI lower > 0
- [x] close capture >= 90%
- [x] collector failure rate <= 5% (7d)

## Snapshot pulls
- {'DATA_SOURCE_FAILURE': 4, 'DEGRADED': 4285, 'OK': 3147}

## By season
```
{
 "2022": {
  "bets": 153,
  "clv_ok": 139,
  "mean_clv%": 1.86,
  "roi%": -18.2
 },
 "2023": {
  "bets": 125,
  "clv_ok": 116,
  "mean_clv%": 1.79,
  "roi%": 8.3
 },
 "2024": {
  "bets": 125,
  "clv_ok": 114,
  "mean_clv%": 0.94,
  "roi%": -18.6
 },
 "2025": {
  "bets": 153,
  "clv_ok": 141,
  "mean_clv%": 3.25,
  "roi%": 1.5
 },
 "2026": {
  "bets": 94,
  "clv_ok": 85,
  "mean_clv%": 3.89,
  "roi%": -16.0
 }
}
```
