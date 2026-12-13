# v3 prediction model: frozen holdout results

Rules sha 1b56804b52d5e150 (committed 5e2a215 before evaluation). One code bug fixed during dev (QB shrinkage), before holdout.

```
rules sha 1b56804b52d5e150
matched games: 1247 (settled 1247)
MAE  model 9.823 | 48h line 9.445 | close 9.433
corr(model edge vs 48h line, line move to close) 0.094

BETS (|edge|>=2.5): n=482  mean CLV -1.97%  CI [-2.54, -1.40]  avg pts moved our way +0.15
  settled 471: win% 54.1  ROI +4.6%
          n   clv  moved    roi
season                         
2022    109 -2.86   0.05   9.57
2023     99 -1.75   0.19  -1.45
2024    104 -2.27   0.13  -3.85
2025     97 -1.60   0.21  10.48
2026     73 -1.00   0.21   9.55
  sensitivity |edge|>=1.5: n=754
  sensitivity |edge|>=3.5: n=257
  sensitivity |edge|>=5.0: n=116

GATE: {'model MAE < 48h line MAE': False, 'bets >= 250': True, 'CLV CI lower > 0': False, 'positive CLV in >= 4 seasons': False} -> PAPER ONLY
```

Verdict: PAPER ONLY. Model is less accurate than the 48h line (MAE 9.82 vs 9.45). Lines move slightly toward the model (+0.15 pts on average) but not enough to cover the vig, so CLV is -2.0%. The +4.6% ROI is within noise (about 1 standard error).
