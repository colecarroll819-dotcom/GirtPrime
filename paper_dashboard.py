"""Read-only static dashboard from a committed virtual-ledger snapshot."""
import argparse
import html
import json
from pathlib import Path
from paper_engine import PaperEngine


def render(snap, mode='UNVERIFIED INPUT'):
    esc=lambda v:html.escape(str(v))
    bots=sorted(snap['bots'],key=lambda b: -b['equity']/b['initial'])
    fills=snap['fills']; positions=snap['positions']; dates=[s['day'] for s in snap['sessions']]
    count=len(bots); total=sum(b['equity'] for b in bots); initial=sum(b['initial'] for b in bots)
    cards=[('Bots',count),('Virtual equity',f'${total:,.2f}'),('Halted',sum(b['halted'] for b in bots)),('Real exposure','$0.00')]
    cards_html=''.join(f'<article><small>{esc(k)}</small><strong>{esc(v)}</strong></article>' for k,v in cards)
    rows=[]
    for b in bots:
        history=[e['value'] for e in snap['equity'] if e['bot']==b['id']]; peak=b['initial']; dd=0
        for value in history: peak=max(peak,value); dd=max(dd,1-value/peak)
        ret=100*(b['equity']/b['initial']-1); cfg=json.loads(b['config']); closed=[f for f in fills if f['bot']==b['id'] and f['side']=='SELL']
        cells=[b['id'],f"${b['equity']:,.2f}",f'{ret:+.2f}%',f'{100*dd:.2f}%',len(closed),sum(p['bot']==b['id'] for p in positions),'HALTED' if b['halted'] else 'ACTIVE']
        rows.append('<tr>'+''.join(f'<td>{esc(v)}</td>' for v in cells)+'</tr>')
    trades=''.join('<tr>'+''.join(f'<td>{esc(f[k] if f[k] is not None else "—")}</td>' for k in ['day','bot','symbol','side','qty','price','pnl','reason'])+'</tr>' for f in reversed(fills[-100:]))
    posrows=''.join('<tr>'+''.join(f'<td>{esc(p[k])}</td>' for k in ['bot','symbol','qty','entry','stop','target','age'])+'</tr>' for p in positions)
    series=[]
    for b in bots[:8]:
        values=[e['value']/b['initial']*100 for e in snap['equity'] if e['bot']==b['id']]
        if values: series.append((b['id'],values))
    allvalues=[100]+[v for _,vals in series for v in vals]; lo=min(allvalues); hi=max(allvalues); span=max(hi-lo,1); colors=['#f5cb42','#69a8ff','#54d3b2','#c99bff','#fa907a','#94a3b8','#f0ad4e','#e879f9']
    lines=[]; legend=[]
    for i,(name,vals) in enumerate(series):
        coords=' '.join(f'{45+j*710/max(len(vals)-1,1):.2f},{190-(v-lo)*160/span:.2f}' for j,v in enumerate(vals))
        lines.append(f'<polyline points="{coords}" fill="none" stroke="{colors[i]}" stroke-width="2"/>'); legend.append(f'<span style="color:{colors[i]}">{esc(name)}</span>')
    grid=''.join(f'<path d="M45 {y} H755" stroke="#35404d"/><text x="40" y="{y+4}" text-anchor="end" fill="#a9b4c3" font-size="11">{lo+(190-y)*span/160:.1f}</text>' for y in [30,70,110,150,190])
    def table(headers,body): return '<div class="scroll"><table><thead><tr>'+''.join(f'<th>{esc(h)}</th>' for h in headers)+'</tr></thead><tbody>'+body+'</tbody></table></div>'
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GirtPrime | Virtual execution</title><style>
    *{{box-sizing:border-box}}body{{font:14px system-ui,sans-serif;background:#10141b;color:#e5eaf1;margin:0}}main{{max-width:1250px;margin:auto;padding:28px}}header{{display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #35404d;padding-bottom:16px}}h1{{font-size:24px;margin:0;letter-spacing:2px}}h1 span,strong{{color:#f5cb42}}.mode{{background:#352d15;color:#f5cb42;padding:8px;border-radius:5px;font-weight:700}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:20px 0}}article,section{{background:#1a222d;border:1px solid #303b49;border-radius:9px;padding:16px}}small,p{{color:#a9b4c3}}strong{{display:block;font-size:27px;margin-top:6px}}section{{margin:14px 0}}h2{{font-size:16px;margin:0 0 12px}}svg{{width:100%;max-height:270px}}.legend{{display:flex;flex-wrap:wrap;gap:14px;font-size:11px}}.scroll{{overflow:auto}}table{{border-collapse:collapse;width:100%;white-space:nowrap}}th,td{{text-align:left;padding:10px;border-bottom:1px solid #303b49;font-variant-numeric:tabular-nums}}th{{color:#a9b4c3}}td:first-child{{color:#f5cb42}}footer{{color:#a9b4c3;margin-top:20px}}
    </style><main><header><h1>GIRT<span>PRIME</span></h1><span class="mode">{esc(mode)} · VIRTUAL ONLY</span></header><p>Last committed session: {esc(dates[-1] if dates else 'none')} · {len(dates)} sessions · no broker connection</p><div class="cards">{cards_html}</div><section><h2>Normalized portfolio equity · leading 8 by return</h2><svg viewBox="0 0 780 210" role="img" aria-label="Equity as percent of initial capital">{grid}{''.join(lines)}</svg><div class="legend">{''.join(legend)}</div></section><section><h2>Bot leaderboard</h2>{table(['Bot','Equity','Return','Close DD','Closed trades','Positions','State'],''.join(rows))}</section><section><h2>Open virtual positions</h2>{table(['Bot','Symbol','Qty','Entry','Stop','Target','Age'],posrows)}</section><section><h2>Last 100 virtual fills</h2>{table(['Session','Bot','Symbol','Side','Qty','Price','P&L','Reason'],trades)}</section><footer>Static snapshot, not live market data. Drawdown is close-to-close and can understate intraday risk. No investment-performance claims.</footer></main></html>'''


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--db',required=True); p.add_argument('--out',required=True); p.add_argument('--synthetic',action='store_true'); a=p.parse_args()
    if not Path(a.db).is_file(): p.error('Database does not exist')
    Path(a.out).write_text(render(PaperEngine(a.db).snapshot(),'SYNTHETIC DEMO' if a.synthetic else 'UNVERIFIED INPUT'),encoding='utf-8')

if __name__=='__main__': main()
