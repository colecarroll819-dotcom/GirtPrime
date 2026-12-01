# GirtPrime reliability preview — v0.5

No real or paper brokerage orders, always offline for supervisor/intent tests. A paper-broker adapter, market ingestion scheduler and production service have not been implemented.

## Operator workflow

On the personal PC after importing the v0.5 source, run `powershell -ExecutionPolicy Bypass -File .\Initialize-Local.ps1` from the project folder. It creates a local Python 3.13 environment if missing, installs the pinned requirements, runs all offline tests and opens a static operator report. Installation uses the normal Python package index. No credentials are needed. The demonstration deliberately injects a virtual emergency stop and has no live data collection. A BLOCKED display is the correct result. Never use demo output for real-market research. Do not install on a managed work machine.

## Supervised virtual ledger

`Supervisor(PaperEngine(path))` attaches the supervisor state and event journal to the same SQLite ledger as virtual fills. Once attached, ordinary `PaperEngine.session()` calls without a guard are rejected. `Supervisor.cycle()` checks the latest XNYS session completed at least 30 minutes ago, the exact 15-symbol universe, asserted previous-close signal date and session sequence. It checks ledger integrity and a persistent stop flag inside the same transaction that applies virtual fills. A failed cycle normally records a durable global stop; if the database is unavailable, persistence cannot be guaranteed and the operation fails. Operator stop serializes against virtual transactions; an already-running transaction may finish before the stop commits. It blocks subsequent sessions rather than liquidating positions. Per-bot drawdown stops are separate and are not reset by clearing the supervisor latch.

```powershell
.\.venv\Scripts\python.exe supervisor.py --ledger results_operator_example/virtual.sqlite --html results_operator_example/status.html
.\.venv\Scripts\python.exe supervisor.py --ledger results_operator_example/virtual.sqlite --stop
.\.venv\Scripts\python.exe supervisor.py --ledger results_operator_example/virtual.sqlite --reset
```

Replace the example path with an actual existing ledger. Reset requires typing `RESET VIRTUAL ONLY` and a ledger integrity check; it cannot bypass the next cycle's validation. Do not reset without reviewing the reason. The report returns exit code 1 for a blocked check, including an absent collection. For a frozen collected dataset, add `--collection results_your_collection` to verify receipt/manifest/file hashes and the expected latest session. This is a separate diagnostics check, **not yet an atomic prerequisite to `cycle()`**. It checks local consistency, not market-data authenticity or feature-level freshness. Signal provenance and clock are caller assertions; local functions are not an authentication boundary. A 30-minute buffer is a conservative assumption, not proof of vendor finality. No automatic catch-up, no automatic reset and no scheduler daemon. The existing historical replay does not use this supervised path.

## Offline fill reconciliation journal

`FillJournal` accepts only local offline order-planner outputs. The journal registers one active plan, validates deterministic intent identifiers, and tracks cumulative quantities and notionals as reports arrive. Simulator-supplied sequence numbers begin at zero and must be contiguous. Exact duplicates are no-ops, including after restart. Partial fills, filled, canceled and rejected terminal states are modeled. Overfills, conflicting replays, sequence gaps, unknown intents and invalid transitions latch a persistent block. No reset API is provided for this journal; inspect and reconcile before any future recovery design. No broker fill polling, no cash or holdings mutation, and no real API sequence contract is assumed. A new plan after terminal reports still requires a fresh account snapshot upstream; that is not verified by the journal. Terminal cancellation followed by a late fill is treated as ambiguous and blocks rather than guessing. Unresolved intents are never resubmitted automatically.

## Verification and remaining work

82 local unittest cases passed (62 existing + 11 supervisor + 9 fill journal). Faults include incomplete data/provider fixture failure (existing tests), market gap and drawdown (existing tests), partial fill and report conflicts, stale/missing sessions, ledger balance corruption and an actual subprocess exit inside a virtual transaction. The crash test confirms transaction rollback and exact replay in the local SQLite environment; it does not simulate loss of electrical power, disk failure or external orders. Abrupt exit cannot itself write a stop event. Recovery and replay are demonstrated only in a test, not automated in production. The static operator report is not a live control UI. Windows script untested. Actual providers, data authenticity, research-vs-execution parity, live broker reconciliation, clock synchronization, multi-process supervision, heartbeat, alerts, disk-space monitoring, asset-level allocator integration and unattended scheduling remain open. No strategy has qualified on real market data. No live trading eligibility.
