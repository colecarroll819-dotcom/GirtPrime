import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from exchange_calendars import get_calendar
from first_comparison import run


class FirstComparisonTests(unittest.TestCase):
    def test_collected_batch_to_dashboard(self):
        start, end = '2019-01-01', '2021-12-31'
        dates = get_calendar('XNYS', start='2018-12-01', end='2022-02-01').sessions_in_range(start, end)

        def ingest_fixture(w, symbols, start, end, **settings):
            self.assertEqual(settings, {'feed': 'sip', 'adjustment': 'all'})
            rows = [(s, str(date.date()), 100, 101, 99, 100, 1000) for s in symbols for date in dates]
            return w.ingest('alpaca', 'bars', dict(start=start, end=end, **settings), [b'test'], rows)

        with tempfile.TemporaryDirectory() as tmp, patch('first_comparison.alpaca', ingest_fixture):
            dashboard = run(Path(tmp), start, end)
            report = json.loads((dashboard.parent / 'comparison.json').read_text())
            self.assertTrue(dashboard.is_file())
            self.assertFalse(report['holdout_evaluated'])
            self.assertEqual(len(report['folds']), 6)
