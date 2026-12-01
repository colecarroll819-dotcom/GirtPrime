# Operational integration v0.11

Offline prototypes only. No real/paper brokerage orders, no running service or installed scheduled task, and no real data accessed during development. Use a new reviewed managed cohort because the runtime fingerprint changed.

## One-shot worker

`cycle_worker.tick(ledger, collections, runtime)` uses a bound runtime directory and one SQLite writer transaction to coordinate one virtual transition per invocation. It reads the authoritative managed ledger on each tick, checks the cohort, supervisor, prior session evidence and exchange calendar, then either prepares the next prior-close commitment, processes the completed session, waits for finalized data, or stops on a missed deadline. `session_contract.run` additionally checks the post-close/pre-next-open window before and after reading the collection (not an external exchange clock or a hard real-time commit deadline).

Collections are manually produced under `collections/YYYY-MM-DD/`. A missing/in-progress/failed collection returns `WAIT_COLLECTION`; if a deadline passes the worker latches the virtual supervisor stop. There is no automatic catch-up, recovery reset or provider retry. Local worker heartbeat is an atomic replacement diagnostic, not an execution authorization. `RUNNING` can remain after abrupt exit; the ledger, not the heartbeat, determines whether work already committed. Runtime lock applies to one configured directory; underlying ledger still protects concurrent session writes. A crash can roll back the worker's clock/binding update while preserving an already committed ledger transition. No independent watchdog is installed. Use a local disk, not shared/synced storage. Trusted clock, single configured worker and filesystem permissions required. No remote notifications or OS service setup. Example only after local validation and explicit approval:

```
python cycle_worker.py --ledger private/virtual.sqlite --collections collections --runtime private/runtime --confirm "REVIEWED VIRTUAL ONLY"
```

## Account activity diagnostics

`broker_readonly.activity_page` builds only the fixed paper GET activity endpoint, with exact date, asc order, page size 100 and encoded bounded token. API references: https://docs.alpaca.markets/us/reference/getaccountactivities-2 and https://docs.alpaca.markets/us/docs/account-activities. No API keys in output; `broker_readonly.py` displays a local account identity hash for reviewed binding. The hash is not a secret or authentication proof; don't publish account-specific diagnostics.

`activity_reconcile.audit` pins that account hash, double-reads all unfiltered activity pages and account state, checks exact fill IDs/side/quantity/price, partial-fill progression within the requested day, and ordinary dividend credits against an existing reviewed raw session. It flags every unsupported activity (splits, fees, transfers, corrections, special dividends and others) rather than silently interpreting it. Same-day fills outside regular session, incomplete pagination and unstable reads are rejected. Current account balances are a separate diagnostic, not historical settlement proof. Non-trade reports may arrive late; identical consecutive reads don't prove completeness or atomicity. Account cash and positions are never changed. No inferred fees, no inferred settled cash, no import of broker records. Exit nonzero when any issue remains, including permanently unverified settled cash. Example:

```
python activity_reconcile.py --ledger private/raw.sqlite --session YYYY-MM-DD --account-hash REVIEWED_LOCAL_HASH
```

## Raw-target preview

`raw_target.freeze` reads verified prior-close virtual sleeve evidence using `portfolio_targets.sleeve_evidence`, binds explicit reviewed allocation weights to a raw-ledger chain and runtime hashes, and returns a locally timestamped commitment before the next opening. `raw_target.preview` verifies the same commitment, raw opening/closing prices and prior chain, then uses the central order planner with the shared raw accounting opening state after settlements and reviewed actions. It applies a sell-only phase when sales are needed, otherwise models buys at the raw open with explicit assumed cash friction. Dividend receipts cannot finance opening orders before their confirmed credit. Today's close cannot affect modeled opening fills; it is used for ending valuation only. A historical close drawdown breach or opening breach generates a hypothetical liquidation instead of entries. The raw ledger still has no persistent simulated opening-halt latch; preview does not advance it. The comparison uses historical close equity and current opening equity, not a complete intraday risk path. Receivables count toward equity but are not included in the planner's spendable equity, a conservative approximation.

Commitment/preview CLI writes new files exclusively. This is an offline next-open sizing proxy, not an actual fill model or a durable broker order commitment. Local timestamp and self-hash are not external evidence; a privileged local editor could rewrite both. No ledger writes or brokerage order actions. Never import hypothetical fill output into the reviewed raw ledger or activity reconciliation. Raw market bars and action coverage still require manual provider verification. Allocation is explicit, not an automatically qualified policy. No same-day high/low execution, intraday price improvements, lot-specific taxes or liquidity modeling. Prior virtual positions are adjusted-bar proxy exposures, not shares; only weights are transferred.

```
python raw_target.py freeze --virtual private/virtual.sqlite --raw private/raw.sqlite --allocation private/weights.json --out artifacts/target.json
python raw_target.py preview --commitment artifacts/target.json --raw private/raw.sqlite --warehouse warehouse/market.sqlite --batch RAW_BATCH_ID --reviewed-actions private/actions.json --out artifacts/preview.json
```

Use new output paths for each run. Allocation JSON maps frozen bot IDs to exact decimal weights. Action JSON has `day`, `coverage` (`reviewed`), `actions`, `payments` matching `docs/raw-accounting.md`. Never attest coverage without review.

## Tests

159 distinct local regression cases passed across batches (120 general, 21 managed, 16 raw-target/worker, two additional deadline/failure tests; activity suite reran after CLI exit-code fix). The actual managed-to-raw fixture uses mocked provider records and actual collection/session/target code; no real financial claims. Existing v0.10 ledger artifacts need separate preservation and a new reviewed cohort for v0.11. See `docs/next.md` for remaining P0 gates.
