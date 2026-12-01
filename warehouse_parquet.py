"""Optional DuckDB analytics export. Install DuckDB separately; no network or orders."""
import argparse,json
from pathlib import Path
from contextlib import closing
from warehouse import Warehouse,digest


def export(db,batch,out):
    import duckdb
    import pandas as pd
    w=Warehouse(db); out=Path(out)
    if out.exists() or out.with_suffix(out.suffix+'.metadata.json').exists(): raise FileExistsError('Choose a new Parquet path')
    if not w.verify(batch): raise ValueError('Raw integrity check failed')
    with closing(w.connect()) as con:
        info=con.execute('SELECT * FROM batches WHERE id=?',(batch,)).fetchone()
        if not info: raise ValueError('Unknown batch')
        table={'bars':'bars','macro':'macro'}[info['kind']]
        frame=pd.read_sql_query(f'SELECT * FROM {table} WHERE batch=? ORDER BY 1,2,3,4',con,params=(batch,))
    out.parent.mkdir(parents=True,exist_ok=True)
    with closing(duckdb.connect(':memory:')) as d:
        d.register('frozen_batch',frame); d.table('frozen_batch').write_parquet(str(out),compression='zstd')
    meta=dict(batch=batch,source=info['source'],kind=table,rows=len(frame),sha256=digest(out.read_bytes()))
    out.with_suffix(out.suffix+'.metadata.json').write_text(json.dumps(meta,indent=2)); return meta

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--db',default='warehouse/market.sqlite'); p.add_argument('batch'); p.add_argument('out'); a=p.parse_args(); print(json.dumps(export(a.db,a.batch,a.out),indent=2))
