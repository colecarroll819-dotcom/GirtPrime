import unittest

import numpy as np
import pandas as pd

from rotation_lab import CONTENDERS, decision, simulate, targets

SYMBOLS = ['AAA', 'BBB', 'CCC', 'DDD', 'SPY']
ROTATION, CORE = CONTENDERS


def panel(n=320, spy_trend=.001, start='2021-01-04'):
    """Closes with fixed daily growth per symbol; opens equal the prior close."""
    dates = [d.date() for d in pd.bdate_range(start, periods=n)]
    growth = {'AAA': .002, 'BBB': .0015, 'CCC': .001, 'DDD': -.001, 'SPY': spy_trend}
    close = pd.DataFrame({s: 100 * (1 + g) ** np.arange(n) for s, g in growth.items()})[SYMBOLS]
    opened = close.shift(1).fillna(close.iloc[0])
    return dates, {'open': opened, 'high': np.maximum(close, opened), 'low': np.minimum(close, opened),
                   'close': close, 'volume': close * 0 + 1e6}


class TargetTests(unittest.TestCase):
    def test_top_three_positive_momentum_equal_weight(self):
        _, p = panel()
        weights = targets(p['close'].to_numpy(), SYMBOLS, 300, ROTATION)
        self.assertEqual(set(weights), {'AAA', 'BBB', 'CCC'})
        self.assertTrue(all(abs(w - 1 / 3) < 1e-12 for w in weights.values()))

    def test_negative_momentum_is_never_held(self):
        _, p = panel()
        for s in ('AAA', 'BBB', 'CCC'):
            p['close'][s] = p['close']['DDD']
        weights = targets(p['close'].to_numpy(), SYMBOLS, 300, ROTATION)
        self.assertEqual(set(weights), {'SPY'})

    def test_trend_switch_moves_active_slice_to_cash(self):
        _, p = panel(spy_trend=-.001)
        self.assertEqual(targets(p['close'].to_numpy(), SYMBOLS, 300, ROTATION), {})
        self.assertEqual(targets(p['close'].to_numpy(), SYMBOLS, 300, CORE), {'SPY': .6})

    def test_uses_only_prior_closes(self):
        _, p = panel()
        close = p['close'].to_numpy()
        before = targets(close, SYMBOLS, 300, ROTATION)
        close[300:] *= np.linspace(.1, 5, len(SYMBOLS))
        self.assertEqual(targets(close, SYMBOLS, 300, ROTATION), before)


class SimulationTests(unittest.TestCase):
    def test_rebalances_only_at_fold_start_and_new_months(self):
        dates, p = panel()
        m, _ = simulate(dates, SYMBOLS, p, ROTATION, 210, 300, capital=1000., bps=10)
        months = 1 + sum(dates[t].month != dates[t - 1].month for t in range(211, 300))
        self.assertEqual(m['rebalances'], months)

    def test_cash_earns_treasury_bill_return(self):
        dates, p = panel(spy_trend=-.001)
        bil = 100 * 1.0002 ** np.arange(len(dates))
        m, curve = simulate(dates, SYMBOLS, p, ROTATION, 210, 300, capital=1000., bps=10, cash_close=bil)
        self.assertAlmostEqual(curve[-1], 1000 * 1.0002 ** 89, places=6)
        self.assertGreater(m['return_pct'], 0)


def fold(bps, rotation, spy, cash=1., dd=5., spy_dd=10.):
    return {'bps': bps, 'rotation': {'return_pct': rotation, 'max_dd_pct': dd},
            'core_satellite': {'return_pct': -50., 'max_dd_pct': 1.},
            'SPY': {'return_pct': spy, 'max_dd_pct': spy_dd}, 'cash': {'return_pct': cash}}


def periods(rotation_other, spy_other):
    growth = {'2020': {'growth': {'rotation': 1., 'core_satellite': 1., 'SPY': 1.}},
              'other': {'growth': {'rotation': rotation_other, 'core_satellite': .5, 'SPY': spy_other}}}
    return {'10': growth, '30': growth}


class DecisionTests(unittest.TestCase):
    rows = [fold(b, r, 5.) for b in (10, 30) for r in (8., 9., 2.)]

    def test_advances_only_contender_that_clears_every_check(self):
        result = decision(self.rows, periods(1.3, 1.2))
        self.assertEqual(result['advance'], ['rotation'])
        self.assertFalse(result['paper_promotion'])

    def test_edge_only_in_2020_fails(self):
        result = decision(self.rows, periods(1.1, 1.2))
        self.assertEqual(result['advance'], [])
        self.assertIn('rotation 10 bps: trailed SPY outside 2020', result['failed_checks'])

    def test_riskier_than_spy_fails(self):
        rows = [fold(b, r, 5., dd=20.) for b in (10, 30) for r in (8., 9., 2.)]
        result = decision(rows, periods(1.3, 1.2))
        self.assertIn('rotation 30 bps: deeper average drawdown than SPY', result['failed_checks'])
        self.assertEqual(result['hold'], 'SPY')


if __name__ == '__main__':
    unittest.main()
