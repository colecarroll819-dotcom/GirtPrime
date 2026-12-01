# Research and promotion protocol

Status: proposed engineering requirements for GirtPrime v0.2. No strategy has been validated on real market data.

## Freeze the first real-data experiment
- Universe: the existing 15 ETFs, daily bars, long only, starting cash $1,000 per isolated virtual portfolio. No leverage.
- Use consistent Alpaca SIP adjusted daily bars, 2016-01-01 through 2026-11-30 inclusive, subject to data availability and calendar audit.
- Preserve raw input, provenance, SHA-256, code commit, package versions, parameters, and experiment ID. Use a new results directory every run. Do not change the holdout after seeing it.
- Initial grid: 96 existing configurations. Keep the current chronological 35/45/20 split; three separate validation folds in the middle 45%. Freeze up to one candidate per family before opening the holdout. No tuning on holdout.
- Compare cash and SPY; include actual modeled fills and stress costs of 10, 20 and 30 basis points per side. These are provisional estimates, not observed brokerage costs.

## Before treating results as meaningful
1. Audit full exchange-session coverage, duplicate and missing symbols, stale prices, corporate action consistency, and source metadata. Investigate discrepancies rather than forward-filling.
2. Verify position accounting, no look-ahead, and execution assumptions. Adjusted OHLC is a research proxy, not an actual cash dividend/share ledger.
3. Compare performance across market regimes, parameter neighborhoods and trading cost assumptions. Add paired block bootstrap uncertainty and a multiple-testing correction before a claim of statistical edge.
4. Compare against a volatility/exposure-matched passive benchmark as well as SPY and cash. Do not choose winners based on raw return alone.
5. A historical screen pass is necessary, not sufficient. No automatic real-money promotion. Synthetic data is never evidence of investment performance.

## Forward testing
- Keep separate persistent virtual ledgers for each finalist and controls. Use immutable strategy versions and timestamped signals.
- Schedule after completed market sessions, use calendar-aware processing, idempotent event IDs, atomic transactions and restart recovery.
- Reconcile simulated orders against paper-broker behavior separately; one Alpaca account is not 96 independent broker accounts.
- Run for at least 90 calendar days and require enough completed trades to evaluate uncertainty; extend if the sample is insufficient.
- Log errors, stale feed, missed sessions, fills, and strategy decisions. Halt safely on corrupted state; no silent restart after risk breach.
- Proposed live gate requires a separate explicit user decision, broker reconciliation, measured costs, kill switch, and capital limits.

## Experiment lifecycle
Draft -> data audited -> candidates frozen -> holdout evaluated -> forward testing -> review -> approved or rejected. A failed experiment is a valid result. New hypotheses need new forward data; never recycle a viewed holdout as untouched evidence.

## Deployment boundary
Research and paper testing must remain isolated from live endpoints. Store API secrets locally only. Never enter credentials in chat, GitHub source or CI logs. No real-money orders are permitted by this protocol.
