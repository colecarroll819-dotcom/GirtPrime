"""Preflight daily ETF panel; no brokerage or order access."""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import exchange_calendars as xc
from lab import UNIVERSE, load


def audit(path, start, end):
    start, end = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    if start > end:
        raise ValueError('Start must not follow end')
    calendar = xc.get_calendar('XNYS', start=str(start-dt.timedelta(days=14)),
                               end=str(end+dt.timedelta(days=14)))
    expected = set(calendar.sessions_in_range(str(start), str(end)).date)
    dates, symbols, panel = load(path)
    missing, extra = expected-set(dates), set(dates)-expected
    missing_symbols, extra_symbols = set(UNIVERSE)-set(symbols), set(symbols)-set(UNIVERSE)
    zero_volume = int((panel['volume'] == 0).sum().sum())
    report = dict(input_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                  calendar='XNYS', calendar_version=xc.__version__,
                  requested_start=str(start), requested_end=str(end),
                  expected_sessions=len(expected), actual_sessions=len(dates),
                  missing_sessions=sorted(map(str,missing)), extra_sessions=sorted(map(str,extra)),
                  missing_symbols=sorted(missing_symbols), extra_symbols=sorted(extra_symbols),
                  zero_volume_bars=zero_volume)
    report['passed'] = not any((missing, extra, missing_symbols, extra_symbols, zero_volume))
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data', required=True)
    p.add_argument('--start', required=True)
    p.add_argument('--end', required=True)
    args = p.parse_args()
    try:
        report = audit(args.data, args.start, args.end)
    except (ValueError, OSError) as exc:
        p.exit(1, f'Panel rejected: {exc}\n')
    print(json.dumps(report, indent=2))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
