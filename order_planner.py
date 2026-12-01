"""Offline long-only target reconciliation. Produces intents, never submits orders."""
from decimal import Decimal, ROUND_DOWN
from hashlib import sha256
import json

D = Decimal
ZERO = D('0')
LOT = D('.000001')


def number(value):
    x = D(str(value))
    if not x.is_finite() or x < 0:
        raise ValueError('Invalid nonnegative number')
    return x


def floor_qty(value):
    return value.quantize(LOT, rounding=ROUND_DOWN)


def plan(snapshot_id, cash, settled_cash, holdings, prices, sleeves, *,
         halted=False, pending=False, cost_bps=30):
    """sleeves: {bot: {symbol: weight of TOTAL account equity}}.
    Caller must supply a fresh reconciled snapshot and validated quotes.
    Cash includes unsettled proceeds; settled_cash is conservatively spendable.
    If sales are needed, return ONLY sells; replan from confirmed fills later.
    """
    if not isinstance(snapshot_id, str) or not snapshot_id.strip() or pending:
        raise ValueError('Fresh snapshot with no outstanding orders required')
    cash, settled = number(cash), number(settled_cash)
    fee = number(cost_bps)/10000
    if settled > cash or fee >= D('.10'):
        raise ValueError('Invalid cash or cost assumption')
    px = {s:number(v) for s,v in prices.items()}
    qty = {s:number(v) for s,v in holdings.items()}
    if any(q != floor_qty(q) for q in qty.values()):
        raise ValueError('Unsupported holding precision')
    targets = {}
    for weights in (() if halted else sleeves.values()):
        w = {s:number(v) for s,v in weights.items()}
        if sum(w.values(), ZERO) > D('.25'):
            raise ValueError('Sleeve allocation exceeds 25%')
        for s,v in w.items(): targets[s] = targets.get(s,ZERO)+v
    if any(not isinstance(s,str) or not s.strip() or px.get(s,ZERO)<=0 for s in set(qty)|set(targets)):
        raise ValueError('Missing or invalid symbol price')
    if sum(targets.values(),ZERO)>D('.80') or any(w>D('.30') for w in targets.values()):
        raise ValueError('Combined exposure exceeds 80% total or 30% per symbol')
    equity = cash+sum((q*px[s] for s,q in qty.items()),ZERO)
    if equity<=0: raise ValueError('Empty account')
    if halted: targets={}
    wanted={s:floor_qty(equity*targets.get(s,ZERO)/px[s]) for s in sorted(set(qty)|set(targets))}
    sells=[(s,qty.get(s,ZERO)-q) for s,q in wanted.items() if qty.get(s,ZERO)>q]
    phase='SELL' if sells else 'BUY'
    orders=[]
    budget=max(ZERO,min(settled,cash-equity*D('.20')))
    if sells:
        proposed=sells
    else:
        buys=[(s,q-qty.get(s,ZERO)) for s,q in wanted.items() if q>qty.get(s,ZERO)]
        required=sum((q*px[s]*(1+fee) for s,q in buys),ZERO)
        scale=min(D(1),budget/required) if required else ZERO
        proposed=[(s,floor_qty(q*scale)) for s,q in buys]
    # Include the entire snapshot, targets and settings in deterministic plan identity.
    fingerprint=json.dumps([snapshot_id,str(cash),str(settled),sorted((s,str(q)) for s,q in qty.items()),
                            sorted((s,str(v)) for s,v in px.items()),sorted((s,str(v)) for s,v in targets.items()),
                            halted,str(fee)],separators=(',',':'))
    plan_id=sha256(fingerprint.encode()).hexdigest()
    for s,q in proposed:
        if q<=0 or (phase=='BUY' and q*px[s]<1): continue
        orders.append(dict(intent_id=sha256(f'{plan_id}:{phase}:{s}'.encode()).hexdigest(),
                           symbol=s,side=phase,qty=str(q),reference_price=str(px[s]),
                           estimated_notional=str(q*px[s])))
    return dict(mode='OFFLINE_ONLY',plan_id=plan_id,snapshot_id=snapshot_id,
                phase=phase if orders else 'NONE',equity=str(equity),
                spendable_budget=str(budget),orders=orders,
                requires_reconciliation=bool(orders))
