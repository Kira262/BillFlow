"""Compare independent readings without changing any reviewed value."""
from collections import Counter
from .money import number, cash
from .headings import FIELDS

NUMERIC=set('qty free_qty rate mrp discount scheme gst printed sale_rate scheme_amount scd old_mrp cgst sgst igst'.split())


def normalized(key, value):
    text=value.strip().upper()
    if key in NUMERIC:
        n=number(text.removesuffix('%').strip())
        if n is not None:
            return n
    return ' '.join(text.split())


def identity(row,key):
    return normalized(key,row['values'][key])


def links(rows, local):
    # Only mutual, unique matches. Neither row position nor name alone
    # identifies a batch of medicine.
    def candidates(row):
        v=row['values']
        batch=identity(row,'batch')
        name=identity(row,'name')
        pack=identity(row,'pack')
        exp=v['exp']
        for i,other in enumerate(local):
            same_name=name and name==identity(other,'name')
            same_batch=batch and batch==identity(other,'batch')
            same_pack=pack and pack==identity(other,'pack')
            same_exp=exp and exp==other['values']['exp']
            if same_batch and (same_name or (same_exp and same_pack)):
                yield i
            elif same_name and same_pack and same_exp and (not batch or not identity(other,'batch')):
                yield i
    choices=[list(candidates(row)) for row in rows]
    counts=Counter(i for group in choices for i in group)
    return [(row,local[group[0]]) for row,group in zip(rows,choices)
            if len(group)==1 and counts[group[0]]==1]


def reconciles(v):
    if any(number(v[k] or '0')!=0 for k in ('scheme','scheme_amount','scd')):
        return False
    q,r,d,total=(number(v[k].strip().removesuffix('%') or ('0' if k=='discount' else ''))
                 for k in ('qty','rate','discount','printed'))
    return bool(q and r and d is not None and d<=100 and total is not None
                and cash(q*r*(100-d)/100)==total)


def compare(doc, local):
    pairs=links(doc['rows'],local['rows'])
    for row,second in pairs:
        values=row['values']
        if second.get('band'):
            row['band']=second['band']
        for key in FIELDS:
            other=second['values'][key]
            if not other or normalized(key,other)==normalized(key,values[key]):
                continue
            if key in NUMERIC and number(other.removesuffix('%').strip()) is None:
                continue
            if key=='hsn' and (not other.isdigit() or len(other) not in (4,6,8)):
                continue
            if not values[key] and key in NUMERIC and normalized(key,other)==0:
                continue
            resolves=(key in ('qty','rate','discount','printed') and not reconciles(values)
                      and reconciles({**values,key:other}))
            if not resolves and second.get('confidence',{}).get(key,0)<75:
                continue
            row.setdefault('alternates',{})[key]=other
    if pairs:
        doc.update(page=local['page'],head=local['head'])
    doc['comparison']=dict(matched=len(pairs),localRows=len(local['rows']),total=len(doc['rows']))
