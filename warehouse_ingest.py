"""Download read-only provider data into frozen warehouse batches."""
import argparse,csv,datetime as dt,io,json,os,time,urllib.request,urllib.parse,urllib.error
from zoneinfo import ZoneInfo
from warehouse import Warehouse,day

NY=ZoneInfo('America/New_York')
SERIES=('DFF','DGS10','DGS2','T10Y2Y','UNRATE','CPIAUCSL','VIXCLS')
HOSTS={'data.alpaca.markets','api.stlouisfed.org','api.massive.com','cdn.cboe.com'}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def credential(name):
    value=os.environ.get(name)
    if not value: raise ValueError(f'Set {name} locally')
    return value

def get(url,params=None,headers=None,secrets=()):
    u=urllib.parse.urlsplit(url)
    if u.scheme!='https' or u.netloc not in HOSTS: raise ValueError('Untrusted provider URL')
    if params: url+='?'+urllib.parse.urlencode(params)
    req=urllib.request.Request(url,headers=headers or {})
    for attempt in range(4):
        try:
            with urllib.request.build_opener(NoRedirect()).open(req,timeout=60) as r:
                raw=r.read(64*1024*1024+1)
            if len(raw)>64*1024*1024: raise ValueError('Provider response too large')
            if any(s and s.encode() in raw for s in secrets): raise ValueError('Response contains credential; refusing to store')
            return raw
        except urllib.error.HTTPError as e:
            if e.code not in (429,500,502,503,504) or attempt==3: raise RuntimeError(f'Provider HTTP {e.code}; verify account and endpoint') from None
        except (urllib.error.URLError,TimeoutError):
            if attempt==3: raise RuntimeError('Provider network request failed') from None
        time.sleep(2**attempt)

def interval(start,end):
    if day(start)>day(end) or day(end)>=dt.datetime.now(NY).date(): raise ValueError('Use completed dates only')

def bar(s,d,b): return (s,d,*[float(b[k]) for k in ('o','h','l','c','v')])

def alpaca(w,symbols,start,end,adjustment='all',feed='sip',fetch=get):
    interval(start,end); key=credential('APCA_API_KEY_ID'); secret=credential('APCA_API_SECRET_KEY')
    params=dict(symbols=','.join(symbols),timeframe='1Day',start=dt.datetime.combine(day(start),dt.time.min,NY).isoformat(),end=dt.datetime.combine(day(end),dt.time(23,59,59),NY).isoformat(),adjustment=adjustment,feed=feed,limit=10000,sort='asc')
    pages=[]; rows=[]; seen=set()
    while True:
        raw=fetch('https://data.alpaca.markets/v2/stocks/bars',params,{'APCA-API-KEY-ID':key,'APCA-API-SECRET-KEY':secret},(key,secret)); pages.append(raw); result=json.loads(raw)
        for s,bs in result['bars'].items():
            if s not in symbols: raise ValueError('Unexpected symbol')
            for b in bs:
                d=dt.datetime.fromisoformat(b['t'].replace('Z','+00:00')).astimezone(NY).date().isoformat()
                if start<=d<=end: rows.append(bar(s,d,b))
        token=result.get('next_page_token')
        if not token: break
        if token in seen: raise ValueError('Repeated page token')
        seen.add(token); params['page_token']=token
    if set(r[0] for r in rows)!=set(symbols): raise ValueError('Missing requested symbol')
    return w.ingest('alpaca','bars',dict(symbols=sorted(symbols),start=start,end=end,adjustment=adjustment,feed=feed),pages,rows)

def fred(w,series,start,end,fetch=get):
    interval(start,end); key=credential('FRED_API_KEY'); pages=[]; rows=[]; offset=0
    while True:
        raw=fetch('https://api.stlouisfed.org/fred/series/observations',dict(series_id=series,api_key=key,file_type='json',observation_start=start,observation_end=end,realtime_start='1776-07-04',realtime_end='9999-12-31',output_type=1,limit=100000,offset=offset),None,(key,)); pages.append(raw); result=json.loads(raw)
        observations=result['observations']
        for r in observations:
            if not start<=r['date']<=end: raise ValueError('Unexpected FRED observation date')
            rows.append((series,r['date'],r['realtime_start'],r['realtime_end'],None if r['value']=='.' else float(r['value'])))
        offset+=len(observations)
        if offset>=int(result['count']): break
        if not observations: raise ValueError('Incomplete FRED pagination')
    return w.ingest('fred','macro',dict(series=series,start=start,end=end,availability='previous_calendar_day',output_type=1),pages,rows)

def massive(w,symbol,start,end,fetch=get):
    interval(start,end); key=credential('MASSIVE_API_KEY'); symbol=urllib.parse.quote(symbol,safe=''); pages=[]; rows=[]; seen=set()
    url=f'https://api.massive.com/v2/aggs/ticker/{symbol}/range/1/day/{start}/{end}'; params=dict(adjusted='false',sort='asc',limit=50000)
    while url:
        if url in seen: raise ValueError('Repeated Massive page')
        seen.add(url); raw=fetch(url,params,{'Authorization':'Bearer '+key},(key,)); pages.append(raw); result=json.loads(raw)
        if result.get('adjusted') is not False or result.get('status')!='OK' or result.get('ticker')!=symbol: raise ValueError('Unexpected Massive response')
        for b in result.get('results',[]):
            d=dt.datetime.fromtimestamp(b['t']/1000,NY).date().isoformat()
            if start<=d<=end: rows.append(bar(symbol,d,b))
        url=result.get('next_url'); params=None
        if url and urllib.parse.urlsplit(url).netloc!='api.massive.com': raise ValueError('Unexpected Massive page host')
    return w.ingest('massive','bars',dict(symbol=symbol,start=start,end=end,adjustment='raw'),pages,rows)

def cboe(w,start,end,fetch=get):
    interval(start,end); raw=fetch('https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv'); rows=[]
    for r in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
        d=dt.datetime.strptime(r['DATE'],'%m/%d/%Y').date().isoformat()
        if start<=d<=end: rows.append(('VIX',d,d,'9999-12-31',float(r['CLOSE'])))
    # Current downloadable history is not a vintage archive; not eligible for historical as-of claims.
    return w.ingest('cboe','macro',dict(series='VIX',start=start,end=end,availability='assumed_next_day_not_vintage_verified'),[raw],rows)

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--db',default='warehouse/market.sqlite'); p.add_argument('source',choices=['alpaca','fred','massive','cboe']); p.add_argument('--start',required=True); p.add_argument('--end',required=True); p.add_argument('--symbol',default='SPY'); p.add_argument('--series',choices=SERIES,default='DFF'); p.add_argument('--adjustment',choices=['raw','all'],default='all'); a=p.parse_args(); w=Warehouse(a.db)
    if a.source=='alpaca':
        from lab import UNIVERSE
        b=alpaca(w,UNIVERSE,a.start,a.end,a.adjustment)
    elif a.source=='fred': b=fred(w,a.series,a.start,a.end)
    elif a.source=='massive': b=massive(w,a.symbol,a.start,a.end)
    else: b=cboe(w,a.start,a.end)
    print(json.dumps({'batch':b,'raw_verified':w.verify(b)},indent=2))

if __name__=='__main__': main()
