"""Point-in-time daily macro features on the frozen market panel's dates."""
import argparse,csv,datetime as dt,json,io
from pathlib import Path
from contextlib import closing
from warehouse import Warehouse, day, digest


def build(w,market,batches,out):
    """Return latest dated observation for each selected FRED series, as of prior day.
    Report observation date and vintage start with every value. Nulls remain null.
    No model or regime decision is made by this module.
    """
    out=Path(out); manifest_path=out.with_suffix(out.suffix+'.metadata.json')
    if out.exists() or manifest_path.exists(): raise FileExistsError('Choose a new output path')
    if not batches: raise ValueError('Provide at least one FRED batch')
    with closing(w.connect()) as db:
        w._info(db,market,'bars'); dates=[r[0] for r in db.execute('SELECT DISTINCT day FROM bars WHERE batch=? ORDER BY day',(market,))]
        mapping={}
        for batch in batches:
            info=w._info(db,batch,'macro'); meta=json.loads(info['meta']); series=meta.get('series')
            if info['source']!='fred' or not series or series in mapping: raise ValueError('One FRED batch per series required')
            actual={r[0] for r in db.execute('SELECT DISTINCT series FROM macro WHERE batch=?',(batch,))}
            if actual!={series}: raise ValueError('Series metadata mismatch')
            mapping[series]=batch
        if not all(w.verify(b) for b in [market,*batches]): raise ValueError('Raw integrity check failed')
        buf=io.StringIO(newline=''); writer=csv.writer(buf); keys=sorted(mapping)
        writer.writerow(['date',*[f'{s}_{k}' for s in keys for k in ('value','observation','vintage','age_days')]])
        missing={s:0 for s in keys}
        for date in dates:
            cutoff=(day(date)-dt.timedelta(days=1)).isoformat(); row=[date]
            for s in keys:
                r=db.execute('''SELECT value,observation,vintage_start FROM macro WHERE batch=? AND series=? AND observation<=? AND vintage_start<=? AND vintage_end>=? ORDER BY observation DESC LIMIT 1''',(mapping[s],s,cutoff,cutoff,cutoff)).fetchone()
                if r is None: row.extend([None]*4); missing[s]+=1
                else:
                    row.extend([r['value'],r['observation'],r['vintage_start'],(day(date)-day(r['observation'])).days]); missing[s]+=int(r['value'] is None)
            writer.writerow(row)
    payload=buf.getvalue().encode(); meta=dict(market_batch=market,series_batches=mapping,rows=len(dates),missing=missing,sha256=digest(payload),availability='through_previous_calendar_day',warning='Historical vintage dates only; exact intraday publication and vendor corrections not certified. No imputation.')
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('xb') as f: f.write(payload)
    with manifest_path.open('x',encoding='utf-8') as f: json.dump(meta,f,indent=2)
    return meta

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--db',default='warehouse/market.sqlite'); p.add_argument('--market',required=True); p.add_argument('--fred',nargs='+',required=True); p.add_argument('--out',required=True); a=p.parse_args(); print(json.dumps(build(Warehouse(a.db),a.market,a.fred,a.out),indent=2))
