# Persistent virtual portfolios — prototype

This is an offline virtual execution engine. It has no broker or network access and cannot place orders. A cohort is frozen before its first session, each bot starts with isolated cash, and one SQLite transaction commits all bots for a completed session. Identical input replay is a no-op; a changed replay or incorrect predecessor is rejected. A session's prior-close scores are supplied by the caller; the engine does not independently authenticate their timestamps or the exchange calendar.

## Test and inspect

After importing the original v0.1 source and merging this branch:

```powershell
python -m unittest -v test_paper_engine
python replay_lab.py --out results_paper_demo
python paper_dashboard.py --db results_paper_demo/virtual.sqlite --out results_paper_demo/dashboard.html --synthetic
```

Open the generated HTML locally. Use a new output directory for every replay. Never commit the generated data or databases. The replay uses 96 original configurations and a cash control, 90 synthetic weekday observations and a frozen logistic-regression filter. It is not a real-market evaluation.

## Required next work

- Integrate exchange-calendar and full-universe audit, immutable point-in-time prior-close signals, and finalized data before enabling unattended replay.
- Reconcile execution rules with the backtest; this engine persists opening drawdown breaches whereas the original only blocks new entries at that opening. It does not force a final-session liquidation.
- Test parity, corporate actions, precision, exposure, market-data revisions, and recovery across actual process termination. Current tests simulate transaction failure and reopening.
- Add SPY and exposure-matched passive benchmarks, risk-adjusted leaderboard metrics, strategy-version manifests, and database migrations.
- Build an authenticated market-data adapter and scheduler. No brokerage orders until a separate paper-execution implementation and reconciliation review.
- A 10% modeled drawdown threshold is not a guaranteed loss bound. No automatic promotion of winners to live capital.
