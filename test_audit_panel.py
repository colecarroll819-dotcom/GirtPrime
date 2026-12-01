import tempfile
import unittest
from pathlib import Path
import exchange_calendars as xc
import pandas as pd
from audit_panel import audit
from lab import UNIVERSE


class AuditPanelTests(unittest.TestCase):
    def test_calendar_coverage(self):
        start, end = '2019-01-01', '2021-12-31'
        calendar = xc.get_calendar('XNYS', start='2018-12-15', end='2022-01-15')
        dates = calendar.sessions_in_range(start, end).date
        frame = pd.DataFrame(
            [(d,s,100,100,100,100,1000) for d in dates for s in UNIVERSE],
            columns=['date','symbol','open','high','low','close','volume'])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'data.csv'
            frame.to_csv(path,index=False)
            self.assertTrue(audit(path,start,end)['passed'])
            frame[frame.date != dates[5]].to_csv(path,index=False)
            report = audit(path,start,end)
            self.assertFalse(report['passed'])
            self.assertEqual(report['missing_sessions'],[str(dates[5])])
            frame[frame.symbol != 'GLD'].to_csv(path,index=False)
            report = audit(path,start,end)
            self.assertFalse(report['passed'])
            self.assertEqual(report['missing_symbols'],['GLD'])
            frame.loc[0,'volume'] = 0
            frame.to_csv(path,index=False)
            self.assertFalse(audit(path,start,end)['passed'])


if __name__ == '__main__':
    unittest.main()
