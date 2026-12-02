"""Monthly ETF momentum rotation, protocol rotation_v1 (see docs/rotation-protocol.md)."""
import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
from statistics import mean

from execution_kernel import rebalance
from lab import benchmark, metrics
from paired_discovery import cash_prices
from research_discovery import audited_development_panel, publish, source_hash

PROTOCOL = 'rotation_v1'
LOOKBACK = 126   # sessions of total return used to rank funds (about 6 months)
TREND = 200      # SPY simple-average window for the trend switch
TOP = 3          # funds held in the active slice
COSTS = (10, 30)
CAPITAL = 1000.


@dataclass(frozen=True)
class Contender:
    name: str
    core: float  # share of the account kept in SPY at all times

    @property
    def id(self):
        rules = dict(asdict(self), lookback=LOOKBACK, trend=TREND, top=TOP, protocol=PROTOCOL)
        return hashlib.sha256(json.dumps(rules, sort_keys=True).encode()).hexdigest()[:16]


CONTENDERS = (Contender('rotation', 0.), Contender('core_satellite', .6))


def targets(close, symbols, t, contender):
    """Target weights for session t's open, from closes before t only."""
    if t - TREND < 0 or t - 1 - LOOKBACK < 0:
        raise ValueError('Not enough history before this session')
    spy = symbols.index('SPY')
    prev = close[t - 1]
    weights = {'SPY': contender.core} if contender.core else {}
    if prev[spy] > close[t - TREND:t, spy].mean():
        score = prev / close[t - 1 - LOOKBACK] - 1
        ranked = sorted((-score[j], s) for j, s in enumerate(symbols) if score[j] > 0)
        for _, s in ranked[:TOP]:
            weights[s] = weights.get(s, 0.) + (1 - contender.core) / TOP
    return weights


def simulate(dates, symbols, panel, contender, start, end, *, capital, bps, cash_close=None):
    """Monthly rebalance at the open; idle cash earns the cash asset's return."""
    opens, close = panel['open'].to_numpy(), panel['close'].to_numpy()
    cash, held, curve, rebalances, trades = capital, {}, [], 0, 0
    for t in range(start, end):
        if t > start and cash_close is not None:
            cash *= cash_close[t] / cash_close[t - 1]
        if t == start or dates[t].month != dates[t - 1].month:
            prices = {s: float(opens[t, j]) for j, s in enumerate(symbols)}
            cash, held, fills = rebalance(cash, held, targets(close, symbols, t, contender), prices, bps)
            rebalances += 1
            trades += len(fills)
        marks = {s: float(close[t, j]) for j, s in enumerate(symbols)}
        if t == end - 1:
            cash += sum(q * marks[s] * (1 - bps / 10000) for s, q in held.items())
            trades += len(held)
            held = {}
        curve.append(cash + sum(q * marks[s] for s, q in held.items()))
    m = metrics([capital, *curve], [])
    m.update(rebalances=rebalances, trades=trades)
    return m, curve


def decision(rows, periods):
    failures, advance = [], []
    for c in CONTENDERS:
        passed = True
        for cost in COSTS:
            folds = [r for r in rows if r['bps'] == cost]
            label = f'{c.name} {cost} bps'
            for control in ('SPY', 'cash'):
                gaps = [r[c.name]['return_pct'] - r[control]['return_pct'] for r in folds]
                if sum(g > 0 for g in gaps) < 2 or mean(gaps) <= 0:
                    failures.append(f'{label}: trailed {control} across windows'); passed = False
            if mean(r[c.name]['max_dd_pct'] for r in folds) > mean(r['SPY']['max_dd_pct'] for r in folds):
                failures.append(f'{label}: deeper average drawdown than SPY'); passed = False
            other = periods[str(cost)]['other']['growth']
            if other[c.name] <= other['SPY']:
                failures.append(f'{label}: trailed SPY outside 2020'); passed = False
        if passed:
            advance.append(c.name)
    return {'advance': advance, 'hold': None if advance else 'SPY', 'failed_checks': failures,
            'paper_promotion': False}


