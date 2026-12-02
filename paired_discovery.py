"""Run a frozen first-generation momentum comparison on an audited market export."""
import argparse
import json
from dataclasses import asdict, replace
from pathlib import Path
from statistics import mean

from evolution_lab import Genome
from lab import benchmark, scores, simulate
from research_discovery import audited_development_panel, publish, source_hash


PARENT = Genome('momentum', 'original', 20, .02, .04, .01, False, False, 'all')
CHALLENGER = replace(PARENT, lookback=60)
COSTS = (10, 30)
CAPITAL = 1000.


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


def compare(path, out, *, fixture=False):
    dates, symbols, panel, cuts, withheld, digest, meta, _ = audited_development_panel(path)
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
            row['cash'] = {'return_pct': 0.}
            previous = dict.fromkeys(curves, CAPITAL)
            for offset, date in enumerate(dates[start:end]):
                bucket = periods[bps]['2020' if date.year == 2020 else 'other']
                bucket['sessions'] += 1
                for name, curve in curves.items():
                    bucket['growth'][name] *= curve[offset] / previous[name]
                    previous[name] = curve[offset]
            rows.append(row)
    report = {'protocol': 'momentum_pair_v1', 'market_sha256': digest,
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
    args = parser.parse_args()
    compare(args.market, args.out)
