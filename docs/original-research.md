> Historical documentation: the real-data `lab.py --data` command below is disabled in v0.7. Use audited `research_discovery.py` after review; holdout stays closed.

# GirtPrime — v0.1

**Research-only foundation for a competitive algorithmic trading platform.** No order submission code, brokerage trading connection, or live-money mode exists. The objective is to reject weak strategies, not to force a winner. Not investment advice or a claim of profitability.

## Quick start (Windows PowerShell)

Open PowerShell in the cloned `GirtPrime` folder, and use Python 3.11–3.13 (tested with 3.13.5):

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe lab.py --demo --out results_demo
.\.venv\Scripts\python.exe dashboard.py --results results_demo --out dashboard.html
Start-Process dashboard.html
```

Generate the demo dashboard and results with the commands above; generated results are excluded from Git. The demo is seeded synthetic data, **not real historical ETF prices**. Its business-day dates include some exchange holidays. The demo is a software check, never investment evidence. The initial demo produced one validation finalist, which failed holdout and was rejected.

## Real market data

Create an Alpaca paper account at https://app.alpaca.markets/signup (no real funds required). Generate paper credentials locally. In a PowerShell window, use the following prompts to read the credentials without displaying the secret. They are stored only in that process's environment; close the window after use. Never share keys in chat, commit them, or use live-money credentials here.

```powershell
$env:APCA_API_KEY_ID = Read-Host 'Paper API key ID'
$env:APCA_API_SECRET_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'Paper API secret' -AsSecureString)).Password
.\.venv\Scripts\python.exe download_data.py --start 2016-01-01 --end 2026-11-30 --out market_data.csv
Remove-Item Env:APCA_API_KEY_ID, Env:APCA_API_SECRET_KEY
.\.venv\Scripts\python.exe lab.py --data market_data.csv --out results_real_001 --capital 1000 --bps 10
.\.venv\Scripts\python.exe dashboard.py --results results_real_001 --out real_dashboard.html
Start-Process real_dashboard.html
```

Change `--end` to a completed exchange session when needed. Downloader uses the historical stock data endpoint only; default feed SIP (consolidated), with all corporate action adjustments and pagination. Alpaca documentation indicates historical SIP queries older than 15 minutes may be available without a subscription, but actual account entitlements and endpoint behavior must be verified. If rejected, inspect the account's market-data plan. Do not silently substitute IEX; it has different coverage. Downloader integration was not tested against a real account in the build environment. Alternate input: CSV columns `date,symbol,open,high,low,close,volume`, one row per exchange session per symbol; include SPY. Use consistent corporate-action adjustments. Do not mix vendors or feeds inside a panel. The loader rejects duplicates, invalid bars, weekends and partial panels; it does not yet check a full exchange-session calendar, stale prices, or expected date range. The downloader writes provenance metadata alongside the data; archive it with the input and run outputs.

Official sources:
- https://docs.alpaca.markets/us/reference/stockbars
- https://docs.alpaca.markets/us/docs/market-data-faq
- https://docs.alpaca.markets/us/v1.4.2/docs/paper-trading
- https://escholarship.org/uc/item/4w1110bb (backtest overfitting)

## Experiment design

- Fixed, manually selected 15 ETF universe: SPY, QQQ, IWM, DIA, XLF, XLK, XLE, XLV, XLI, XLP, XLU, XLY, XLB, TLT, GLD. Daily bars only, long-only, fractional-share proxy. This does not constitute a point-in-time universe or a comprehensive survivorship-bias correction.
- 96 configurations: four families (momentum, pullback/reversion, breakout, relative strength) × three lookbacks (10, 20, 60 sessions) × two stop/target pairs (2%/4%, 4%/8%) × two per-trade risk budgets (0.5%, 1%) × ML filter off/on. Strategies share the same trend filter. ML is logistic regression, using seven trailing price/volatility features, with probability threshold 0.5 and target next-session open-to-open return above 0.2%. It is a simple challenger model, not an LLM or a claim of alpha.
- Initial 35% of dates provide history/training. Three chronological 15% validation windows are run independently from identical cash; ML is trained on expanding past history with a two-bar label purge. All 96 configurations are ranked by median validation Sharpe then mean return, with minimum 20 validation trades, positive returns in at least two windows, median Sharpe > 0, no halt and <=10% worst drawdown. At most one eligible configuration per family is frozen before the final 20% holdout. Model weights may refit using pre-holdout data only; not during holdout. No tuning from holdout results: if revised, collect new untouched data. The code emits the frozen IDs but cannot prevent a human from rerunning and tuning on the holdout.
- Final holdout compares frozen candidates against SPY buy/hold and cash, with costs 10/20/30 bps per side by default. A candidate must have positive net return, Sharpe > 1, profit factor > 1.5, drawdown < 10%, at least 30 closed trades, Sharpe above SPY, positive return at stressed costs and no halt at any tested cost. These are provisional screening criteria, not statistically corrected evidence of an edge. No live eligibility is granted, even if all checks pass. Cash is always a valid choice.
- Daily close signals fill at next open proxy. Gap stops use open, not stop level. If stop and target both touched within one bar, stop wins. Cost is modeled by adverse fills, not separate fee line items. Pre-scheduled last bar liquidation at close. No shorting, borrowing or leverage. Up to three positions, each at most 30% of equity, up to 85% gross exposure when entering, fractional units rounded down to 6 decimals, $1 minimum entry. Risk size includes assumed stop-exit friction; gaps may exceed it. Entry caps do not cap marked exposure between rebalances.
- 2% opening-equity loss entry block relative to previous close (not an intraday daily loss guarantee). At a 10% or greater end-of-day peak-to-trough drawdown, halt and liquidate at next open; opening drawdown also blocks new positions for that session. Losses can exceed 10% on gaps. No automated restart. Each validation fold resets independently; the holdout does too.

## Outputs

`validation.csv` — complete ranked grid; `validation_folds.csv` — individual window metrics; `frozen_candidates.json` — finalists; `holdout.csv` — cost sensitivity and benchmarks; `gates.json` — pass/reject checks; `equity.csv` and `trades.csv` — base-cost audit trails; `manifest.json` — data hash, dates, package versions, and configuration count. HTML dashboard is a static local file with leaderboard filtering, not a real-time service. Use a fresh output directory per experiment and preserve the data hash and source control revision.

## Limits and next milestones

1. Obtain real adjusted historical bars and run the frozen experiment. No real market results are available from this build.
2. Audit data against exchange calendar and a second vendor; improve split/dividend handling (adjusted OHLC is an approximation, not a cash-dividend/real-share ledger), spreads, liquidity and execution timing. Open price used for both sizing and fills is an idealized assumption. No partial fills, quote-level liquidity, market impact, commissions beyond the bps proxy, interest, taxes, settlement constraints or broker-specific order limitations are modeled. Daily bar stops are a coarse approximation; benchmark return uses adjusted data and assumes full fractional investment. Sharpe uses zero risk-free rate and 252 sessions/year. ETFs may be correlated; exposure caps are not correlation controls. Static universe introduces selection bias.
3. Add a stricter multiple-testing/robustness protocol (e.g., block bootstrap confidence intervals, deflated Sharpe, parameter-neighborhood stability, regime tests). Three validation windows and one holdout mitigate but do not eliminate selection bias. Current profit factor is based on closed trades; benchmark trade metrics are not comparable. Never promote the best loser.
4. Add persistent virtual portfolios, exchange calendar, scheduled read-only data ingestion, order intent ledger, restart/replay reconciliation, real-time monitoring and alerts. Implement a conservative independent shadow fill engine before connecting a broker paper endpoint. Paper trading does not reproduce market impact, latency slippage, or dividends reliably; use it to verify operations and execution, not prove profitability.
5. At least 90 days of forward paper observation plus adequate sample size; formal risk and security review, kill switch, duplicate order idempotency, broker reconciliation and explicit authorization before considering any real-money execution. This release cannot place any order.

## Tests

`python -m unittest -v` verifies 8 cases: grid uniqueness; prior-close execution; stop-first intrabar ordering; gap stop; cash/P&L accounting; drawdown halt; entry exposure caps; missing data rejection and ML/indicator future-data causality. This is not full production certification. The data adapter requires live integration testing, and paper execution does not yet exist.
