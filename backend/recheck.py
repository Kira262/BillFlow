"""Check suspicious OCR on a second image crop. Never solve for a missing input."""
from PIL import Image
import re
from . import vision
from .money import number,cash

def supported(q,v):
    qty=number(q)
    rate=number(v['rate'])
    printed=number(v['printed'])
    disc=number(v['discount'] or '0')
    if any(x is None for x in (qty,rate,printed,disc)) or disc>100:return None
    if any(number(v[k] or '0')!=0 for k in ('scheme','scheme_amount','scd')):return None
    return cash(qty*rate*(100-disc)/100)==printed

def check_crops(gray,rows,layout,limit=12):
    areas={s['key']:s for s in layout}
    if 'printed' in areas:
        c=areas['printed']
        if c['right']>c['left']:
            for rec in rows:
                if not limit:return
                v=rec['values']
                if v.get('printed','').strip():
                    continue
                a,b=rec['band']
                crop=gray.crop((c['left'],a,c['right'],b))
                if crop.height>160 or crop.width>1200:
                    continue
                limit-=1
                enlarged=crop.resize((2*crop.width,2*crop.height),Image.Resampling.LANCZOS)
                lines=vision.tesseract(enlarged,7)
                if len(lines)!=1:
                    continue
                words=lines[0]
                other=' '.join(w['t'] for w in words).strip().replace(',','')
                if not re.fullmatch(r'\d+(?:\.\d{1,2})?',other):
                    continue
                score=min((w['c'] for w in words),default=0)
                if score<80:
                    continue
                v['printed']=other
                rec['confidence']['printed']=score

    for key in ('qty','batch','name'):
        if key not in areas:continue
        c=areas[key]
        if c['right']<=c['left']:continue
        for rec in rows:
            if not limit:return
            v=rec['values']
            old=v[key]
            if not old:continue
            confidence=rec['confidence'].get(key,0)
            if key=='qty' and supported(old,v) is not False:continue
            if key=='batch' and confidence>=60:continue
            if key=='name' and (not old.endswith('.') or confidence>=85):continue
            a,b=rec['band']
            crop=gray.crop((c['left'],a,c['right'],b))
            if crop.height>160 or crop.width>1200:continue
            limit-=1
            enlarged=crop.resize((2*crop.width,2*crop.height),Image.Resampling.LANCZOS)
            lines=vision.tesseract(enlarged,7)
            if len(lines)!=1:continue
            words=lines[0]
            other=' '.join(w['t'] for w in words).strip()
            score=min(w['c'] for w in words)
            if not other or other==old or score<80:continue
            if key=='qty' and (not re.fullmatch(r'\d+(?:\.\d+)?',other) or not supported(other,v)):continue
            if key=='name' and other!=old[:-1]:continue
            if key=='batch' and not re.fullmatch(r'[a-zA-Z0-9./-]+',other):continue
            if score>confidence:
                rec['confidence'][key]=score
                v[key]=other
                other=old
            rec.setdefault('alternates',{})[key]=other
