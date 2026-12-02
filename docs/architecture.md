# Integrated architecture v0.11

## Module boundaries
| Layer | Module | Interface / status |
|---|---|---|
| Provider ingestion | warehouse_ingest, download_data | Read-only provider adapters; mock-tested; download_data is legacy standalone path |
| Source catalog | warehouse, warehouse_features, collect_research | Immutable-by-API batches, raw hashes, vintage-aware exports and collection receipts; not an externally authenticated archive |
| Data preflight | audit_panel | Complete ETF/date coverage, OHLCV and exchange-calendar checks |
| Discovery baseline | research_discovery | Exact hashed market export, independently re-audited; 96 configurations, discovery only; manifest and candidate artifact |
| Statistical diagnostics | research_stats | Paired circular-block bootstrap, Holm across all configurations and controls, pre-fold calibrated passive control |
| Strategy features | lab, reversion_lab, evolution_lab, macro_lab | Causal price signals, experiments, ML filters, price and macro regimes |
| Daily execution | execution_kernel | Pure transition State + cfg + bars + signals -> next State + fills; shared between lab.simulate and paper_engine.step |
| Persistence | paper_engine | SQLite cohort transaction, identical replay no-op, immutable configurations |
| Managed session contract | session_contract | Audited snapshot, rule-only artifact, prior-close scoring, prefix continuity, transactional session evidence; offline virtual; default pre-open commitment |
| Pre-open preparation | forward_commit | Frozen prior-close inputs and scores, local timestamp, exchange deadline and prefix continuity |
| Asset targets | portfolio_targets | Explicit sleeve weights translated into net capped symbol exposures and offline intents |
| Safety | supervisor | Calendar/interlock guard; offline diagnostics; not independent daemon |
| Allocation | allocator_lab | NAV sleeve proxy, not executable orders |
| Order intent | order_planner | Net account targets, staged sell/buy plans; offline |
| Raw execution accounting pilot | raw_marks, raw_accounting | Exact raw marks from locally verified warehouse batch; explicit split, dividend, settlement and fill events; separate ledger |
| Broker diagnostics | broker_readonly | Paper GET-only cash/holdings/open-orders snapshot comparison; no authorization |
| Fill lifecycle | fill_journal | Offline state machine; not broker/account reconciliation |
| Presentation | *_dashboard, operator_demo | Optional static outputs; no role in trading decisions |

## Shared execution contract
Account limits are named constants at the top of `execution_kernel.py`: at most 3 funds, 30% per purchase, 85% invested, no new buys after a 2% daily equity drop, and a permanent halt at a 10% drawdown. Changing any of them is a new research protocol.

All entry decisions are derived from prior completed close; next-open fill proxy, stop-first ambiguous bars, explicit friction, fractional quantity rounding, same position limits. An opening drawdown breach latches a halt even if prices recover intraday. Research liquidates at its scheduled sample end; continuous virtual ledger does not. `lab.simulate` retains prior public metrics/trade shape (maps halt reason to `drawdown_halt`), while persistence preserves its original schema and `halt` reason. The pure kernel has no I/O and copies input positions. Persistent position schema does not store entry dates; research does in memory. No schema migration required in this change. Existing research results are not comparable to v0.6 without rerunning, because gap-halt semantics changed.

## Actual real-data workflow
1. Import complete source, run local tests and CI.
2. Verify Alpaca/FRED access locally, then collect a frozen export via `collect_research.py`. Audit provenance and adjustments; do not upload data or secrets.
3. Run `research_discovery.py --market <collection>/market_data.csv --out <new results dir>` only after review of the discovery protocol and data. The runner hashes exact bytes, re-audits the copy, records code/dependency hashes/versions, and slices the first 80% before feature/model evaluation. Candidate artifacts are not deployment approvals.
4. Review paired block-bootstrap diagnostics and volatility-targeted passive benchmarks (`docs/statistical-validation.md`); finalize protocol before separate holdout evaluation. Do not run legacy `lab.py` full qualification on the real dataset until review. Macro discovery remains optional, not yet unified into baseline runner.
5. Authenticate point-in-time market data and implement corporate-action accounting before using a refreshed adjusted-price panel to maintain an ongoing ledger.

