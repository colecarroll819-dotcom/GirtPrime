# Raw-price accounting and paper-account diagnostics (v0.10)

## Scope and dependencies
`raw_marks.extract(warehouse_path, batch_id, session, universe)` reads a frozen Alpaca raw SIP daily-bar batch, recomputes page hashes and the normalized batch ID, and parses exact close values from stored provider JSON. It rejects adjusted data, missing or duplicate symbols, mismatched raw/normalized rows and changed local evidence. It is read-only and verifies local consistency, not provider authenticity or point-in-time availability. Download raw data independently from all-adjusted research data using `warehouse_ingest.py alpaca --adjustment raw`. Do not reuse this snapshot as a licensed public data export.

`raw_accounting.RawLedger` is a separate, append-only cash/share accounting pilot. Start with cash and an explicit universe. Pass a completed session dictionary containing the output of `extract`, `action_coverage='reviewed'`, `actions`, `fills`, and `payments`. These three lists must come from separately reviewed event records; empty lists are an assertion of no events, not verified coverage. Never auto-assert that a provider feed is complete. The `source_sha256` is the warehouse batch ID. `apply` commits evidence and the derived state atomically, verifies all prior transitions, and is idempotent for identical replays. Hash chains are local consistency checks, not external attestations. Full replay on each apply is intentionally simple and may require later checkpointing for scale.

Example shapes (synthetic values only):

```python
from raw_marks import extract
from raw_accounting import RawLedger
ledger = RawLedger('artifacts/raw.sqlite', '1000', ['SPY'])
marks = extract('warehouse/market.sqlite', batch_id, '2026-11-25', ['SPY'])
ledger.apply(dict(**marks, action_coverage='reviewed', actions=[],
                  fills=[dict(id='fixture-fill', symbol='SPY', side='BUY', qty='2', price='100', fee='0')],
                  payments=[]))
```

Supported events: `split` with `id`, `symbol`, `effective_session`, integer `new` and `old` ratio; `cash_dividend` with `id`, `symbol`, `effective_session` (ordinary ex-date), `credit_session` (reviewed exchange session when cash confirmed available), `per_share`. Payment events have `id`, `symbol`, `action_id`, `amount`. All amounts are decimal strings, not floats. Before fills, apply splits to existing shares and accrue ordinary cash dividend entitlement from prior-close holdings. At close, confirm dividend payments explicitly. Receivables count toward economic equity but are not spendable. Sales credit unsettled cash until the next XNYS session; buys debit settled cash immediately. This is a conservative T+1-era-only model (from 2024-05-28), not a historical settlement model for 2016–2024. No margin, borrow, shorting, transfer, tax, cost-basis, or actual settlement confirmation. Cash precision to 12 decimals and share precision to six decimals; reject nonrepresentable amounts rather than silently round. Split cash-in-lieu, special dividends, reorganizations, simultaneous actions on one asset, missing confirmed payments and unsupported action types require review. No automatic corporate-action ingestion or proof of coverage. The ledger has no broker authorization and is not the signal-driven simulation kernel. Existing adjusted-price ledgers are not migrated into it.

## Alpaca GET-only diagnostics
`broker_readonly.py` uses exactly three allowlisted GET endpoints on `https://paper-api.alpaca.markets`: `/v2/account`, `/v2/positions`, and `/v2/orders?status=open&limit=500&nested=false`. No redirect, no URL override, no POST/PATCH/DELETE, no live endpoint. Uses local `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY`. Fetches two consecutive snapshots and rejects differing normalized account cash/positions/open orders or >30-second collection. This reduces some races but is not an atomic broker snapshot. Refuses possibly truncated open-order responses, short/non-equity positions and unknown flags. CLI prints only a sanitized diagnostic and does not persist credentials, IDs or raw account data. `--ledger` compares expected cash and quantities without mutating the ledger; matching values are not authorization. It does not bind an account ID to the local genesis, reconcile order activity history, verify settlement, or establish a fresh asset-level plan. Do not treat buying power as settled cash. Even a match has `order_authorized=false` and `settled_cash_not_verified`.

Run locally with existing paper credentials:

```
python broker_readonly.py
python broker_readonly.py --ledger artifacts/raw.sqlite
```

Second command is diagnostic only and currently reports nonzero exit due to unverified settled cash. Use a reviewed account/ledger pairing. No broker call in CI. Do not place paper or real orders from this module.

Reference contracts: https://docs.alpaca.markets/us/reference/getaccount-1 ; https://docs.alpaca.markets/us/reference/getallopenpositions ; https://docs.alpaca.markets/us/reference/getallorders-1 ; https://docs.alpaca.markets/us/reference/corporateactions-1 ; https://docs.alpaca.markets/us/reference/stockbars . API coverage and field values have not been tested with actual account credentials.

## Validation and next steps
16 new offline regression cases, including warehouse-to-ledger fixture, split equity conservation, ordinary dividend entitlement/payment, holiday settlement, unsettled-cash rejection, duplicate and tampered session rejection, broker mismatch and GET-only transport. All 134 distinct integrated cases passed across batches; first full suite timed out after 106 passing cases, then 34 final-module cases passed (6 repeated). No real market data or holdout was opened. Next: verify provider access and actual corporate-action coverage, establish source-certified event mapping and reconciliation against paper account activity; add immutable broker identity/settlement evidence, unify raw-price execution with research signals, then supervised scheduler. No live trading.
