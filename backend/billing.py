"""Bill-specific metadata stays separate from item-level fields."""
import re
from .dates import find_bill_date, find_purchase_date, month_of
from . import grid, vision

def grand_total_label(label):
    return bool(re.search(
        r'\b(?:grand\s*total|invoice\s*total|net\s*payable|amount\s*payable|total\s*amt|calc\.?\s*total)\b',
        label,re.I))

def page_sequence(label):
    match=re.search(r'\bpage\s*(?:(?:no|number)\.?\s*)?[:#-]?\s*(\d{1,3})(?:\s*(?:of|/)\s*(\d{1,3}))?\b',
                    label,re.I)
    if not match:return {}
    number=int(match[1])
    count=int(match[2]) if match[2] else None
    if number<1 or number>100 or count is not None and not number<=count<=100:return {}
    result={'page_number':number}
    if count is not None:result['page_count']=count
    return result

def detect_details(im,above,lines,rows,mode,meta):
    details={}
    totals={}
    for line in lines:
        details.update(page_sequence(' '.join(w['t'] for w in line)))
        if details.get('page_number'):break
    bill_date = find_bill_date((' '.join(w['t'] for w in line) for line in above),
                               screen=mode=='screen grid')
    if bill_date:
        details['bill_date'] = bill_date
        meta['month'] = month_of(bill_date)
    purchase = find_purchase_date((' '.join(w['t'] for w in line) for line in above),
                                  screen=mode=='screen grid')
    if purchase:
        details['purchase_date'] = purchase
    if not rows:return details,totals
    bottom=rows[-1]['band'][1]
    label=next((' '.join(w['t'] for w in line) for line in lines
                if grid.center(line)>bottom and grand_total_label(' '.join(w['t'] for w in line))),'')
    details['grand_total_label']=label
    details['shows_grand_total']=bool(label)
    for line in above:
        s=' '.join(w['t'] for w in line)
        bill=re.search(r'\b(?:Bill|Invoice)\s*(?:No|Number)\b[.:; |#-]*([\w/.-]*\d[\w/.-]*)',s,re.I)
        if not bill:bill=re.search(r'\bBill\s*No[.:; |#-]+([\w/.-]*\d[\w/.-]*)',s,re.I)
        if bill:
            meta['invoice']=bill[1].strip('.')
            # Re-read low-confidence identifiers in isolation. Only case changes
            # with a strong second reading are eligible for automatic selection.
            for word in line:
                if word['t']!=meta['invoice'] or word['c']>=70:continue
                x,y,w,h=(word[k] for k in ('x','y','w','h'))
                pad=max(3,round(h*.3))
                crop=im.crop((x-pad,y-pad,x+w+pad,y+h+pad))
                from PIL import Image
                enlarged=crop.resize((crop.width*2,crop.height*2),Image.Resampling.LANCZOS)
                other=[w for row in vision.tesseract(enlarged,7) for w in row]
                if len(other)==1 and other[0]['c']>=85:
                    alt=other[0]['t']
                    if alt!=word['t'] and alt.casefold()==word['t'].casefold():
                        details['invoice_first_read']=word['t']
                        meta['invoice']=alt
        if mode=='printed grid' and bill and re.search(r'Pur\s*No',s,re.I):
            cy=grid.center(line)
            rowheight=round(im.width*.01)
            side=im.crop((0,max(0,cy-round(rowheight*1.4)),round(im.width*.45),cy+round(rowheight*.45)))
            s2=' '.join(w['t'] for ln in vision.tesseract(side) for w in ln)
            m=re.search(r'\b([A-Z]+\d{2,})\s+[^A-Za-z]*(.+?\b(?:agenc\w+|pharma\w*|healthcare|medical\w*\s+agency|traders|distributors|ltd)\b)',s2,re.I)
            if m:
                details['supplier_code']=m[1]
                meta['company']=m[2]
        if mode=='screen grid':
            m=re.search(r'\bSupplier\s+([^|(]+)',s,re.I)
            if m:meta['company']=m[1].strip()
        m=re.search(r'\bPur\s*No[^\w]*([\w/-]+\d[\w/-]*)',s,re.I)
        if m:details['purchase_number']=m[1]
    return details,read_footer(im,lines,rows,mode)

def read_footer(im,lines,rows,mode):
    """Suggest only amounts that can be tied to a label. Never derive a missing adjustment."""
    import numpy as np
    bottom=rows[-1]['band'][1]
    result={}
    tail=[line for line in lines if grid.center(line)>bottom]
    if bottom>=im.height-1:return result
    if mode=='printed grid':
        # A separate raw pass helps distinguish zeros and decimal points after rule removal.
        crop=im.crop((0,bottom,im.width,im.height))
        tail=vision.tesseract(crop)
    for i,line in enumerate(tail):
        s=' '.join(w['t'] for w in line)
        if mode=='printed grid' and i+1<len(tail) and re.search(r'round\s*off',s,re.I) and 'total' in s.lower():
            labels={'cgst':'cgst','cgt':'cgst','cggt':'cgst','sgst':'sgst','igst':'igst','igstamt':'igst','sgstamt':'sgst',
                    'cgstamt':'cgst','round':'adjustment','total':'total'}
            for word in line:
                key=labels.get(re.sub('[^a-z]','',word['t'].lower()))
                if not key:continue
                x=word['x']+word['w']/2
                nearby=[w['t'] for w in tail[i+1] if abs(x-w['x']-w['w']/2)<im.width*.032 and re.fullmatch(r'[+-]?\d*\.\d\d',w['t'])]
                if len(nearby)==1:result[key]=nearby[0]
        if mode!='screen grid':continue
        for key,pat in [('cgst','CGST Amt'),('sgst','SGST Amt'),('igst','IGST Amt'),('total',r'Total Amt|Calc. Total'),('payable','Payable')]:
            match=re.search(r'\b(?:'+pat+r')[. |:]*?([+-]?\d+\.\d\d)\b',s,re.I)
            if match:result.setdefault(key,match[1])
        if re.search(r'\bTDS\b.*%',s,re.I) and re.fullmatch(r'\d+\.\d\d',line[-1]['t']):
            result['tds']=line[-1]['t']
        if re.search(r'\bCoin\s*Adj',s,re.I):
            word=line[-1]
            t=word['t']
            if re.fullmatch(r'[+-]?\d*\.\d\d',t):result['adjustment']=t
            elif re.fullmatch(r'\d\d',t):
                # Inspect the leading character for a detached baseline dot.
                x,y,w,h=(word[k] for k in ('x','y','w','h'))
                a=np.asarray(im.crop((x-h//2,y,x+w,y+h)).convert('L'))<150
                from .vision import segments
                groups=list(segments(a.any(0)))
                if len(groups)>=3:
                    l,r=groups[0]
                    if r-l<=h*.29 and r<=h*.7 and not a[:int(.65*h),l:r].any() and a[:,l:r].sum()>=2:
                        result['adjustment']='.'+t
    return result
