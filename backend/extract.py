"""Header-first parsing. Unmapped fields stay blank and the source stays available."""
from __future__ import annotations
import base64,io,re,time
from .dates import find_bill_date, month_of, expiry_month
from statistics import median
from PIL import Image
import numpy as np
from . import vision, grid

from . import headings, ruled
from .headings import FIELDS, LABELS, alpha, header

def text(words):return ' '.join(w['t'] for w in words)
def bbox(words):
    y=int(median(w['y']+w['h']/2 for w in words))
    h=max(8,int(median(w['h'] for w in words)))
    return [max(0,y-h),y+h]

def estimate_columns(line,width):
    found=headings.detect(line)
    xs=[e['center'] for e in found]
    cuts=[0]+[round((a+b)/2) for a,b in zip(xs,xs[1:])]+[width]
    return [dict(key=h['key'],label=h['label'],left=a,right=b) for h,a,b in zip(found,cuts,cuts[1:])]

def locate(lines):
    opts=[]
    for i,line in enumerate(lines):
        a=header(line);fields={k for x,k in a if k in FIELDS}
        if len(fields)>=4 and fields.intersection({'name','qty','batch','exp'}):
            opts.append((len(fields)+int('name' in fields),-i,a))
    if not opts:return None
    _,neg,anchors=max(opts)
    return -neg,anchors

def candidates(lines,start):
    found=[]
    for line in lines[start:]:
        s=text(line)
        if re.search(r'\b(grand\s*total|total|tax summary|sub\s*total|round off|taxable total|net payable|outstanding|rupees)\b',s,re.I) and found:break
        if len(line)<5:continue
        exp=bool(re.search(r'(?<!\d)(?:0?[1-9]|1[012])\s*[/.-]\s*(?:20)?\d\d(?!\d)',s))
        prices=len(re.findall(r'\d+[.,]\d{2,4}\b',s))
        if not (prices>=3 or (exp and prices>=1)):continue
        if len({k for _,k in header(line) if k in FIELDS})>=4:continue
        if not re.search(r'[A-Za-z]{2,}',s):continue
        if found and grid.center(line)-grid.center(found[-1])>max(160,9*median(w['h'] for w in found[-1])):break
        found.append(line)
    return found

def value(key,words):
    s=' '.join(w['t'] for w in words if re.search('[a-zA-Z0-9]',w['t'])).strip(' |[]{}()~“”‘’©=_—:;\\')
    s=s.strip(chr(39)+chr(34))
    if key=='rpl' and text(words)=='?':return '?'
    if key=='exp':
        try:return expiry_month(s)
        except ValueError:return s  # Keep unreadable text available for review.
    if key in ('batch','hsn','item_code'):s=s.replace(' ','')
    if key in ('discount','gst','cgst','sgst','igst'):s=s.rstrip('%')
    return s

def row(line,cells):
    values={k:'' for k in FIELDS};conf={}
    for key,words in cells.items():
        if key not in values:continue
        values[key]=value(key,words)
        if values[key]:conf[key]=min((w['c'] for w in words),default=0)
    return {'original':{key:text(words) for key,words in cells.items() if key in FIELDS},'values':values,'confidence':conf,'band':bbox(line),'source':text(line)}

def map_line(line,anchors):
    slots=[[] for _ in anchors]
    for w in line:
        pos=w['x']+w['w']/2
        if pos>anchors[-1][0]+max(70,3*w['h']):continue
        # Nearest heading, except descriptions can extend across a wide left-aligned column.
        index=min(range(len(anchors)),key=lambda n:abs(anchors[n][0]-pos))
        x,key=anchors[index]
        if index and anchors[index-1][1]=='name' and w['x']<x-max(45,w['h']*2.3) and pos<x-38 and key in FIELDS:index-=1
        if key=='manufacturer' and index+1<len(anchors) and anchors[index+1][1]=='name' and w['x']>x+max(32,w['h']*1.65):index+=1
        slots[index].append(w)
    record=row(line,{key:words for (_,key),words in zip(anchors,slots) if key in FIELDS})
    record['unmapped']=[dict(label=key,text=text(words)) for (_,key),words in zip(anchors,slots) if key not in FIELDS]
    return record

