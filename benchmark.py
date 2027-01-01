"""Offline OCR benchmark. Read answers only after extracting a page."""
from decimal import Decimal,InvalidOperation
from pathlib import Path
import json,re
from collections import Counter
from backend.extract import extract
SAMPLES=Path(__file__).resolve().parent/'samples'
def equal(key,truth,got):
    a,b=truth.strip().upper(),got.strip().upper()
    if not a or not b:return a==b
    if key=='exp' and re.fullmatch(r'20\d\d-\d\d',a):a=a[-2:]+'-'+a[2:4]
    if key=='pack':return a.replace(' ','')==b.replace(' ','')
    if key in ('qty','free_qty','rate','mrp','discount','gst','printed','scheme'):
        try:return Decimal(a)==Decimal(b)
        except InvalidOperation:return False
    return a==b

def compare(rows,truth):
    keys=list(truth[0])
    errors=Counter()
    hits=0
    filled=0
    for i in range(max(len(rows),len(truth))):
        for k in keys:
            if i>=len(rows) or i>=len(truth) or not equal(k,truth[i][k],rows[i]['values'].get(k,'')):errors[k]+=1
            else:
                hits+=1
                filled+=int(bool(truth[i][k]))
    return dict(rows=len(rows),expected=len(truth),matches=hits,positions=len(keys)*max(len(rows),len(truth)),populated_matches=filled,populated=sum(bool(r[k]) for r in truth for k in keys),mismatches=dict(errors))

if __name__=='__main__':
    for stem in ('sample-20-1','dense-40'):
        doc=extract((SAMPLES/(stem+'.png')).read_bytes())
        truth=json.loads((SAMPLES/(stem+'.json')).read_bytes())
        print(stem,compare(doc['rows'],truth),'seconds',doc['elapsed'],flush=True)
    print('Local OCR only. Synthetic results include expected blanks. Review real photos separately.')
