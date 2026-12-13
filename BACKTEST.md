# NFL line-shop report (props_v1)
Generated 2026-12-13T22:03:13Z

**Verdict: ELIGIBLE FOR SMALL REAL STAKES**

## Data health (last 7 days)
- Collector runs: {'OK': 21}; failure rate 0.0%
- Last failure: ('2026-01-04T17:59:00Z', 'requested 4fd1173e2f647cbbebf6713d39693089 2026-01-04T17:59:00Z; 1 HTTP failures, 0 prop quotes')
- API credits remaining: 3310418
- Decision runs: {}

## Paper bets
- Logged: 1428; past kickoff: 1428; settled: 1371
- Close status: {'CLV_OK': 1245, 'CLOSE_POINT_MOVED': 143, 'CLOSE_UNRELIABLE': 40}
- Mean CLV (EV at close): 2.29% 
- CLV 95% CI: [2.07%, 2.52%]
- Moved-line CLV: none
- All CLV incl. estimated: n=1245, mean 2.29%, 95% CI [2.07%, 2.52%], capture 87.2%
- Mean EV at decision: 4.38%
- Results: -26.14 units, ROI -1.9% (noisy; CLV is the primary signal)
- CLV by market (n, mean%): {'player_pass_yds': (10, 2.35), 'player_reception_yds': (103, 2.12), 'player_receptions': (1057, 2.37), 'player_rush_yds': (75, 1.39)}
- CLV by book (n, mean%): {'betmgm': (331, 2.94), 'betrivers': (242, 3.33), 'draftkings': (146, 1.74), 'fanatics': (13, 4.26), 'fanduel': (361, 1.39), 'williamhill_us': (152, 1.75)}

## Promotion gate
- [x] CLV bets >= 300
- [x] CLV 95% CI lower > 0
- [x] close capture >= 80%
- [x] collector failure rate <= 5% (7d)

## By season
{
 "2023": {
  "bets": 498,
  "clv_ok": 391,
  "mean_clv%": 1.86,
  "roi%": -2.2
 },
 "2024": {
  "bets": 455,
  "clv_ok": 432,
  "mean_clv%": 2.73,
  "roi%": -5.1
 },
 "2025": {
  "bets": 348,
  "clv_ok": 304,
  "mean_clv%": 2.68,
  "roi%": 5.2
 },
 "2026": {
  "bets": 127,
  "clv_ok": 118,
  "mean_clv%": 1.13,
  "roi%": -8.4
 }
}

## Calibration check (CLV_OK settled): Overs won 295 vs 321.0 implied by close; Unders 285 vs 273.2
