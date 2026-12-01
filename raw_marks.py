"""Extract exact raw Alpaca closes from frozen warehouse bytes. No external I/O.
Only verifies local provenance and normalized/raw consistency; not vendor authenticity.
"""
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import sqlite3
from warehouse import digest, canonical
from raw_accounting import day, dec, next_session

NY=ZoneInfo('America/New_York')


def extract_ohlc(path,batch,session,universe):
    day(session); next_session(session)
    u=set(universe)
    if not u: raise ValueError('Empty universe')
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('BEGIN')
        info=db.execute('SELECT source,kind,meta FROM batches WHERE id=?',(batch,)).fetchone()
        if not info or info[:2]!=('alpaca','bars'): raise ValueError('Alpaca bars required')
        meta=json.loads(info[2])
        if meta.get('adjustment')!='raw' or meta.get('feed')!='sip' or set(meta.get('symbols',[]))!=u or not meta['start']<=session<=meta['end']:
            raise ValueError('Raw SIP batch with matching coverage required')
        pages=db.execute('SELECT b.ordinal,r.hash,r.payload FROM batch_raw b JOIN raw r ON r.hash=b.hash WHERE b.batch=? ORDER BY b.ordinal',(batch,)).fetchall()
        rows=db.execute('SELECT symbol,day,open,high,low,close,volume FROM bars WHERE batch=? ORDER BY symbol,day',(batch,)).fetchall()
        if not pages or any(i!=ordinal or digest(payload)!=h for i,(ordinal,h,payload) in enumerate(pages)):
            raise ValueError('Raw page integrity mismatch')
        if digest(canonical([1,'alpaca','bars',meta,[h for _,h,_ in pages],rows]).encode())!=batch:
            raise ValueError('Normalized batch identity mismatch')
        original={}
        for _,_,payload in pages:
            for symbol,bars in json.loads(payload,parse_float=Decimal)['bars'].items():
                if symbol not in u: raise ValueError('Unexpected raw symbol')
                for b in bars:
                    t=datetime.fromisoformat(b['t'].replace('Z','+00:00'))
                    if t.tzinfo is None: raise ValueError('Naive raw timestamp')
                    d=t.astimezone(NY).date().isoformat()
                    if d!=session: continue
                    if symbol in original: raise ValueError('Duplicate raw bar')
                    original[symbol]=tuple(dec(b[k],positive=True) for k in ('o','h','l','c','v'))
        normalized={s:vals for s,d,*vals in rows if d==session}
        if set(original)!=u or set(normalized)!=u: raise ValueError('Incomplete raw marks')
        if any(tuple(float(v) for v in original[s])!=tuple(normalized[s]) for s in u): raise ValueError('Raw and normalized records disagree')
        return dict(day=session,price_basis='raw',source_sha256=batch,marks={s:format(original[s][3],'f') for s in sorted(u)},
                    opens={s:format(original[s][0],'f') for s in sorted(u)})


def extract(path,batch,session,universe):
    out=extract_ohlc(path,batch,session,universe); out.pop('opens'); return out
