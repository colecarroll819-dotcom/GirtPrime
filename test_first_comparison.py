import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from exchange_calendars import get_calendar
from first_comparison import CASH_SYMBOLS, main, run


class FirstComparisonTests(unittest.TestCase):
    def test_collected_batch_to_dashboard(self):
        start, end = '2016-01-01', '2021-12-31'
        dates = get_calendar('XNYS', start='2015-12-01', end='2022-02-01').sessions_in_range(start, end)

        def ingest_fixture(w, symbols, start, end, **settings):
            self.assertEqual(settings, {'feed': 'sip', 'adjustment': 'all'})
            rows = [(s, str(date.date()), 100, 101, 99, 100, 1000) for s in symbols for date in dates]
            return w.ingest('alpaca', 'bars', dict(start=start, end=end, **settings), [b'test'], rows)

        with tempfile.TemporaryDirectory() as tmp, patch('first_comparison.alpaca', ingest_fixture):
            dashboard = run(Path(tmp), start, end)
            report = json.loads((dashboard.parent / 'comparison.json').read_text())
            self.assertIn('Decision:', dashboard.read_text())
            self.assertFalse(report['holdout_evaluated'])
            self.assertEqual(len(report['folds']), 6)

    def run_fixture(self, tmp, cash_dates=None):
        start, end = '2016-01-01', '2021-12-31'
        dates = get_calendar('XNYS', start='2015-12-01', end='2022-02-01').sessions_in_range(start, end)
        requested = []

        def ingest_fixture(w, symbols, start, end, **settings):
            requested.append(tuple(symbols))
            if tuple(symbols) == CASH_SYMBOLS:
                used = dates if cash_dates is None else cash_dates(dates)
                rows = [('BIL', str(d.date()), 90 + i * .01, 90 + i * .01, 90 + i * .01, 90 + i * .01, 1000)
                        for i, d in enumerate(used)]
            else:
                rows = [(s, str(d.date()), 100, 101, 99, 100, 1000) for s in symbols for d in dates]
            return w.ingest('alpaca', 'bars', dict(start=start, end=end, symbols=sorted(symbols), **settings),
                            [repr(symbols).encode()], rows)

        with patch('first_comparison.alpaca', ingest_fixture):
            dashboard = run(Path(tmp), start, end)
        return json.loads((dashboard.parent / 'comparison.json').read_text()), requested

    def test_cash_earns_treasury_bill_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            report, requested = self.run_fixture(tmp)
        self.assertIn(CASH_SYMBOLS, requested)
        self.assertNotIn('BIL', requested[0])
        self.assertEqual(report['cash_control']['symbol'], 'BIL')
        self.assertTrue(all(row['cash']['return_pct'] > 0 for row in report['folds']))
        self.assertEqual(report['protocol'], 'rotation_v1')
        self.assertEqual(set(report['contenders']), {'rotation', 'core_satellite'})

    def test_cash_prices_must_cover_every_tested_date(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(ValueError, 'cash'):
            self.run_fixture(tmp, cash_dates=lambda dates: dates[:200].append(dates[201:]))

    def test_failure_shows_reason_without_credentials(self):
        env = {'APCA_API_KEY_ID': 'KEY123', 'APCA_API_SECRET_KEY': 'SECRET456'}

        def fail(*args):
            raise ValueError('Missing requested symbol (sent KEY123 / SECRET456)')

        with patch.dict('os.environ', env), patch('sys.argv', ['first_comparison.py']), \
             patch('first_comparison.run', fail), self.assertRaises(SystemExit) as stop, \
             patch('sys.stderr') as stderr:
            main()
        shown = ''.join(call.args[0] for call in stderr.write.call_args_list)
        self.assertEqual(stop.exception.code, 1)
        self.assertIn('Missing requested symbol', shown)
        self.assertNotIn('KEY123', shown)
        self.assertNotIn('SECRET456', shown)


class DashboardProtocolTests(unittest.TestCase):
    def test_dashboard_accepts_the_protocol_the_comparison_writes(self):
        template = (Path(__file__).parent / 'research_results.html').read_text(encoding='utf-8')
        self.assertIn("'momentum_pair_v2'", template)
