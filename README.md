# GirtPrime v0.11 — integrated development baseline

Research and offline simulated execution only. No live orders, no automatic promotion, and no real-market edge has been demonstrated.

## First local setup

Preferred: on your personal PC, run `powershell -ExecutionPolicy Bypass -File .\Initialize-Local.ps1` from the project folder. It installs dependencies and runs offline tests. Alternatively:

Use Python 3.13 and Git for Windows. From the repository folder in PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -v
```

The combined source tree passed 159 distinct local regression cases on Python 3.13.5 across batches. No monolithic run was completed; the test modules were split to fit the execution environment. Actual provider and brokerage integration remain unverified. Windows setup and actual API access are not yet verified. No synthetic experiments need to be repeated unless diagnosing the installation.

## First real-data milestone (standalone price-only alternative)

Run `powershell -ExecutionPolicy Bypass -File .\Check-Alpaca.ps1` to check paper account credentials and historical SIP access without sending orders. Enter keys only in the local prompt. Then download and audit a frozen input panel:

```powershell
$env:APCA_API_KEY_ID = [System.Net.NetworkCredential]::new('', (Read-Host 'Paper API key' -AsSecureString)).Password
$env:APCA_API_SECRET_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'Paper API secret' -AsSecureString)).Password
try {
  .\.venv\Scripts\python.exe download_data.py --start 2016-01-01 --end 2026-11-30 --out market_data.csv
  if ($LASTEXITCODE -ne 0) { throw 'Download failed' }
  .\.venv\Scripts\python.exe audit_panel.py --data market_data.csv --start 2016-01-01 --end 2026-11-30
  if ($LASTEXITCODE -ne 0) { throw 'Audit failed' }
} finally {
  Remove-Item Env:APCA_API_KEY_ID, Env:APCA_API_SECRET_KEY -ErrorAction SilentlyContinue
}
```

Do not open the real-data holdout yet. Preserve the data and metadata locally; report the audit summary, not your keys or licensed market data. Review exchange coverage, provenance, corporate actions, and the original simulator limitations before freezing the experiment. The audit is a preflight, not comprehensive market data certification.

## Components

| Module | Function |
|---|---|
| lab.py | Original 96-strategy research and historical screening |
| audit_panel.py | Exchange calendar, symbol coverage and zero-volume preflight |
| paper_engine.py | Persistent SQLite simulated portfolios |
| replay_lab.py / paper_dashboard.py | Synthetic replay and static dashboard |
| reversion_lab.py | Indicator and ML-gate experiments |
| evolution_lab.py | Bounded strategy mutations and causal regime detection |
| allocator_lab.py | Portfolio sleeve NAV allocation research |
| order_planner.py | Offline target aggregation and staged net order intents |

The modules are collected into a single importable tree, not yet wired into one continuous trading service. Research and persistent daily-bar execution now share a pure kernel. Sleeve allocation remains a distinct NAV proxy. No broker fill reconciliation or automated order submission. FRED, Massive and Cboe adapters are implemented and fixture-tested; live provider access remains unverified. Do not buy subscriptions. See `docs/economic-intelligence.md` for the new one-command warehouse collection and macro discovery workflow. The earlier standalone download below is an alternative for price-only research.

See `docs/original-research.md` for detailed original methodology, risks and limits. Historical draft PRs #4–9 preserve earlier design notes. The integrated snapshot supersedes the old setup package; avoid merging redundant draft PRs until the integrated branch is reviewed.

## New in v0.4

- `collect_research.py`: read-only full refresh and audited snapshot receipt.
- `macro_lab.py`: vintage-aware economic feature gates, 5 strategies and 6 controls/overlays, discovery-only.
- `macro_dashboard.py`: interactive local experiment report.

Follow `docs/economic-intelligence.md`. No automated scheduling or live trading.

## New in v0.5

- `supervisor.py`: persistent virtual session interlock, calendar-aware preflight and read-only diagnostics.
- `fill_journal.py`: standalone offline cumulative-fill reconciliation.
- `operator_dashboard.py` / `operator_demo.py`: static operator status report and synthetic stop fixture.
- `Initialize-Local.ps1`: personal-PC offline setup and test launcher (Windows untested).

See `docs/supervisor.md` for controls and limitations. No scheduler, broker adapter or automatic execution is enabled.

## v0.6 development baseline

Read `AGENTS.md`, `docs/architecture.md` and `docs/next.md` first. `execution_kernel.py` unifies research and persistent execution. `research_discovery.py` performs audited, discovery-only baseline experiments; do not open the holdout. CI is configured for Linux and Windows, pending source import and a verified run. Earlier synthetic performance results are not current-kernel evidence.

## v0.7 statistical validation
`research_stats.py` integrates paired block-bootstrap comparisons and Holm correction into discovery; see `docs/statistical-validation.md`. The legacy real-data full-run CLI is locked. Source import into the existing integration/v0.6 branch is still pending; no real holdout or live trading.

## Managed session contract (v0.8)

See `docs/session-contract.md`. Audited exports now feed a frozen rule-only cohort through the shared kernel and supervisor, with transactional input evidence and historical prefix continuity. This is a manual offline post-close simulation, not a certified paper-trading service. 103 local tests passed. No real data or broker orders.

## v0.9 pre-open commitments and asset targets

`forward_commit.py` freezes prior-close signals in a local database before the exchange opens. The managed CLI defaults to this mode; `--retrospective` is an explicit diagnostic alternative. `portfolio_targets.py` converts committed virtual holdings and explicit research weights into account-level offline intents with symbol, sleeve and family caps. See `docs/forward-execution.md`. No broker submission, clock authentication, automatic allocation, or migration of existing ledgers.

## v0.10 raw accounting and paper diagnostics

`raw_marks.py`, `raw_accounting.py` and `broker_readonly.py` provide an explicit raw-price ledger, ordinary split/dividend accounting and conservative T+1 settlement plus paper-only GET diagnostics. See `docs/raw-accounting.md`. The raw ledger is not yet integrated into the strategy execution kernel. Provider action coverage and actual account responses remain unverified. No automated brokerage orders.

## v0.11 operational integration

`cycle_worker.py` coordinates one virtual-only calendar transition per invocation, `activity_reconcile.py` compares bounded read-only paper account activity to reviewed raw evidence, and `raw_target.py` connects frozen prior-close sleeve targets to hypothetical raw-open fills without modifying any ledger. See `docs/operational-integration.md`. All actual provider and broker access, corporate-action coverage, automated allocation and unattended scheduling remain unverified or pending.