## Safety gaps / non-goals
Local hashes verify consistency, not authenticity. Vendor adjustments may revise historical prices. Managed virtual sessions now record audited collection hashes, exact inputs and artifact identity atomically with ledger state. Local exports are consistency-checked, not authenticated; default pre-open mode commits prior-close signals before open using a trusted local clock; retrospective mode remains explicitly labeled. No real broker adapter, actual account reconciliation, automatic scheduling, deployment, or verified statistical edge. Research allocation still uses NAV proxies; the new target bridge takes explicit weights, not a validated dynamic allocator, and generates only offline intents. CI needs remote source import and an actual run. Do not add an unattended daemon until these boundaries are addressed.

## v0.10 raw-price boundary
The adjusted-price simulator remains a research proxy. `raw_accounting` is an explicit T+1-era cash/share ledger, with ordinary split/dividend support and reviewed event requirements. `raw_marks` checks raw SIP provenance, not vendor completeness. `broker_readonly` is a non-atomic, double-read paper account diagnostic and cannot authorize execution. See `docs/raw-accounting.md`; settlement confirmation, corporate action ingestion, account identity binding and signal-driven raw execution are pending.

## v0.11 integration boundary
`cycle_worker` coordinates a single offline prepare/execute tick using managed ledger evidence and a local runtime lock; no installed scheduler. `activity_reconcile` performs account-bound, paginated paper GET-only diagnostics against reviewed raw evidence, never importing fills or authorizing orders. `raw_target` freezes reviewed prior-close sleeve weights and produces hypothetical raw-open fills through the central planner and shared opening accounting; it does not advance the reviewed raw ledger. See `docs/operational-integration.md`.

### Active research line: monthly rotation (`rotation_v1`)

`first_comparison.py` now runs `rotation_lab.compare`: two frozen contenders (100% monthly rotation; 60% SPY core plus a 40% rotation slice) against adjusted SPY and BIL cash on the three development folds. Rules and pass criteria are in `docs/rotation-protocol.md`, frozen before any real-price result. Rotation trades through `execution_kernel.rebalance`, a pure target-weight transition beside `advance`; idle cash earns BIL's return. Output is `comparison.json` plus a plain-text `summary.txt` printed to the terminal.

### Retired: first momentum pair

The section below describes the earlier bracket-trading pair. It is kept for its tests and history but is no longer run by `first_comparison.py`.

### First research generation

Run `python paired_discovery.py --market panel.csv --out results_pair_001` on an audited Alpaca SIP all-adjusted warehouse export. The shared discovery loader withholds the final 20% before scoring. Both momentum genomes start each of three chronological development folds with $1,000. The challenger changes the parent's lookback from 20 to 60 sessions. Only the signal changes: `lab.simulate` caps holding time at `min(20, lookback)` sessions, so both rules still sell within 20 sessions, and both keep the 2% stop and 4% target. Expect a small effect; a holding-period test would be a separate, later change. At both 10 and 30 basis points per side, it must beat each of the parent, adjusted SPY buy-and-hold and cash (protocol `momentum_pair_v2`: cash is buy-and-hold of BIL, a Treasury-bill fund downloaded as a separate audited batch the strategies cannot trade; practice runs without it use 0%) in at least two folds and on average. It needs 20 closed trades per cost scenario, drawdown below 10% in every fold and zero halts. Ties retain the parent. The decision selects a parent for further research only. Future mutations informed by these results require fresh evaluation dates.

User-facing results should assume no finance background. Lead with the development stage, what this run demonstrates and the next milestone. Define trading terms alongside the numbers. Synthetic results demonstrate software behavior. Historical results describe the tested dates. Report the compounded daily returns for evaluated 2020 dates and other evaluated dates separately, using the same simulated positions and resetting the return baseline at each fold boundary. This diagnostic does not select a strategy.

From the project directory with dependencies installed, run `python first_comparison.py` (Windows PowerShell: `.\.venv\Scripts\python.exe first_comparison.py`). The command uses local Alpaca environment variables or hidden terminal prompts, downloads the fixed 2016-01-01 through 2026-11-30 market snapshot, audits it and prints the local dashboard link. Each run creates a fresh result directory under warehouse/.
