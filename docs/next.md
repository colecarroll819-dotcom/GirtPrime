# Engineering backlog (v0.11)

## P0 — complete next, before building new features
- One-time source import into `integration/v0.6`, verify remote tree, run CI, review and merge. Confirm CI uses existing free allowance; no paid upgrades.
- Confirm real read-only provider access; collect and audit real market data. Keep holdout closed. Inspect adjusted vs raw prices, corporate action treatment, historical revisions and missing data.
- Review v0.7 statistical diagnostics and run real baseline discovery after protocol/data review. Paired block bootstrap, Holm correction and pre-fold volatility-targeted passive control implemented. Design separate preregistered holdout evaluator; no profitability claim until independently validated.
- Managed session contract implemented for rule-only controls. Two-phase pre-open commitment implemented. Next: authenticated point-in-time price and corporate-action accounting; fitted ML artifacts and cohort migration review. See docs/session-contract.md.

## P1 — only after P0
- Offline asset-level target bridge implemented; connect validated allocation policy and account snapshot reconciliation. Paper-only broker read reconciliation before order submission, partial fill/cancel/reject lifecycle and restart drills.
- Scheduler/heartbeat with bounded retries and safe manual recovery; alert only on actionable failures.
- Real-data challenger/evolution experiments and macro features, with fresh or untouched evaluation windows.

## Deferred
Cosmetic dashboards, automatic updates, new paid data providers, speculative AI models, live execution. Current interfaces suffice for development.

## Evidence
v0.6 local integrated suite: 85 tests passed in Python 3.13.5, including three integration regressions (research/persistent parity, terminal liquidation distinction, audited 96-config discovery fixture). Real data and Windows/remote CI not yet run. No performance inference from fixtures. Prior release issue #12 and draft PRs #4–9 contain historical context, not current canonical implementation.

 v0.7 local suite: 92 tests passed on Python 3.13.5. New statistics outputs are exploratory, legacy real-data holdout CLI disabled. Actual provider access and CI remain untested.

 v0.8 local suite: 103 tests passed (20.195 s). Managed session evidence and fills commit atomically; actual data and remote CI remain unverified.

 v0.9: 118 distinct local cases passed across batches (15 new); monolithic run timed out, unfinished modules reran successfully. Next: corporate-action/raw-price accounting, authenticated data, read-only broker snapshot reconciliation, then scheduler. No real provider tests, holdout access or order submission.

## v0.10 checkpoint
134 distinct local tests passed across batches (106 then 34, six overlap). New raw-price ledger and paper-only GET diagnostics implemented; supported corporate actions are reviewed ordinary splits/dividends. Source import, real data and actual broker API integration still pending. Next P0: actual provider verification, action feed coverage and account activity mapping; no unattended scheduler or execution until data and settlement reconciliation validated. Raw ledger is not the research/managed execution kernel.

## v0.11 checkpoint
159 distinct tests passed locally across batches; 25 new cases. Implemented one-shot virtual worker/heartbeat, account-bound activity diagnostics and non-mutating raw-target preview; full managed-to-raw fixture passes. Next P0 is the actual home installation and authenticated provider audit; no substitute synthetic optimization. Then reviewed action feed mapping, continuous separate raw simulation ledger with persistent risk latch, allocator proposal integration, actual paper read-only activity comparison, and scheduler/heartbeat fault drills on Windows. Unattended execution, externally authenticated clocks, real brokerage fill handling, and live orders remain disabled. Remote source import and CI pending.

First real-data milestone: audit the historical export and run the frozen momentum pair described in docs/architecture.md. Record the decision and failed checks before proposing another variant.

## 2026-12-02 first-run readiness
`first_comparison.py` now prints the reason a run stopped (credentials redacted) and downloads BIL as an interest-earning cash control (`momentum_pair_v2`). Kernel limits are named constants with direct tests. No real-price result yet; next action is unchanged: run `first_comparison.py` locally and review the decision before proposing another variant.

## 2026-12-02 strategy change
Retired the 20- vs 60-day bracket pair before any real-price run; replaced it with the frozen monthly rotation protocol (`docs/rotation-protocol.md`). Next action: run `first_comparison.py` locally; it prints the rotation summary. Advancing contenders get a fresh-date test, not trading authority.
