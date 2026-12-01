import json, tempfile, unittest
from pathlib import Path
import pandas as pd
from macro_dashboard import render

class DashboardTests(unittest.TestCase):
    def test_safe_embedded_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/'manifest.json').write_text(json.dumps(dict(mode='SYNTHETIC',holdout_evaluated=False,live_eligible=False,folds=[])))
            pd.DataFrame([dict(fold=1,bot='</script><script>bad()</script>',policy='price_only',bps=10,return_pct=1.,max_dd_pct=2.,sharpe=.5,trades=1,halted=True,entry_candidates=1)]).to_csv(root/'folds.csv',index=False)
            page=render(root); self.assertIn('\\u003c/script\\u003e',page); self.assertNotIn('</script><script>bad()',page); self.assertIn('"halted": true',page)
            (root/'manifest.json').write_text(json.dumps(dict(mode='bad',holdout_evaluated=True,live_eligible=False,folds=[])))
            with self.assertRaises(ValueError): render(root)

if __name__=='__main__': unittest.main()
