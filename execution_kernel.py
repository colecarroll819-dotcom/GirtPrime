"""Pure daily-bar transition shared by research and persistent virtual execution.
No external I/O, orders or clock. The caller owns input validation and persistence.
"""
from dataclasses import dataclass
import math

# Account-level limits shared by research and virtual execution. Changing any of
# these changes every strategy's results; treat that as a new research protocol.
MAX_POSITIONS = 3          # funds held at once
MAX_POSITION_SHARE = .30   # largest single purchase, as a share of opening equity
MAX_GROSS_SHARE = .85      # most of the account that may be invested at once
HALT_DRAWDOWN = .10        # a fall this far below the previous high sells everything and stops trading
ENTRY_FREEZE_DROP = .02    # no new buys after equity falls this much since the prior close


@dataclass(frozen=True)
class State:
    cash: float
    equity: float
    peak: float
    halted: bool
    positions: dict


def advance(state, cfg, bars, signals, day, *, liquidate=False):
    """Use previous-close signals; stops before targets on ambiguous daily bars.

    Positions carry entry date and age. A terminal research liquidation is an
    explicit caller policy, never implicit in the continuing virtual ledger.
    """
    cash, peak, halted = state.cash, state.peak, state.halted
    pos = {s: dict(p) for s,p in state.positions.items()}
    cost=cfg['bps']/10000
    fills=[]
    if set(pos)-set(bars): raise ValueError('Missing held symbol')
    def equity(k): return cash+sum(p['qty']*bars[s][k] for s,p in pos.items())
    def sell(s,raw,reason):
        nonlocal cash
        p=pos.pop(s); price=raw*(1-cost); proceeds=p['qty']*price; cash+=proceeds
        fills.append(dict(date=day,symbol=s,side='SELL',qty=p['qty'],price=price,
                          pnl=proceeds-p['spent'],reason=reason,entry=p['entry'],entry_date=p.get('entry_date')))
    opening=equity(0)
    halted=halted or opening<=peak*(1-HALT_DRAWDOWN)
    for s in sorted(pos):
        p=pos[s]; o=bars[s][0]; p['age']+=1
        if halted: sell(s,o,'halt')
        elif o<=p['stop']: sell(s,o,'gap_stop')
        elif o>=p['target']: sell(s,o,'gap_target')
        elif p['age']>=cfg['max_age']: sell(s,o,'time_exit')
    opening=equity(0)
    if opening<=peak*(1-HALT_DRAWDOWN):
        halted=True
        for s in sorted(pos): sell(s,bars[s][0],'halt')
    if not halted and opening>state.equity*(1-ENTRY_FREEZE_DROP):
        for s,score in sorted(signals.items(),key=lambda kv:(-kv[1],kv[0])):
            if len(pos)>=MAX_POSITIONS: break
            if s in pos: continue
            fill=bars[s][0]*(1+cost); stop=fill*(1-cfg['stop'])
            gross=sum(p['qty']*bars[k][0] for k,p in pos.items())
            dollars=min(cash,opening*MAX_POSITION_SHARE,max(0,opening*MAX_GROSS_SHARE-gross),opening*cfg['risk']*fill/(fill-stop*(1-cost)))
            if dollars<1: continue
            qty=math.floor(dollars/fill*1e6)/1e6; spent=qty*fill
            if qty<=0 or spent>cash: continue
            cash-=spent
            pos[s]=dict(qty=qty,entry=fill,spent=spent,stop=stop,target=fill*(1+cfg['target']),age=0,entry_date=day)
            fills.append(dict(date=day,symbol=s,side='BUY',qty=qty,price=fill,pnl=None,reason='signal',entry=fill,entry_date=day))
    for s in sorted(pos):
        p=pos[s]; _,h,l,_=bars[s]
        if l<=p['stop']: sell(s,p['stop'],'stop')
        elif h>=p['target']: sell(s,p['target'],'target')
    if liquidate:
        for s in sorted(pos): sell(s,bars[s][3],'sample_end')
    e=equity(3); peak=max(peak,e); halted=halted or e<=peak*(1-HALT_DRAWDOWN)
    if not all(math.isfinite(v) for v in (cash,e,peak)) or cash<0 or e<0:
        raise ValueError('Accounting invariant failed')
    return State(cash,e,peak,halted,pos), fills
