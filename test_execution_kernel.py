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


if __name__ == '__main__':
    unittest.main()
