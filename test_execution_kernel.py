import unittest

import execution_kernel as k
from execution_kernel import State, advance

CFG = dict(stop=.02, target=.04, risk=.01, bps=0, max_age=20)


def flat(price=100.):
    return [price, price, price, price]


class KernelLimitTests(unittest.TestCase):
    def test_limits_are_named(self):
        self.assertEqual((k.MAX_POSITIONS, k.MAX_POSITION_SHARE, k.MAX_GROSS_SHARE,
                          k.HALT_DRAWDOWN, k.ENTRY_FREEZE_DROP), (3, .30, .85, .10, .02))

    def test_buys_at_most_max_positions(self):
        bars = {s: flat() for s in 'ABCDE'}
        signals = {s: 1. for s in bars}
        state, fills = advance(State(1000., 1000., 1000., False, {}), CFG, bars, signals, 'd')
        self.assertEqual(len(state.positions), k.MAX_POSITIONS)
        self.assertTrue(all(f['side'] == 'BUY' for f in fills))

    def test_drawdown_beyond_limit_halts_and_sells(self):
        held = {'A': dict(qty=10., entry=100., spent=1000., stop=50., target=200., age=0, entry_date='d0')}
        start = State(0., 1000., 1000., False, held)
        state, fills = advance(start, CFG, {'A': flat(89.)}, {}, 'd1')
        self.assertTrue(state.halted)
        self.assertEqual([f['reason'] for f in fills], ['halt'])


class RebalanceTests(unittest.TestCase):
    def test_cash_to_equal_weights_without_costs(self):
        cash, held, fills = k.rebalance(1000., {}, {'A': .5, 'B': .5}, {'A': 10., 'B': 20.}, 0)
        self.assertAlmostEqual(held['A'] * 10., 500., places=3)
        self.assertAlmostEqual(held['B'] * 20., 500., places=3)
        self.assertAlmostEqual(cash, 0., places=3)
        self.assertEqual({f['side'] for f in fills}, {'BUY'})

    def test_costs_charged_on_each_side(self):
        cash, held, _ = k.rebalance(1000., {}, {'A': 1.}, {'A': 10.}, 10)
        self.assertAlmostEqual(held['A'] * 10. * 1.001, 1000., places=2)
        cash, held, _ = k.rebalance(cash, held, {}, {'A': 10.}, 10)
        self.assertEqual(held, {})
        self.assertAlmostEqual(cash, 1000. / 1.001 * .999, places=2)

    def test_sells_fund_the_switch(self):
        cash, held, fills = k.rebalance(0., {'A': 100.}, {'B': 1.}, {'A': 10., 'B': 5.}, 0)
        self.assertEqual([f['side'] for f in fills], ['SELL', 'BUY'])
        self.assertAlmostEqual(held['B'], 200., places=4)
        self.assertNotIn('A', held)

    def test_rejects_more_than_fully_invested(self):
        with self.assertRaises(ValueError):
            k.rebalance(1000., {}, {'A': .7, 'B': .4}, {'A': 1., 'B': 1.}, 0)


if __name__ == '__main__':
    unittest.main()
