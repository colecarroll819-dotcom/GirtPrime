# GirtPrime data warehouse — v0.3 research preview

## Architecture and status

The core is a local SQLite database (`warehouse/market.sqlite`) with original response payloads keyed by SHA-256, immutable ingestion batch identifiers, normalized market bars, and macroeconomic vintage intervals. An identical batch replay is a no-op; a revision creates a new batch. Each export explicitly selects batch IDs and produces a content hash and provenance manifest. Transaction rollback prevents partially ingested batches. The market warehouse is separate from the existing virtual portfolio database.

Bronze: original response bytes, content hashes, ordered batch membership. Silver: validated OHLCV, dated macro vintages, explicit feed/adjustment conventions. Gold: audited market CSV and a daily vintage-aware feature CSV (value, observation date, vintage start, observation age and missingness). This feeds the existing daily-bar research engine without converting it to a new database API. The v0.4 economic discovery module consumes macro features as experimental entry gates; see `economic-intelligence.md`. A one-command full refresh is available, but no scheduler or live order endpoints exist. API responses are fixture-tested, not live-tested.

DuckDB was unavailable in the test environment; the tested core uses SQLite. An optional `warehouse_parquet.py` adapter exports a normalized batch for DuckDB/Parquet analytics; requires separate installation of DuckDB, not yet executed. No paid database is necessary.

## Data sources

- Alpaca: all 15 ETFs, SIP daily bars, `all` adjustment for the existing research engine; `raw` for cross-provider comparison. Historical adjusted bars are not certified point-in-time prices or executable fills; corporate action accounting remains future work.
- FRED/ALFRED: observation vintages via output_type=1, full real-time interval, paginated; missing values remain null. As-of date D only uses vintages valid on D-1 calendar day. Same-day releases excluded conservatively; this does not certify intraday release times or vendor corrections. Features use latest observation known at that cutoff and report its age. A missing latest value remains missing rather than silently backfilling.
- Massive: unadjusted daily bars for cross-provider comparison only. Free account history and rate limits apply; select a recent interval. Differences are flags, not proof of which vendor is correct.
- Cboe: historical VIX CSV archive. Not a vintage archive, so strict historical as-of queries are blocked; FRED VIXCLS vintages are the alternate research input.

Provider references:
- https://docs.alpaca.markets/us/reference/stockbars
- https://fred.stlouisfed.org/docs/api/fred/series_observations.html
- https://massive.com/docs/rest/stocks/aggregates/custom-bars
- https://www.cboe.com/tradable-products/vix/vix-historical-data/

## Local workflow (PowerShell, after dependency installation)

Use keys only in local session environment variables. Never put keys in CLI arguments, source, chat, GitHub or logs. Repeat the secure prompt for each provider when ready. Do not push raw market data, feature exports or databases; use `warehouse/` for all exports.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m unittest discover -v
$env:APCA_API_KEY_ID = [System.Net.NetworkCredential]::new('', (Read-Host 'Paper API key' -AsSecureString)).Password
$env:APCA_API_SECRET_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'Paper API secret' -AsSecureString)).Password
try {
  & $py warehouse_ingest.py alpaca --start 2016-01-01 --end 2026-11-30
  if ($LASTEXITCODE -ne 0) { throw 'Alpaca ingest failed' }
} finally {
  Remove-Item Env:APCA_API_KEY_ID, Env:APCA_API_SECRET_KEY -ErrorAction SilentlyContinue
}
& $py warehouse.py status
```

Use the printed Alpaca batch ID in place of `ALPACA_BATCH` below. Research export checks calendar coverage, all 15 symbols, valid bars and zero-volume rules before publishing. Review the manifest and data audit before running any real-data holdout. Report only the audit summary, not licensed data.

```powershell
& $py warehouse.py export ALPACA_BATCH warehouse/market_data.csv --research
```

FRED (optional; do not buy subscriptions):

```powershell
$env:FRED_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'FRED API key' -AsSecureString)).Password
try {
  foreach ($s in 'DFF','DGS10','DGS2','T10Y2Y','UNRATE','CPIAUCSL','VIXCLS') {
    & $py warehouse_ingest.py fred --series $s --start 2015-01-01 --end 2026-11-30
    if ($LASTEXITCODE -ne 0) { throw "FRED ingest failed for $s" }
  }
} finally { Remove-Item Env:FRED_API_KEY -ErrorAction SilentlyContinue }
& $py warehouse.py asof FRED_BATCH 2020-03-16
& $py warehouse_features.py --market ALPACA_BATCH --fred FRED_BATCH_1 FRED_BATCH_2 --out warehouse/macro_features.csv
```

Use one actual batch ID per FRED series. Macro features are saved independently; the v0.4 macro discovery runner consumes them. Cboe can be downloaded without an API key:

```powershell
& $py warehouse_ingest.py cboe --start 2016-01-01 --end 2026-11-30
```

Massive comparison: obtain an Alpaca raw batch over a recent date range covered by the free plan, then obtain the same period for SPY from Massive (using `MASSIVE_API_KEY` locally). `warehouse.py compare ALPACA_RAW_BATCH MASSIVE_RAW_BATCH` reports overlap, unmatched keys and close-price differences above 0.5%. Unmatched symbols are expected if only SPY is downloaded. No forward filling or vendor merging.

Optional analytics export (untested here):

```powershell
& $py -m pip install 'duckdb>=1.4,<2'
& $py warehouse_parquet.py ALPACA_BATCH warehouse/bars.parquet
```

## Test evidence and boundaries

12 warehouse tests passed, 53 total integrated regression tests passed on Linux. Tests cover replay, revision isolation, raw hash verification, transaction rollback, invalid OHLCV, duplicate rows, vintage timing/overlap, macro alignment, fixture provider pagination, raw close comparison and full research panel export. Live API semantics, vendor corrections, corporate action ledger, publication timestamps, comprehensive quality/stale-price checks, normalized-row corruption audit, incremental ingestion, scheduler, multi-process operations and optional Parquet export require further validation. This is a research preview, not a production trading system. No real market strategy has qualified. Back up the warehouse using SQLite's backup API or a fully stopped process; do not copy only a live WAL database file.
