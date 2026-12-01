# Economic intelligence — discovery preview v0.4

The existing price-trend classifier stays unchanged. New macro overlays are experimental entry gates, not a deployed economic forecasting model. The FRED vintage export uses data through the previous calendar day; a close-t signal can enter at the next session's modeled open. Existing exits and risk limits are unchanged. No macro guard forces liquidation.

## Frozen initial hypotheses

- VIXCLS >=25 flags stress. T10Y2Y <0 flags inversion. DFF increase of >=0.25 percentage points over 63 market observations flags tightening (<=-0.25 easing). These are provisional fixed thresholds, not optimized or validated causal claims. Rate change compares two historical as-known readings, not revised observations. VIX and curve age <=7 calendar days; funds rate <=10. Missing/stale data and warmup are unknown, not automatically favorable. All macro variants require complete coverage. Macro-only indicators cannot prove recession or economic regime.
- Five fixed strategies: momentum30, RSI10, z20, breakout60, relative20. Six policies: price-only; coverage control (same missingness gate but no macro condition); VIX, curve, policy-rate guards; combined guard. All are independent $1,000 experiments. 3 disjoint discovery windows (35–80% of panel), 10/30 bps per side. The final 20% is excluded from feature calculations and simulation; input audit and coverage collection may inspect input metadata/values across the full period but no holdout returns are computed. Do not select or retune on the holdout. Use separate real-data qualification later. CSV hashes, input batch identities, thresholds and strategy configs recorded.
- Price-only vs coverage control isolates effects of missing data. Macro policies vs coverage control isolates extra gating under identical coverage, but a matched-exposure benchmark is still required to attribute any performance difference to genuine macro information. The original simulator's adjusted-price accounting and opening drawdown caveats remain.

## One command data collection (after setting local credentials)

Use existing secure PowerShell prompts for `APCA_API_KEY_ID`, `APCA_API_SECRET_KEY` and `FRED_API_KEY`. Do not paste secrets in chat, scripts or Git. See `docs/data-warehouse.md`. From installed project:

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py collect_research.py --start 2016-01-01 --end 2026-11-30 --out warehouse/first_collection
```

Default downloads the market panel and three required macro series, with 366 days of extra macro history; `--all-series` additionally imports the other FRED series. Read-only provider endpoints; all date ranges explicit, completed dates only. Full refresh, not incremental; use a new directory each time. Receipt records success or failure and completed batch IDs, without provider exception contents or keys. A failed run can leave valid component batches, but is not a complete snapshot. No scheduler or background process. Inspect market calendar audit and macro coverage first. Do not launch real holdout yet. The collection preflight is not comprehensive price certification. API integration has only been mocked. FRED's latest observation can be a missing value, so real coverage may be low; do not silently forward fill.

After data review and explicit approval to start discovery, run:

```powershell
& $py macro_lab.py --market warehouse/first_collection/market_data.csv --macro warehouse/first_collection/macro_features.csv --out results_macro_discovery
& $py macro_dashboard.py --run results_macro_discovery --out results_macro_discovery/report.html
```

The local HTML report includes interactive bot/policy/cost/fold filters. It does not access the network or control the bot. No full interactive browser testing was performed here; report generation and JavaScript syntax were checked. For an entirely artificial software smoke test, use `macro_lab.py --demo --out results_macro_demo` instead. Demo uses seed 401 market data and independently constructed artificial macro features (seed 2026). It is not evidence of economic predictability.

## First synthetic experiment (10 bps per side, descriptive averages)

| Policy | Mean return | Mean close drawdown | Closed trades |
|---|---:|---:|---:|
| Price-only | -3.834% | 8.670% | 607 |
| Coverage control | -3.834% | 8.670% | 607 |
| VIX guard | -3.205% | 7.797% | 479 |
| Curve guard | -3.576% | 5.722% | 304 |
| Policy guard | -3.178% | 5.164% | 354 |
| Combined guard | -1.456% | 3.186% | 119 |

180 strategy simulations + 12 cash/SPY benchmark rows. No policy had positive mean return. Combined guard improved the descriptive mean by 2.378 percentage points vs coverage control, but blocked all entries in the third discovery fold due to the artificial inverted curve. Less exposure, rather than predictive skill, can explain improvement. None is qualified. At 30 bps combined mean return -2.295%, coverage control -7.022%. Do not optimize synthetic thresholds or promote on this basis.

## Tests and next steps

Six macro tests, two collection tests and one dashboard test cover causality, future provenance, freshness/missingness, exact alignment, guards, warmup, mocked collection and audit linkage, tamper detection, failure receipts, and safe HTML embedding. Real API credentials, macro vintage quality and coverage, Windows installer, and optional DuckDB export remain unverified. Next: live read-only collection, market price audit, discovery evaluation, exposure-matched benchmark, execution parity and statistical qualification. An automated scheduler and full operational command center remain pending.
