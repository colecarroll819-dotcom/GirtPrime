# GirtPrime development contract

Objective: build a rigorously validated autonomous trading platform, not an educational demo. Optimize engineering throughput and maintainability first. Keep user-facing reports concise; avoid cosmetic work before core integration.

## Primary research objective
- Seek long-term net total-return outperformance of the S&P 500, using dividend-adjusted SPY as the investable benchmark and applying realistic costs. Absolute return is the primary objective; volatility, drawdown, tail risk and risk-adjusted performance remain explicit constraints and diagnostics, not substitutes for benchmark outperformance.
- Test capital utilization, fixed versus adaptive exposure, and passive-plus-active allocation against fully invested SPY, cash (including a realistic interest-bearing control where data permits), and risk-matched passive controls. Idle cash is not itself evidence for increasing risk. Model shared account capital, overlapping positions and costs; no leverage or shorting in this phase.
- Higher exposure and per-trade risk are authorized for offline experiments only. No increase in real-money risk or execution permissions. Predeclare hypotheses and cost/risk limits, retain negative results, preserve the 549-session holdout, and require independent evidence before promotion. Do not promise benchmark outperformance.

## Canonical working tree
- `integration/v0.6` contains the imported canonical source; use this branch for integration review and merge to main only after CI passes. Earlier PRs #4–9 are historical component snapshots; do not merge them independently over the integrated release.
- Start with `docs/architecture.md` and `docs/next.md`; update them when changing interfaces or safety assumptions. Do not rely on conversational history as the authoritative source of code.
- Python 3.13; `python -m pip install -r requirements.txt`, then `python -m unittest discover -v`. Run targeted tests while developing and full suite before handoff. CI matrix Linux/Windows; no brokerage credentials in CI.
- Preserve public interfaces or add explicit migration tests. Use deterministic inputs, versioned manifests, fixed strategy identities and fresh output directories. Prefer small cohesive changes, no duplicative implementations.

## Boundaries
- Research and offline virtual execution only. No real orders, live endpoint calls, automatic deployment or unattended trading until separately approved and validated.
- $500–$1,000 eventual account capital; experimental bots each $1,000 virtual. Long only, no leverage. Capital/risk changes, subscriptions and real-money authorization require user decision.
- Secrets, licensed market data and generated state remain local. No credentials in chat, GitHub, logs, fixtures or CI. No external service subscriptions without approval.
- Synthetic data is for correctness, not profitability. Do not tune against the held-out real period. Do not promote any strategy solely by backtest rank; report negative results and limitations.
- Use `execution_kernel.advance` for daily-bar simulation. Do not reintroduce divergent trading logic. Terminal liquidation is a research-only policy. Adjusted bars are a research proxy, not an executable cash/share ledger.

## Reporting
State changed files/commits, tests actually run, failures, remaining risks and next executable milestone. Never assert an unrun integration test passed or that a source package is committed before verifying the remote tree.
