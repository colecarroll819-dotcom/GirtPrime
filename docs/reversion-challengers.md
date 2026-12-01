# Mean reversion challengers

Run after importing v0.1: `python reversion_lab.py --out results_reversion_demo`. Tests: `python -m unittest -v test_reversion_lab`. All four local tests passed.

## Findings
Original seed-47 demo: 39.13–47.36% model probabilities; zero reached the 50% gate. The original classifier targets next-open to following-open gain >0.2%, not a complete trade's P&L. Compare a fixed threshold with a 60th-percentile cutoff frozen on pre-evaluation predictions, and a five-session return label. Neither cutoff is an expected-profit guarantee.

96 configurations × three new synthetic seeds (101, 202, 303), 300 evaluation sessions per seed, 10 bps per side. Risk 1%, stop 2%, target 4%. RSI uses simple rolling gains/losses (not Wilder smoothing); moderate RSI <35, strict <25. ATR pullback uses three-day decline normalized by simple rolling true range. Bollinger lower-band entry is already represented by z-score thresholds.

Top observed configuration: 10-day RSI <35, asset and SPY above respective 100-day averages, ML off. Returns +8.324%, +3.492%, +1.500%; mean +4.439%, worst close drawdown 9.086%, 101 closed trades total. Original z-score control mean +3.566%, one halt. Same top RSI with five-day rank gate mean +3.990%. Across all variants, mean returns: off +1.025%, fixed -0.094%, one-day rank -0.160%, five-day rank +0.106%. All are descriptive synthetic results, not independent estimates of investment performance.

The three paths share a synthetic generator without a validated market model. Rankings are selected after observing the evaluation results, so these are exploratory, not untouched qualification tests. The experiment reuses the original simulator and its known opening-halt limitations. No real-data qualification, deployment or production ML changes. Preserve all original strategy families. Next: preregister real-data candidates, evaluate against cash, SPY and risk-matched controls with cost and multiple-testing checks.
