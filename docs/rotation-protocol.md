# Monthly rotation protocol (`rotation_v1`)

Frozen 2026-12-02, before any real-price result for this or the earlier momentum pair existed. Replaces the 20- vs 60-day bracket-trading pair as the active research line. Changing anything below creates a new protocol version and needs fresh evaluation dates.

## Why
The bracket rules (2% stop, 4% target, 20-session cap, 85% invested, permanent 10% drawdown halt) structurally limit upside against fully invested SPY. This protocol tests the evidence-backed form of ETF momentum instead: multi-month lookback, monthly turnover, a trend switch rather than a permanent halt.

## Rules (both contenders)
- Universe: the existing 15 ETFs (`lab.UNIVERSE`). BIL is the cash asset only; it is never ranked or bought.
- Decisions use prior completed closes; trades fill at the next open (shared `execution_kernel.rebalance`).
- Rebalance at the open of each fold's first session and of the first session of every calendar month.
- Momentum score: 126-session total return (about 6 months). Hold the top 3 with a positive score, equal weight within the active slice. Unfilled slots stay in cash.
- Trend switch: when SPY's prior close is at or below its 200-session simple average, the active slice holds cash.
- Cash earns BIL's close-to-close total return each session. Practice runs without BIL use 0%.
- Costs: 0.10% and 0.30% per buy or sell, on traded value. Fractional shares to 1e-6. Long only, no borrowing.
- Each fold starts with $1,000 in cash and liquidates at its last close (research-only policy).

## Contenders
| Name | SPY held at all times | Active slice |
| --- | --- | --- |
| `rotation` | 0% | 100% |
| `core_satellite` | 60% | 40% |

## Evaluation
Three chronological development folds from `research_discovery.audited_development_panel`; the final 20% stays sealed. A contender advances to a fresh-date test only if, at both 10 and 30 bps, it:
1. beats adjusted SPY buy-and-hold in at least 2 of 3 folds and on average;
2. beats BIL cash in at least 2 of 3 folds and on average;
3. has an average maximum drawdown no worse than SPY's over the same folds;
4. beats SPY's compounded return over evaluated dates outside 2020.

If neither advances, the decision is to hold SPY. Advancing grants no trading authority; it earns a fresh-date test only.
