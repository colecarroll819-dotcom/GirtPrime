"""Download completed daily Alpaca SIP bars using data credentials only."""
import argparse, csv, datetime as dt, json, os, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo
from lab import UNIVERSE

def main():
    p=argparse.ArgumentParser(); p.add_argument('--start',default='2016-01-01'); p.add_argument('--end',required=True,help='Inclusive YYYY-MM-DD, before today in New York'); p.add_argument('--out',default='market_data.csv'); p.add_argument('--feed',choices=['sip','iex'],default='sip'); a=p.parse_args()
    start=dt.date.fromisoformat(a.start); end=dt.date.fromisoformat(a.end); ny=ZoneInfo('America/New_York')
    if start>end or end>=dt.datetime.now(ny).date(): p.error('Use completed days only; start must precede end')
    key=os.environ.get('APCA_API_KEY_ID'); secret=os.environ.get('APCA_API_SECRET_KEY')
    if not key or not secret: p.error('Set APCA_API_KEY_ID and APCA_API_SECRET_KEY locally; never put keys in source or chat')
    args={'symbols':','.join(UNIVERSE),'timeframe':'1Day','start':dt.datetime.combine(start,dt.time.min,ny).isoformat(),'end':dt.datetime.combine(end,dt.time(23,59,59),ny).isoformat(),'adjustment':'all','feed':a.feed,'limit':10000,'sort':'asc'}
    out=Path(a.out); out.parent.mkdir(parents=True,exist_ok=True); tmp=out.with_suffix(out.suffix+'.tmp'); count=0; tokens=set()
    try:
        with tmp.open('w',newline='') as fh:
            w=csv.writer(fh); w.writerow(['date','symbol','open','high','low','close','volume'])
            while True:
                req=urllib.request.Request('https://data.alpaca.markets/v2/stocks/bars?'+urllib.parse.urlencode(args),headers={'APCA-API-KEY-ID':key,'APCA-API-SECRET-KEY':secret,'Accept':'application/json'})
                for attempt in range(4):
                    try:
                        with urllib.request.urlopen(req,timeout=45) as resp: result=json.load(resp)
                        break
                    except urllib.error.HTTPError as exc:
                        if exc.code not in (429,500,502,503,504) or attempt==3: raise RuntimeError(f'Alpaca data HTTP {exc.code}; check credentials, plan and feed access') from None
                        time.sleep(2**attempt)
                for s,bars in (result.get('bars') or {}).items():
                    for b in bars:
                        d=dt.datetime.fromisoformat(b['t'].replace('Z','+00:00')).astimezone(ny).date()
                        if start<=d<=end: w.writerow([d,s,b['o'],b['h'],b['l'],b['c'],b['v']]); count+=1
                token=result.get('next_page_token')
                if not token: break
                if token in tokens: raise RuntimeError('Repeated pagination token')
                tokens.add(token); args['page_token']=token
        if not count: raise RuntimeError('No data returned')
        # Verify panel before publishing; never silently forward fill missing symbols.
        from lab import load
        dates,symbols,_=load(tmp)
        if set(symbols)!=set(UNIVERSE): raise ValueError('Missing requested symbols')
        tmp.replace(out)
        meta={'provider':'Alpaca','feed':a.feed,'adjustment':'all','requested_start':a.start,'requested_end':a.end,'actual_start':str(dates[0]),'actual_end':str(dates[-1]),'rows':count,'downloaded_utc':dt.datetime.now(dt.timezone.utc).isoformat()}
        out.with_suffix(out.suffix+'.metadata.json').write_text(json.dumps(meta,indent=2)); print(f'Wrote {count} bars to {out}')
    finally:
        if tmp.exists(): tmp.unlink()
if __name__=='__main__': main()