def table(gray,clean,head,items,anchors):
    rows=[map_line(line,anchors) for line in items]
    # Only attempt the ruled layout if several boundaries span the table.
    if not items or len(items)>6:return rows,anchors,'headings',estimate_columns(head,gray.width)
    grid_result=grid.isolate(clean,[head,*items],gray)
    if not grid_result:return rows,anchors,'headings',estimate_columns(head,gray.width)
    matrix,cuts=grid_result
    layout=headings.specs([text(cell) for cell in matrix[0]],cuts[0])
    labels=[s['key'] if s['key'] in FIELDS else None for s in layout]
    if len(set(labels)&set(FIELDS))<max(6,len({k for _,k in anchors if k in FIELDS})-1):return rows,anchors,'headings',estimate_columns(head,gray.width)
    for i,cells in enumerate(matrix[1:]):
        picked={k:cell for k,cell in zip(labels,cells) if k}
        for col,k in enumerate(labels):
            if k!='name':continue
            a,b=cuts[i+1][col:col+2]
            words=[w for w in items[i] if a<w['x']+w['w']/2<b and re.search(r'[A-Za-z0-9]',w['t'])]
            if words and (min(w['c'] for w in words)>=45 or not picked[k]):picked[k]=words
        rows[i]=row(items[i],picked)
        rows[i]['unmapped']=[dict(label=s['label'],text=text(cell)) for s,cell in zip(layout,cells) if s['key'] not in FIELDS]
        rows[i]['limits']={k:[int(cuts[i+1][j]),int(cuts[i+1][j+1])] for j,k in enumerate(labels) if k}
    return rows,[(cuts[0][i],k) for i,k in enumerate(labels) if k],'ruled cells',layout

def metadata(lines,width):
    company='';num=''
    date=month_of(find_bill_date(text(line) for line in lines))
    for line in lines:
        s=text(line)
        match=re.search(r'\b(?:inv(?:oice)?|bill|b)\s*[.#-]?\s*(?:no\.?|number|#)\s*[:.-]?\s*([\w/.-]*\d[\w/.-]*)',s,re.I)
        if match and not num:num=match[1].strip('.')
        if not company:
            left=text([w for w in line if w['x']<width*.46 and len(alpha(w['t']))>1]).strip(' >|\\:')
            if re.search(r'\b(pharma\w*|healthcare|medical\w*|agenc\w+|limited|ltd|traders|distributors|medico|enterprises)\b',left,re.I):
                company=re.split(r'\b(?:inv|gst|invoice|tax|no)\b',left,flags=re.I)[0].strip()
                m=re.search(r'^(.*?\b(?:limited|ltd|pharmaceuticals|healthcare)\b)',company,re.I)
                if m:company=m[1]
    for line in lines:
        s=text(line)
        if not num:
            m=re.search(r'\bNo[.]?\s*[:#]?\s*([A-Z]+-\d+[A-Z0-9-]*)\b',s,re.I)
            if m:num=m[1]
    return dict(company=company,invoice=num,month=date)

def prepare(im):
    ang=vision.deskew_angle(im)
    if ang:im=im.rotate(ang,resample=Image.Resampling.BICUBIC,expand=True,fillcolor='white')
    gray=im.convert('L')
    a=np.array(gray)
    digital=np.mean(a==255)>.35
    if digital:
        for y,z in vision.segments(np.mean(a<100,axis=1)>.6):
            if 12<z-y<im.height*.12:a[y:z]=255-a[y:z]
        clean=Image.fromarray(a)
    else:clean=vision.normalize(im)
    return im,gray,clean,ang,digital

