"""Run a frozen first-generation momentum comparison on an audited market export."""
import argparse
import json
from dataclasses import asdict, replace
from pathlib import Path
from statistics import mean

import pandas as pd

from evolution_lab import Genome
from lab import benchmark, buy_and_hold, scores, simulate
from research_discovery import audited_development_panel, publish, sha, source_hash


PARENT = Genome('momentum', 'original', 20, .02, .04, .01, False, False, 'all')
CHALLENGER = replace(PARENT, lookback=60)
COSTS = (10, 30)
CAPITAL = 1000.
CASH_SYMBOL = 'BIL'  # fund of 1-3 month US Treasury bills; models cash that earns interest


def cash_prices(path, dates):
    """Load a hashed Alpaca SIP all-adjusted T-bill fund export covering every tested date."""
    path = Path(path); payload = path.read_bytes()
    meta = json.loads(Path(str(path) + '.metadata.json').read_text(encoding='utf-8'))
    source = meta.get('source_meta', {})
    if (meta.get('sha256') != sha(payload) or meta.get('source') != 'alpaca'
            or source.get('feed') != 'sip' or source.get('adjustment') != 'all'):
        raise ValueError('Expected hashed Alpaca SIP all-adjusted cash export')
    frame = pd.read_csv(path)
    if set(frame.symbol) != {CASH_SYMBOL} or frame.date.duplicated().any():
        raise ValueError(f'Cash export must contain one {CASH_SYMBOL} row per date')
    frame = frame.set_index(pd.to_datetime(frame.date).dt.date)
    missing = [d for d in dates if d not in frame.index]
    if missing:
        raise ValueError(f'{CASH_SYMBOL} cash prices missing {len(missing)} tested dates, first {missing[0]}')
    frame = frame.loc[list(dates)]
    if not ((frame.open > 0) & (frame.close > 0)).all():
        raise ValueError('Invalid cash prices')
    control = dict(kind='treasury_bill_fund', symbol=CASH_SYMBOL, sha256=meta['sha256'], batch=meta.get('batch'))
    return frame.open.to_numpy(), frame.close.to_numpy(), control


def decision(rows):
    failures = []
    for cost in COSTS:
        folds = [row for row in rows if row['bps'] == cost]
        challenger = [row['challenger'] for row in folds]
        if any(m['halted'] or m['max_dd_pct'] >= 10 for m in challenger):
            failures.append(f'{cost} bps: drawdown limit or halt')
        if sum(m['trades'] for m in challenger) < 20:
            failures.append(f'{cost} bps: fewer than 20 closed trades')
        for control in ('parent', 'SPY', 'cash'):
            gaps = [row['challenger']['return_pct'] - row[control]['return_pct'] for row in folds]
            if sum(gap > 0 for gap in gaps) < 2 or mean(gaps) <= 0:
                failures.append(f'{cost} bps: failed return comparison with {control}')
    return {'next_research_parent': PARENT.id if failures else CHALLENGER.id,
            'failed_checks': failures, 'paper_promotion': False}


def compare(path, out, *, fixture=False, cash=None):
    dates, symbols, panel, cuts, withheld, digest, meta, _ = audited_development_panel(path)
    if cash is None:
        cash_open = cash_close = None
        cash_control = dict(kind='zero_interest', note='Practice runs only; historical runs supply a T-bill fund')
    else:
        cash_open, cash_close, cash_control = cash_prices(cash, dates)
    strategies = {'parent': PARENT, 'challenger': CHALLENGER}
    signals = {name: scores(panel, genome.config()) for name, genome in strategies.items()}
    rows = []
    periods = {cost: {key: {'sessions': 0, 'growth': dict.fromkeys(('parent', 'challenger', 'SPY'), 1.)}
                      for key in ('2020', 'other')} for cost in COSTS}
    for start, end in zip(cuts, cuts[1:]):
        for bps in COSTS:
            row = {'start': str(dates[start]), 'end': str(dates[end-1]), 'bps': bps}
            curves = {}
            for name, genome in strategies.items():
                row[name], curve, _ = simulate(dates, symbols, panel, genome.config(), signals[name],
                                           start, end, capital=CAPITAL, bps=bps, keep=True)
                curves[name] = [value for _, value in curve]
            row['SPY'], curves['SPY'] = benchmark(panel, start, end, CAPITAL, bps)
            if cash_open is None:
                row['cash'] = {'return_pct': 0.}
            else:
                row['cash'], _ = buy_and_hold(cash_open, cash_close, start, end, CAPITAL, bps)
            previous = dict.fromkeys(curves, CAPITAL)
            for offset, date in enumerate(dates[start:end]):
                bucket = periods[bps]['2020' if date.year == 2020 else 'other']
                bucket['sessions'] += 1
                for name, curve in curves.items():
                    bucket['growth'][name] *= curve[offset] / previous[name]
                    previous[name] = curve[offset]
            rows.append(row)
    report = {'protocol': 'momentum_pair_v2', 'cash_control': cash_control, 'market_sha256': digest,
              'data_kind': 'synthetic' if fixture or meta.get('batch') == 'fixture' else 'historical_export',
              'period_diagnostics': {str(cost): buckets for cost, buckets in periods.items()}, 'batch': meta.get('batch'),
              'source_files': source_hash(), 'capital_per_fold': CAPITAL, 'holdout_sessions': withheld,
              'holdout_evaluated': False, 'strategies': {k: dict(id=v.id, **asdict(v)) for k,v in strategies.items()},
              'challenger_parent_id': PARENT.id, 'folds': rows, 'decision': decision(rows)}
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    publish(out/'comparison.json', report)
    template = Path(__file__).with_name('research_results.html').read_text(encoding='utf-8')
    payload = json.dumps(report, allow_nan=False).replace('<', r'\u003c')
    dashboard = template.replace('application/json">null</script>', f'application/json">{payload}</script>', 1)
    (out/'research_results.html').write_text(dashboard, encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--market', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--cash', help='Audited BIL export used as the interest-earning cash control')
    args = parser.parse_args()
    compare(args.market, args.out, cash=args.cash)
