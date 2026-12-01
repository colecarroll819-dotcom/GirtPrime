# v0.9 offline forward execution contract

Default managed CLI mode `PREOPEN_VIRTUAL_ONLY` uses schema 2. Existing v0.8 schema 1/runtime identities cannot be advanced by this version; preserve old ledgers, start a new reviewed cohort, do not migrate silently. `RETROSPECTIVE_VIRTUAL_ONLY` is available for explicit retrospective diagnostics. Neither is real-money eligible.

## Lifecycle

1. After the prior exchange close plus 30 minutes and before the next XNYS open, initialize a fresh cohort (`session_contract.py init --ledger ... --confirm "REVIEWED VIRTUAL ONLY"`). The next session is fixed. The caller reviews the prior finalized snapshot.
2. `forward_commit.py --ledger ... --collection ...` independently audits the prior-day snapshot, computes rule-only signals, hashes the normalized full history, then writes a commitment with artifact hash, session identity, prior snapshot metadata, timestamp and exact signals. It rechecks the local time after obtaining the database write lock. Duplicate identical preparation is a no-op; changed inputs are rejected. Missing a window stops the cohort, requiring review; no automatic catchup.
3. After execution-day close plus 30 minutes, `session_contract.py cycle --ledger ... --collection ...` verifies the new collection. It uses the frozen signals without recalculating them. Within the SQLite write transaction, the commitment hash, calendar window, strategy identity, historical prefix and exact signals must agree before any fills can commit. The existing input evidence is written atomically with the fills. Replay remains idempotent.
4. `portfolio_targets.plan_from_ledger` reads the latest committed pre-open cohort in a consistent read transaction, checks supervisor status and evidence, reconciles virtual holdings at committed close marks, translates explicit total-account sleeve allocations into underlying asset weights, and calls the offline order planner. It returns provenance plus intents only. No broker adapter, no journal changes.

## Constraints

Weights supplied by caller: <=25% each sleeve, <=40% family, <=80% total. Retain virtual sleeve internal cash, discard halted sleeves, scale common symbol exposures down to <=30%, round down only. Do not redistribute removed exposure. Explicit weights are not qualified dynamic allocation decisions. The planner uses caller-supplied account cash, holdings, quote prices and pending flag; account snapshot is not independently verified, and intent expiry/reconciliation is absent. It rejects unknown account holdings and stopped/stale virtual ledgers. No claim that adjusted historical prices are executable raw-price quantities; only dimensionless sleeve exposure is passed through. Actual orders remain impossible.

## Safety boundary

Local clock, filesystem, SQLite and source are trusted. A local hash is not a signed timestamp or proof of vendor availability. A commit can finish after the last clock check; deadline checking is not an external timestamp guarantee. Adjusted-history changes fail closed; actual corporate actions and dividend cash accounting are unresolved. Prior evidence checks are not a full forensic audit. There is no scheduler, external heartbeat, live market connection, account reconciliation, or automatic execution. Do not run on reserved real holdout data. No trained ML artifacts in the managed cohort. Tests use mock collections and injected historical clocks.
