"""Operator-confirmed OCR substitutions. Apply only when reading a new image."""
import re

# (full product label, original OCR pack) -> confirmed pack
CORRECTIONS={('STOLINGUMPAINT-7%CD','10TAB'):'15ML'}


def compact(text):
    return ''.join(text.upper().split()).replace('–','-').replace('—','-')


def mismatch(v):
    return bool(re.search(r'\bGUM\s*PAINT\b',v['name'],re.I) and
                re.search(r'(?:TAB(?:LET)?S?|CAP(?:SULE)?S?)\.?$',compact(v['pack'])))


def apply(doc):
    for row in doc['rows']:
        v=row['values']
        key=compact(v['name']),compact(v['pack'])
        pack=CORRECTIONS.get(key)
        if not pack:
            continue
        row.setdefault('original',{}).setdefault('pack',v['pack'])
        row['pack_correction']={'before':v['pack'],'after':pack,'name':v['name']}
        v['pack']=pack
        row.get('confidence',{}).pop('pack',None)
        alt=row.get('alternates',{})
        if compact(alt.get('pack','')) in (key[1],compact(pack)):
            alt.pop('pack',None)
