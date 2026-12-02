"""Run the frozen monthly rotation comparison (rotation_v1) on Alpaca market data."""
import argparse
from getpass import getpass
import os
from pathlib import Path
import sys
from tempfile import mkdtemp

from lab import UNIVERSE
from rotation_lab import compare
from warehouse import Warehouse
from warehouse_ingest import alpaca

CASH_SYMBOLS = ('BIL',)  # downloaded separately so strategies can never buy it
CREDENTIALS = {'APCA_API_KEY_ID': 'Alpaca paper key ID',
               'APCA_API_SECRET_KEY': 'Alpaca paper secret'}


def run(root, start, end):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    warehouse = Warehouse(root / 'market.sqlite')
    print(f'Downloading daily prices for {len(UNIVERSE)} funds, {start} through {end}.', flush=True)
    batch = alpaca(warehouse, UNIVERSE, start, end, adjustment='all', feed='sip')
    folder = Path(mkdtemp(prefix='rotation_', dir=root))
    market = folder / 'market_data.csv'
    print('Checking trading dates, prices and data coverage.', flush=True)
    warehouse.bars_csv(batch, market, require_full=True)
    print('Downloading Treasury-bill fund prices for the cash comparison.', flush=True)
    cash_batch = alpaca(warehouse, CASH_SYMBOLS, start, end, adjustment='all', feed='sip')
    cash = folder / 'cash_data.csv'
    warehouse.bars_csv(cash_batch, cash)
    print('Comparing the rotation contenders with SPY and cash on the development dates.', flush=True)
    compare(market, folder / 'results', cash=cash)
    return folder / 'results' / 'summary.txt'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start', default='2016-01-01')
    parser.add_argument('--end', default='2026-11-30')
    args = parser.parse_args()
    for name, label in CREDENTIALS.items():
        if not os.environ.get(name):
            if not sys.stdin.isatty():
                parser.exit(1, f'Set {name} locally or run from an interactive terminal.\n')
            value = getpass(f'{label} (hidden): ')
            if not value:
                parser.exit(1, 'Both credentials are required.\n')
            os.environ[name] = value
    try:
        result = run('warehouse', args.start, args.end)
    except (RuntimeError, ValueError, OSError) as exc:
        reason = str(exc) or type(exc).__name__
        for name in CREDENTIALS:
            if os.environ.get(name):
                reason = reason.replace(os.environ[name], '[hidden]')
        parser.exit(1, f'Comparison stopped during the last step shown: {reason}\n')
    print('\n' + result.read_text(encoding='utf-8'))
    print(f'Full results saved in {result.parent.resolve()}')


if __name__ == '__main__':
    main()