def extract(raw,turn=None):
    start=time.monotonic()
    base=vision.read_image(raw)
    options=[turn] if turn is not None else [0,1,3,2]
    best=None
    for n in options:
        photo=base.rotate(-90*n,expand=True) if n else base
        # Read ruled photos before word detection can drop complete item lines.
        from . import cellscan
        try:
            geometry=cellscan.locate(photo)
            cells=cellscan.local_page(photo,geometry) if geometry else None
        except Exception:
            cells=None
        if cells:
            stream=io.BytesIO()
            photo.save(stream,format='JPEG',quality=94)
            cells.update(page=base64.b64encode(stream.getvalue()).decode('ascii'),turn=n,
                         elapsed=round(time.monotonic()-start,2))
            return cells
        im,gray,clean,ang,digital=prepare(photo)
        # A dark, high-contrast header bar often disappears in a paper cleanup pass.
        dark=np.mean(np.asarray(gray)<90,axis=1)
        screen=any(b-a>=12 for a,b in vision.segments(dark>.52)) and not digital
        variants=[lambda:clean] if digital else [lambda:vision.clean_lines(clean),lambda:vision.rules(clean)]
        if screen:variants.insert(0,lambda:im)
        for variant in variants:
            lines=vision.tesseract(variant())
            found=locate(lines)
            if not found:
                if best is None:best=(0,im,n,ang,[],[],'manual',lines,[],[],[])
                continue
            h,anchors=found
            items=candidates(lines,h+1)
            structured=ruled.read(im,lines[h],items,screen) if not digital and len(items)>=2 else None
            if structured:
                matrix,layout,cuts=structured
                rows=[]
                for idx,(line,cells) in enumerate(zip(items,matrix)):
                    values={s['key']:cell for s,cell in zip(layout,cells) if s['key'] in FIELDS}
                    record=row(line,values)
                    record['unmapped']=[dict(label=s['label'],text=text(cell)) for s,cell in zip(layout,cells) if s['key'] not in FIELDS]
                    record['limits']={s['key']:cuts[idx+1][j:j+2] for j,s in enumerate(layout) if s['key'] in FIELDS}
                    rows.append(record)
                anchors=[((s['left']+s['right'])/2,s['key']) for s in layout]
                mode='screen grid' if screen else 'printed grid'
            else:
                rows,anchors,mode,layout=table(gray,clean,lines[h],items,anchors)
            score=len(rows)*20+len({k for x,k in anchors if k in FIELDS})+5*(mode=='ruled cells')+sum(bool(re.fullmatch(r'\d+(?:\.\d+)?',r['values'][k])) for r in rows for k in ('qty','rate','printed','mrp','gst','discount'))
            if not best or score>best[0]:
                best=(score,im,n,ang,rows,anchors,mode,lines[:h],bbox(lines[h]),lines,layout)
            if rows and len(anchors)>=7 and mode!='ruled cells':break
        if best and best[4]:break
    _,im,n,ang,rows,anchors,mode,above,band,lines,layout=best
    meta=metadata(above,im.width) if band else dict(company='',invoice='',month='')
    if mode=='ruled cells':
        plain=metadata([l for l in vision.tesseract(im) if grid.center(l)<band[0]],im.width)
        original=base.rotate(-90*n,expand=True) if n else base
        raw_words=[w for line in vision.tesseract(original) for w in line]
        sine,cosine=np.sin(np.radians(ang)),np.cos(np.radians(ang))
        for r in rows:
            limits=r.pop('limits',{})
            r['alternates']={}
            for key in ('hsn','pack','batch','item_code'):
                if key not in limits or r['confidence'].get(key,0)>=85:continue
                left,right=limits[key]
                hits=[]
                for w in raw_words:
                    x=w['x']+w['w']/2-original.width/2
                    y=w['y']+w['h']/2-original.height/2
                    u=im.width/2+x*cosine+y*sine
                    v=im.height/2-x*sine+y*cosine
                    if left<u<right and r['band'][0]<v<r['band'][1] and w['w']<1.15*(right-left):hits.append(w)
                other=value(key,hits)
                if not other or other==r['values'][key]:continue
                if key=='hsn' and re.fullmatch('[0-9]{4,8}',other) and min(w['c'] for w in hits)>=88:
                    r['alternates'][key]=r['values'][key]
                    r['values'][key]=other
                    r['confidence'][key]=min(w['c'] for w in hits)
                else:r['alternates'][key]=other
        for k,v in plain.items():
            if v:meta[k]=v
    if mode=="headings":
        from .recheck import check_crops
        check_crops(gray,rows,layout)
    from .billing import detect_details
    details,totals=detect_details(im,above,lines,rows,mode,meta)
    if mode=='screen grid':band=[max(0,grid.center(lines[len(above)])-14),grid.center(lines[len(above)])+28]
    stream=io.BytesIO()
    im.save(stream,format='JPEG',quality=91)
    return dict(rows=rows,meta=meta,details=details,totals=totals,layout=layout,head=band,method=mode,turn=n,angle=ang,
        fields=[k for _,k in anchors if k in FIELDS],
        elapsed=round(time.monotonic()-start,2),
        page=base64.b64encode(stream.getvalue()).decode('ascii'))