def compare(path, out, *, cash=None, fixture=False):
    dates, symbols, panel, cuts, withheld, digest, meta, _ = audited_development_panel(path)
    if cuts[0] <= TREND + LOOKBACK:
        raise ValueError('Not enough history before the first development window')
    if cash is None:
        cash_close, cash_control = None, dict(kind='zero_interest', note='Practice runs only')
    else:
        _, cash_close, cash_control = cash_prices(cash, dates)
    names = [c.name for c in CONTENDERS] + ['SPY']
    periods = {str(cost): {k: {'sessions': 0, 'growth': dict.fromkeys(names, 1.)} for k in ('2020', 'other')}
               for cost in COSTS}
    rows = []
    for start, end in zip(cuts, cuts[1:]):
        for bps in COSTS:
            row, curves = {'start': str(dates[start]), 'end': str(dates[end - 1]), 'bps': bps}, {}
            for c in CONTENDERS:
                row[c.name], curves[c.name] = simulate(dates, symbols, panel, c, start, end,
                                                       capital=CAPITAL, bps=bps, cash_close=cash_close)
            row['SPY'], curves['SPY'] = benchmark(panel, start, end, CAPITAL, bps)
            if cash_close is None:
                row['cash'] = {'return_pct': 0., 'max_dd_pct': 0.}
            else:
                row['cash'] = metrics([CAPITAL, *(CAPITAL * cash_close[start:end] / cash_close[start])], [])
            previous = dict.fromkeys(curves, CAPITAL)
            for offset, date in enumerate(dates[start:end]):
                bucket = periods[str(bps)]['2020' if date.year == 2020 else 'other']
                bucket['sessions'] += 1
                for name, curve in curves.items():
                    bucket['growth'][name] *= curve[offset] / previous[name]
                    previous[name] = curve[offset]
            rows.append(row)
    report = {'protocol': PROTOCOL, 'market_sha256': digest, 'batch': meta.get('batch'),
              'data_kind': 'synthetic' if fixture or meta.get('batch') == 'fixture' else 'historical_export',
              'cash_control': cash_control, 'capital_per_fold': CAPITAL, 'holdout_sessions': withheld,
              'holdout_evaluated': False, 'source_files': source_hash(),
              'contenders': {c.name: dict(id=c.id, core=c.core, lookback=LOOKBACK, trend=TREND, top=TOP)
                             for c in CONTENDERS},
              'folds': rows, 'period_diagnostics': periods, 'decision': decision(rows, periods)}
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    publish(out / 'comparison.json', report)
    (out / 'summary.txt').write_text(summary(report), encoding='utf-8')
    return report


def summary(report):
    pct = lambda v: f'{v:+.1f}%'
    names = [c.name for c in CONTENDERS] + ['SPY', 'cash']
    labels = {'rotation': 'Rotation (100% active)', 'core_satellite': 'Core-satellite (60% SPY)',
              'SPY': 'SPY buy-and-hold', 'cash': 'Cash (T-bills)' if report['cash_control']['kind'] != 'zero_interest' else 'Cash (0%)'}
    kind = {'synthetic': 'PRACTICE DATA - says nothing about profit',
            'historical_export': 'historical prices, development dates only'}[report['data_kind']]
    lines = [f"GirtPrime monthly rotation ({report['protocol']}) - {kind}",
             f"Windows: {', '.join(r['start'] + ' to ' + r['end'] for r in report['folds'] if r['bps'] == COSTS[0])}",
             '', f"{'Average return per window':28}{'0.10% costs':>14}{'0.30% costs':>14}{'avg drawdown':>14}"]
    for n in names:
        avg = [mean(r[n]['return_pct'] for r in report['folds'] if r['bps'] == b) for b in COSTS]
        dd = mean(r[n]['max_dd_pct'] for r in report['folds'] if r['bps'] == COSTS[-1])
        lines.append(f'{labels[n]:28}{pct(avg[0]):>14}{pct(avg[1]):>14}{dd:>13.1f}%')
    lines += ['', 'Compounded growth outside 2020 (0.30% costs):']
    other = report['period_diagnostics'][str(COSTS[-1])]['other']['growth']
    lines += [f'  {labels[n]:26}{pct((other[n] - 1) * 100):>10}' for n in names if n in other]
    d = report['decision']
    lines += ['', 'Decision: ' + (f"advance {', '.join(d['advance'])} to a fresh-date test" if d['advance']
                                  else 'neither contender beat SPY on every check; holding SPY stays the choice')]
    lines += ['Failed checks:'] + [f'  - {f}' for f in d['failed_checks']] if d['failed_checks'] else []
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--market', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--cash', help='Audited BIL export used as cash')
    args = parser.parse_args()
    print(summary(compare(args.market, args.out, cash=args.cash)))
