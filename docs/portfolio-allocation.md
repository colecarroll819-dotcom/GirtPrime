# Portfolio allocation pilot

Requires v0.1 and PRs #6 and #7. Run `python -m unittest -v test_allocator_lab`, then `python allocator_lab.py --out results_allocator_demo`. Seven local regression tests passed. Synthetic only; never submits orders.

Eight preselected sleeves, two per strategy family; fresh synthetic seeds 811, 912, 1013. Simulate sleeves from index 600 through 1499; evaluate allocators over the last 300 sessions with earlier sleeve performance available. No resetting a halted sleeve at evaluation start. Monthly targets based on preceding 126 sessions, 20% minimum top-level cash at rebalance, 25% per sleeve, 40% per family. Adaptive modes use positive trailing mean/volatility scores and reject pairs above +0.8 correlation; regime mode shrinks conditional mean toward unconditional with at least 12 regime observations. Equal baseline preserves unused allocations in cash. Allocator halts permanently on 10% close drawdown, converts to cash next modeled session. Sleeve-level close breaches exclude the sleeve at next rebalance.

## Results (means across three synthetic paths)
| Mode | Return 10 bps | Mean max DD | Mean cash | Return 30 bps |
|---|---:|---:|---:|---:|
| Equal | -0.992% | 1.687% | 79.525% | -0.631% |
| Risk adjusted | -1.468% | 2.544% | 82.514% | -0.019% |
| Regime aware | -1.920% | 2.586% | 78.462% | -1.159% |
| SPY | -4.423% | 19.637% | n/a | -4.805% |
| Cash | 0% | 0% | 100% | 0% |

No allocation approach beats cash on mean return. Equal outperforms adaptive policies at 10 bps. Higher assumed costs change the sleeve halt histories and therefore exposure; the apparent improvement at 30 bps is not evidence that friction is beneficial. Several sleeves already halted in warmup. All results exploratory, from one generator, not investment evidence. No policy selected for deployment.

## Execution caveats
This is a sleeve NAV proxy, not an executable asset-level portfolio. Reallocations use prior-close NAV and modeled sleeve transfers with additional gross-transfer friction; real next-open orders, internal sleeve cash, position-level overlap, minimum order sizes, netting and fill reconciliation are not modeled. Sleeve allocations may drift between rebalances. Close drawdowns understate intraday loss and gaps may exceed modeled limits. The original simulator's known opening-halt limitation remains. No live eligibility or automatic promotion. Next work: combine underlying target positions, aggregate exposures by symbol, calculate executable orders and reconcile fills; evaluate real data against cash and risk-matched passive controls before choosing policy.
