"""Stable review keys. Only whole labels are matched, longest labels first."""
import re
from collections import Counter

# First 14 fields are the original review schema, in their existing order.
COLUMNS = {
    'item_code': ('Item code', 'code pcode icode itemcode productcode sku'),
    'name': ('Product', 'description particulars product productname item itemname medicine brand name productdescription itemdescription desipton'),
    'pack': ('Pack', 'pack packing pck packs pk packsize'),
    'hsn': ('HSN', 'hsn hsnno hsncode hsnsac nsn itemhsncode itemhsn'),
    'batch': ('Batch', 'batch batchno bno batchnum lot lotno baich'),
    'exp': ('Expiry', 'exp expiry expire expdate expirydate expl'),
    'qty': ('Qty', 'qty quantity billedqty units qnty qnt qry'),
    'free_qty': ('Free', 'free freeqty fq fr frqty bonus fqty'),
    'rate': ('Purchase / unit rate', 'rate price ptr unitrate prate purchrate purcrate purchaserate purrt purrate prt'),
    'mrp': ('MRP', 'mrp maxretailprice'),
    'discount': ('Disc %', 'disc discount dis td discnt less discper d'),
    'scheme': ('Sch', 'scheme sch'),
    'gst': ('GST %', 'gst gstper taxpercent'),
    'printed': ('Printed amount', 'taxable taxablevalue taxableamt amount amt value netvalue lineamount amoun'),
    'sale_rate': ('Sale rate', 'srate salerate sellingrate salert srt'),
    'scheme_amount': ('Sch Amt', 'schamt schemeamt schemeamount schamount'),
    'scd': ('ScD', 'scd'),
    'old_mrp': ('Old MRP', 'oldmrp'),
    'cgst': ('CGST %', 'cgst cgstper'),
    'sgst': ('SGST %', 'sgst sgstper'),
    'igst': ('IGST %', 'igst igstper'),
    'rack': ('Rack', 'rack rackno'),
    'manufacturer': ('Manufacturer', 'mfac mfr mfgr mfg comp company manufacturer manufacturername'),
    'rpl': ('Rpl', 'rpl replacement'),
}
FIELDS = list(COLUMNS)
LABELS = [v[0] for v in COLUMNS.values()]
LOOKUP = {a:k for k,(_,aliases) in COLUMNS.items() for a in aliases.split()}
LOOKUP.update(dict.fromkeys('sr srl sl no sno srno slno serial'.split(), '_serial'))
LOOKUP.update(dict.fromkeys(('nmrp bd cv gstamt gstamount taxamt netamount netamt gstvalue tax total '
                             'cgstamt sgstamt igstamt cgstamount sgstamount igstamount').split(), '_other'))

# Common OCR confusions in printed and coloured heading cells. Never fix product data this way.
OCR_ALIASES={'ttem':'name','aty':'qty','temhsncode':'hsn','rol':'rpl'}
LOOKUP.update(OCR_ALIASES)

def alpha(s):
    return re.sub('[^a-z]', '', s.lower())

def resolve(label):
    return LOOKUP.get(alpha(label), '_unknown')

def guard_duplicates(fields):
    counts = Counter(fields)
    return ['_duplicate' if k in FIELDS and counts[k]>1 else k for k in fields]

def detect(line):
    """Record every occupied heading, including unknown slots that must absorb their own data."""
    words = [w for w in line if alpha(w['t']) or w['t']=='%']
    raw = []
    i = 0
    while i < len(words):
        start = words[i]
        parts = [start]
        for length in (3, 2):
            group = words[i:i+length]
            if len(group)!=length:
                continue
            label = ' '.join(w['t'] for w in group)
            if resolve(label)=='_unknown':
                continue
            if any(b['x']-a['x']-a['w'] > 2.1*a['h'] for a,b in zip(group,group[1:])) and alpha(label) not in ('productname','itemname'):
                continue
            # "Item | HSN Code" can be two independent headings.
            if alpha(label) in ('itemhsn','itemhsncode') and not any(h['key']=='name' for h in raw):
                continue
            if any(w['t']=='%' for w in group[:-1]):
                continue
            parts = group
            break
        i += len(parts)
        if i<len(words) and words[i]['t']=='%':
            parts.append(words[i])
            i+=1
        label = ' '.join(p['t'] for p in parts)
        right = parts[-1]['x']+parts[-1]['w']
        raw.append(dict(label=label,key=resolve(label),center=(start['x']+right)/2))
    keys=guard_duplicates([h['key'] for h in raw])
    for h,k in zip(raw,keys):
        h['key']=k
    return raw

def specs(labels, cuts):
    keys=guard_duplicates([resolve(s) for s in labels])
    return [dict(key=k,label=s,left=int(a),right=int(b)) for k,s,a,b in zip(keys,labels,cuts,cuts[1:])]

def header(line):
    return [(s['center'],s['key']) for s in detect(line)]
