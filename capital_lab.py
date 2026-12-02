"""Offline capital-utilization discovery; no brokerage or holdout access."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import numpy as np
from audit_panel import audit
from execution_kernel import State, advance
from lab import Config, FIELDS, load, scores, benchmark, metrics
from research_stats import daily_returns, block_inference

POLICIES = (("fixed_05", .005, 0), ("fixed_10", .01, 0),
            ("fixed_15", .015, 0), ("fixed_20", .02, 0),
            ("adaptive", None, 0), ("hybrid_10", .01, .5),
            ("hybrid_20", .02, .5), ("hybrid_adaptive", None, .5))
COSTS = (10, 30)
CAPITAL = 1000.


def risk_at(close, ma, ret, t, fixed):
    if fixed is not None:
        return fixed
    i = t - 1
    return .005 if close[i] <= ma[i] else (.02 if ret[i] > 0 else .01)


def simulate(dates, symbols, panel, score, start, end, policy, bps):
    name, fixed, core = policy
    active = CAPITAL * (1-core)
    state = State(active, active, active, False, {})
    spy = panel['close'].SPY
    close, ma, ret = spy.to_numpy(), spy.rolling(100).mean().to_numpy(), spy.pct_change(20).to_numpy()
    arrays = [panel[f].to_numpy() for f in FIELDS[:4]]
    core_curve = benchmark(panel, start, end, CAPITAL*core, bps)[1] if core else np.zeros(end-start)
    curve, trades, exposure, concentration = [CAPITAL], [], [], []
    for t in range(start, end):
        settings = dict(stop=.04, target=.08, risk=risk_at(close, ma, ret, t, fixed), bps=bps, max_age=20)
        bars = {s: [float(a[t,j]) for a in arrays] for j,s in enumerate(symbols)}
        sig = {s: float(score[t-1,j]) for j,s in enumerate(symbols) if np.isfinite(score[t-1,j])}
        state, fills = advance(state, settings, bars, sig, str(dates[t]), liquidate=t==end-1)
        trades.extend(f for f in fills if f['side']=='SELL')
        core_mark = float(core_curve[t-start]); total = state.equity+core_mark
        curve.append(total)
        positions = {s: p['qty']*bars[s][3] for s,p in state.positions.items()}
        if t != end-1:
            positions['SPY'] = positions.get('SPY',0.)+core_mark
            exposure.append(sum(positions.values())/total)
            concentration.append(max(positions.values(),default=0.)/total)
    m = metrics(curve,trades)
    m.update(active_halted=state.halted, mean_invested_pct=100*float(np.mean(exposure)),
             max_symbol_pct=100*max(concentration), core_fraction=core)
    return m, daily_returns(curve)


def run(market, out):
    market, out = Path(market), Path(out)
    raw = market.read_bytes(); h = hashlib.sha256(raw).hexdigest()
    meta = json.loads(Path(str(market)+'.metadata.json').read_bytes())
    src = meta['source_meta']
    if (meta['sha256']!=h or meta['source']!='alpaca' or not meta['audit']['passed']
            or src['feed']!='sip' or src['adjustment']!='all'):
        raise ValueError('Require audited Alpaca SIP adjusted export')
    with tempfile.TemporaryDirectory() as tmp:
        frozen = Path(tmp)/'panel.csv'; frozen.write_bytes(raw)
        if not audit(frozen,src['start'],src['end'])['passed']: raise ValueError('Audit failed')
        dates,symbols,p = load(frozen)
    n=len(dates); cuts=[int(n*x) for x in (.35,.50,.65,.80)]; stop=cuts[-1]
    dates=dates[:stop]; p={k:v.iloc[:stop].copy() for k,v in p.items()}
    folds=list(zip(cuts[:-1],cuts[1:]))
    if min(b-a for a,b in folds)<60: raise ValueError('Insufficient discovery history')
    score=scores(p,Config('breakout',20,.04,.08,.005,False))
    rows=[]; controls=[]; excess=[]
    for i,(a,b) in enumerate(folds,1):
        columns=[]
        for cost in COSTS:
            bm,bc=benchmark(p,a,b,CAPITAL,cost); br=daily_returns(np.r_[CAPITAL,bc])
            controls.append(dict(fold=i,bps=cost,**bm))
            for policy in POLICIES:
                m,r=simulate(dates,symbols,p,score,a,b,policy,cost)
                rows.append(dict(id=policy[0],fold=i,bps=cost,excess_return_pct=m['return_pct']-bm['return_pct'],**m))
                columns.append(np.log1p(r)-np.log1p(br))
        excess.append(np.column_stack(columns))
    inference=[]
    for block in (5,10,20):
        s=block_inference(excess,block=block,draws=19999,seed=941+block)
        for j,(cost,policy) in enumerate((c,q) for c in COSTS for q in POLICIES):
            inference.append(dict(id=policy[0],bps=cost,block=block,mean_daily_log_excess_bps=float(s['mean'][j]*10000),
                p_holm=float(s['holm'][j]),p_raw=float(s['p'][j]),degenerate=bool(s['degenerate'][j])))
    report=dict(schema=1,mode='CAPITAL_DISCOVERY_ONLY',holdout_evaluated=False,live_eligible=False,
        market_sha256=h,market_batch=meta['batch'],holdout_sessions=n-stop,
        folds=[[str(dates[a]),str(dates[b-1])] for a,b in folds],
        policies=[dict(id=x,risk=r,core_fraction=c) for x,r,c in POLICIES],
        capital=CAPITAL,fold_metrics=rows,spy_controls=controls,inference=inference,
        source_hashes={name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in ('capital_lab.py','lab.py','execution_kernel.py','research_stats.py','audit_panel.py')},
        limitations=['Same discovery history as baseline; inference does not correct for prior searches.',
        'Three positions and 85% active-sleeve entry cap unchanged; higher risk is experimental.',
        'Hybrid is a fixed initial SPY/active split, not an idle-cash sweep. No combined drawdown halt; active halt only.',
        'No interest on cash, adjusted daily-bar proxy, no broker execution. Exposure measured at nonterminal closes.'])
    out.mkdir(parents=True,exist_ok=False)
    (out/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    return report


def publish(report):
    from research_handoff import git, REMOTE, BRANCH
    if (git('rev-parse','--show-prefix',capture=True).strip() or git('branch','--show-current',capture=True).strip()!=BRANCH
        or git('remote','get-url','origin',capture=True).strip()!=REMOTE or git('remote','get-url','--push','origin',capture=True).strip()!=REMOTE
        or git('status','--porcelain',capture=True).strip()):
        raise ValueError('Publish requires clean canonical repository root')
    target=Path('research_reports/capital_v1.json'); target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    git('add','--',str(target))
    if git('diff','--cached','--name-only',capture=True).strip():
        git('commit','-m','Publish aggregate capital discovery','--',str(target))
    git('push','origin',BRANCH)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--market',default='warehouse/market_data.csv'); parser.add_argument('--out',default='results_capital_v1')
    parser.add_argument('--publish',action='store_true'); args=parser.parse_args()
    report=run(args.market,args.out)
    if args.publish: publish(report)
    print(json.dumps(dict(status='discovery_complete',policies=len(POLICIES),holdout_evaluated=False,live_eligible=False,published=args.publish)))
