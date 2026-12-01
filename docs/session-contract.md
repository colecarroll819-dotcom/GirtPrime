# Managed session contract v2 (v0.9)

Scope: offline virtual execution from locally reviewed collection exports. The default CLI now requires a locally timestamped pre-open commitment; retrospective mode is explicitly separate. No broker adapter, order submissions, scheduling, live eligibility or real-money approvals. This is not a point-in-time certified forward paper trading system: the full collection is obtained after the execution day closes and historical adjusted prices can be revised. Do not run against a reserved real holdout or claim forward results. This interface remains manual pending independent source validation and scheduling.

## Contract

- `strategy_artifact`: canonical versioned, rule-only baseline configs (48 by default), $1,000 each, 10 bps per side, fixed first session, exact source file hashes, Python and relevant package versions. These are unqualified controls, not winners. Changing code/dependencies/configuration requires a new reviewed cohort. No ML/model serialization or economic-feature decisions in this version.
- `initialize`: new ledger only (exclusive file creation), no implicit migration. Supervisor initialized and cohort frozen. Incomplete initialization can leave a file that needs manual inspection; never automatically reuse it.
- `read_collection`: read receipt and each export once; compare SHA-256 and metadata, validate batch linkage, source/feed/adjustment, exact current session, and independently audit the captured market bytes against XNYS dates, symbols, OHLCV. Macro export is integrity-checked but not used to generate signals. Raw provider authenticity and normalized warehouse DB are not independently attested at this boundary.
- `build_inputs`: physically excludes execution-day bars from strategy scoring. Cache rule signals by family/lookback. Hash normalized full prefixes before and after the session (ordered date/symbol keys and little-endian float64 OHLCV). Preserve identical start date on each refresh. Reject any prior history revision, including adjusted price changes, rather than silently repricing held positions. This is intentionally conservative and can require manual intervention around corporate actions. First-session prefix is accepted only after review; no point-in-time price claim.
- `verify_session`: invoked in the same SQLite write transaction as the supervisor guard, session, fills, equity and `session_inputs` insert. Verify cohort config/runtime/hash, input hash, prior evidence fingerprint, historical prefix continuity, exact replay evidence. Unmanaged API calls cannot advance a managed ledger without provenance. Concurrent identical replays are no-ops; inconsistent replays fail closed. Prior evidence checks cover the immediately preceding session, not a full forensic chain audit. SQLite and local source are trusted, so hashes are not signatures or security against malicious local writers.
- `run`: one currently due completed session only, no unattended backfill. Failure attempts to persist supervisor stop, requiring explicit reset; abrupt process death may leave no latch, but SQLite transaction atomicity remains. A new run after code upgrade requires review/new ledger, not an automatic migration. Retain reviewed export folders locally alongside ledger for reproducibility.

## Development commands (only after data and holdout review)

```
python -m unittest -v test_session_contract
python session_contract.py init --ledger artifacts/managed.sqlite --confirm "REVIEWED VIRTUAL ONLY"
python forward_commit.py --ledger artifacts/managed.sqlite --collection collections/<prior-finalized-export>
# After the next session closes and the 30-minute finalization buffer expires:
python session_contract.py cycle --ledger artifacts/managed.sqlite --collection collections/<reviewed-current-export>
```

The CLI uses real UTC clock and XNYS schedule; test code can inject clock. Default init locks the next session in the preparation window; `--retrospective` explicitly selects the currently due completed day. Only fresh ledgers are supported. Do not use the CLI to run an experiment before review. Existing legacy offline simulations remain supported separately.

## Test evidence
11 new tests: mocked warehouse collector to two consecutive sessions, restart/replay, same-day score exclusion, coherent revised history rejection, hash and freshness rejection, frozen cohort/runtime, unmanaged bypass rejection, atomic rollback after fills on provenance failure, concurrent full 48-bot replay, prior and current evidence tampering. Full suite 103 tests passed locally on Python 3.13.5 in 20.195 seconds. All data mocked or synthetic. Windows setup, remote CI, actual provider access and order reconciliation unverified.

## Next
Certify point-in-time market history and handle corporate actions rather than relying on all-adjusted bars; add reproducible fitted ML artifacts only after qualification. Then asset-level target integration and read-only broker reconciliation. No unattended trading before these are validated.
