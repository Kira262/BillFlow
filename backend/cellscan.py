"""Locate rows and ruled columns *before* OCR. Geometry is independent of returned text."""
from dataclasses import dataclass
from statistics import median
import re
import numpy as np
from PIL import Image, ImageFilter, ImageDraw, ImageFont
from . import linecheck, vision, headings, ruled
from .money import number, cash


@dataclass
class Table:
    centers: list
    step: int
    limits: list

    @property
    def count(self):
        return len(self.centers)-1

    def band(self, index):
        y = self.centers[index]
        return [y - self.step//2, y + (self.step+1)//2]


def _rules(g, start, height, step):
    # Track dark, nearly vertical strokes across a short stretch of the table.
    # Allow for perspective. Text stems cannot supply support over many lines.
    gap = max(2, round(.15*step))
    crop = g[start:start+height]
    dark = (np.minimum(np.roll(crop, gap, 1), np.roll(crop, -gap, 1)) - crop).clip(0,80)
    y = np.linspace(0, height-1, min(height,160), dtype=int)
    x = np.arange(g.shape[1])[None,:]
    reach = int(.15*height)
    scores = []
    for drift in range(-reach,reach+1):
        offset = np.rint(y*drift/(height-1)).astype(int)[:,None]
        scores.append(dark[y[:,None],(x+offset).clip(0,g.shape[1]-1)].mean(0))
    scores = np.array(scores)
    edges = []
    for left,right in vision.segments(scores.max(0)>40):
        m,j = np.unravel_index(scores[:,left:right].argmax(),(len(scores),right-left))
        edges.append((int(left+j),float(m-reach)/(height-1)))
    return edges


def locate(im):
    """Require all three strips to agree on the same ruled block and header."""
    gray = im.convert('L')
    gray.thumbnail((1800,2300))
    g = np.asarray(gray,dtype=np.float32)
    bg = np.asarray(gray.filter(ImageFilter.BoxBlur(max(3,gray.width//225))),dtype=np.float32)
    groups = [list(linecheck._runs(zone.mean(1),True))
              for zone in np.array_split(bg-g>32,3,axis=1)]
    if any(len(group)!=1 for group in groups):
        return
    strips = [group[0][0] for group in groups]
    if len(set(map(len,strips)))!=1 or len(strips[0])>41:
        return
    step = round(median(group[0][1] for group in groups))
    if not 14<=step<=64 or any(max(z)-min(z)>.36*step for z in zip(*strips)):
        return
    centers = [round(median(z)) for z in zip(*strips)]
    if centers[0]<step or centers[-1]+step>=gray.height:
        return
    edges = _rules(g,centers[0],min(8*step,centers[-1]-centers[0]),step)
    if not 9<=len(edges)<=32 or edges[-1][0]-edges[0][0]<.7*gray.width:
        return
    # Refine in each row so a slight bend cannot accumulate into a column shift.
    limits = []
    rad, search = round(.4*step), round(.2*step)
    for idx,cy in enumerate(centers):
        cuts = []
        for j,(x,m) in enumerate(edges):
            x0 = (limits[-1][j]+(cy-centers[idx-1])*m) if idx else x
            lo, hi = max(0,round(x0)-search), min(gray.width,round(x0)+search+1)
            profile = g[cy-rad:cy+rad,lo:hi].mean(0)
            if not profile.size:
                return
            cuts.append(lo+int(profile.argmin()))
        if min(np.diff(cuts))<max(10,.45*step):
            return
        limits.append(cuts)
    sx,sy=im.width/gray.width,im.height/gray.height
    return Table([round(y*sy) for y in centers],round(step*sy),
                 [[round(x*sx) for x in row] for row in limits])


def numbered(im, table):
    """Separate rows with gutters and put the same identifier at both edges."""
    row_h = table.step
    margin = 3*row_h
    gap = max(4, round(.55*row_h))
    top = table.band(1)[0]
    bottom = table.band(table.count)[1]
    out = Image.new('RGB',(im.width+2*margin,im.height+gap*(table.count+1)),'white')
    out.paste(im.crop((0,0,im.width,top)),(margin,0))
    draw = ImageDraw.Draw(out)
    font = ImageFont.load_default(size=max(11,round(.78*row_h)))
    y = top
    for i in range(1,table.count+1):
        y += gap
        a = top if i==1 else (table.centers[i-1]+table.centers[i])//2
        b = bottom if i==table.count else (table.centers[i]+table.centers[i+1])//2
        out.paste(im.crop((0,a,im.width,b)),(margin,y))
        for x in (4,im.width+margin+4):
            draw.text((x,y),f'R{i:02}',font=font,fill='#004ea3')
        y += b-a
    out.paste(im.crop((0,bottom,im.width,im.height)),(margin,y+gap))
    return out


def _tiles(im,table,wide=False):
    g = np.asarray(im.convert('L'),dtype=np.float32)
    rows = []
    rad = round(table.step*(.45 if wide else .4))
    pad = max(2,round(table.step*(.15 if wide else .1)))
    for y,cuts in zip(table.centers,table.limits):
        row=[]
        for a,b in zip(cuts,cuts[1:]):
            patch = g[y-rad:y+rad+1,a+pad:b-pad+1]
            contrast = np.percentile(patch,80) - patch
            ink = contrast*1.6 if wide else (contrast-10)*2.2
            tile = (255-ink).clip(0,255).astype('uint8')
            row.append(Image.fromarray(tile) if (tile<172).sum()>5 else None)
        rows.append(row)
    return rows


def _column(cells, scale, chars):
    out=[[] for _ in cells]
    if not any(cells):
        return out
    w = max(c.width for c in cells if c)+30
    h = max(c.height for c in cells if c)+14
    canvas = Image.new('L',(w,h*len(cells)),255)
    for i,c in enumerate(cells):
        if c:
            canvas.paste(c,(12,i*h+7))
    scale = min(scale, 9000//canvas.height)
    image = canvas.resize((w*scale,canvas.height*scale),Image.Resampling.LANCZOS)
    for line in vision.tesseract(image,6,chars):
        for word in line:
            index = int((word['y']+word['h']/2)/(h*scale))
            if index<len(cells) and cells[index]:
                out[index].append(word)
    return out


def supported(v):
    """Test observed amounts. Never solve for a missing input."""
    q,rate,disc,total = (number(v.get(k,'')) for k in ('qty','rate','discount','printed'))
    if not q or not rate or disc is None or disc>100 or total is None:
        return False
    if any(number(v.get(k) or '0')!=0 for k in ('scheme','scd','free_qty')):
        return False
    scheme = number(v.get('scheme_amount') or '0')
    if scheme is None:
        return False
    from decimal import localcontext
    with localcontext() as ctx:
        ctx.prec=56
        return cash((q*rate-scheme)*(100-disc)/100)==total


def read(im,table):
    """Read only complete, unambiguous purchase layouts. Blank tiles stay blank."""
    from .extract import text, value
    normal = _tiles(im,table)
    labels = [text(cell) for cell in ruled.mosaic([normal[0]])[0]]
    layout = headings.specs(labels,table.limits[0])
    keys = [c['key'] for c in layout]
    required = set('name pack batch exp qty discount rate mrp gst printed scheme_amount'.split())
    if not required.issubset(keys) or not set(keys).issubset(headings.FIELDS):
        return
    wide = _tiles(im,table,True)
    rows = [dict(values=dict.fromkeys(headings.FIELDS,''), original={}, confidence={},
                 band=table.band(i), limits={}) for i in range(1,table.count+1)]
    numeric = set('qty rate mrp sale_rate discount gst scheme_amount printed'.split())
    for j,key in enumerate(keys):
        tiles = wide if key in ('name','batch','rack','manufacturer') else normal
        cells = [row[j] for row in tiles[1:]]
        chars = '0123456789.' if key in numeric else ''
        if key in ('batch','rack'):
            chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-./'
        scale = 4 if key in ('rack','manufacturer','printed') else 2 if key=='batch' else 3
        readings = _column(cells,scale,chars)
        # Ask for a constrained second reading only for ambiguous pack prefixes.
        if key=='pack':
            second = _column(cells,scale,'0123456789.MLTABGPCX')
            for i,(old,new) in enumerate(zip(readings,second)):
                before,after = text(old).upper(),text(new).upper()
                if (re.fullmatch(r'[0-9]+(?:[.][0-9]+)?(?:ML|TAB|GM|CAP|G|MG|L)',after)
                    and before.translate(str.maketrans('OS','05'))==after
                    and not re.fullmatch(r'[0-9.]+(?:ML|TAB|GM|CAP|G|MG|L)',before)):
                    readings[i] = new
        for i,(row,words) in enumerate(zip(rows,readings)):
            v = value(key,words)
            row['values'][key]=v
            row['original'][key]=text(words)
            row['limits'][key]=table.limits[i+1][j:j+2]
            if v:
                row['confidence'][key]=min(w['c'] for w in words)
            elif cells[i] and key in ('scheme','scheme_amount','scd','free_qty'):
                # An inked but unreadable adjustment is not evidence of zero.
                return
    if 'rack' in keys:
        _rack_prefix(rows,[row[keys.index('rack')] for row in wide[1:]])
    if any(not all(r['values'][k] for k in ('name','batch','pack','qty','printed')) for r in rows):
        return
    if not all(supported(r['values']) for r in rows):
        if not _retry_digits(rows,keys,normal,wide):
            return
    return dict(rows=rows,fields=keys,head=table.band(0),layout=layout)


def _retry_digits(rows,keys,normal,wide):
    # For an otherwise readable grid try a second crop, never a computed value.
    bad=[i for i,row in enumerate(rows) if not supported(row['values'])]
    if len(bad)>max(3,len(rows)//3):
        return False
    from .extract import value
    choices={i:[] for i in bad}
    for field in ('qty','rate','discount','scheme_amount','printed'):
        if field not in keys:
            continue
        j=keys.index(field)
        cells=[r[j] for r in wide[1:]]
        if not any(cells[i] for i in bad):
            continue
        readings=_column(cells,4,'0123456789.')
        for i in bad:
            alternative=value(field,readings[i])
            if not normal[i+1][j] or number(alternative) is None:
                continue
            if supported({**rows[i]['values'],field:alternative}):
                choices[i].append((field,alternative))
    if any(len(v)!=1 for v in choices.values()):
        return False
    for i,options in choices.items():
        field,alt=options[0]
        row=rows[i]
        row.setdefault('alternates',{})[field]=row['values'][field]
        row['values'][field]=alt
        row['confidence'][field]=0
    return True


def _rack_prefix(rows,tiles):
    # Only attempt a separate prefix read on a consistent letter + digits layout.
    from .extract import text
    racks=[r['values']['rack'] for r in rows]
    if sum(bool(re.fullmatch(r'[A-Z][0-9]+',x)) for x in racks)<.75*len(rows):
        return
    cells=[c.crop((0,0,round(c.width*.22),c.height)) if c else None for c in tiles]
    prefixes=_column(cells,4,'ABCDEFGHIJKLMNOPQRSTUVWXYZ')
    for row,old,words in zip(rows,racks,prefixes):
        letter=text(words)
        if not (re.fullmatch(r'0[0-9]+',old) and re.fullmatch('[DO]',letter)):
            continue
        candidate=letter+old[1:]
        if candidate in racks:
            row['values']['rack']=candidate
            row.setdefault('alternates',{})['rack']=old


def top_fields(im, table):
    from .extract import metadata, text
    from .dates import find_bill_date, find_purchase_date
    top=table.centers[0]-round(.8*table.step)
    crop=vision.clean_lines(vision.normalize(im.crop((0,0,im.width,top))))
    scale=max(1,min(4,5000//crop.width,5000//crop.height))
    above=vision.tesseract(crop.resize((crop.width*scale,crop.height*scale),Image.Resampling.LANCZOS))
    meta=metadata(above,crop.width*scale)
    meta['company']=re.split(r'\s+(?:bill|invoice)\s*no\b',meta['company'],flags=re.I)[0]
    lines=[text(line) for line in above]
    details=dict(bill_date=find_bill_date(lines),purchase_date=find_purchase_date(lines))
    for s in lines:
        for label,target,key in [('bill',meta,'invoice'),('pur',details,'purchase_number')]:
            match=re.search(r'\b'+label+r'\s*no\b[^\w]*([\w/.-]+-\s+[0-9]+|[\w/.-]+)',s,re.I)
            if match:
                target[key]=match[1].replace(' ','').strip('.')
    return meta,details


def gross_evidence(im,table,rows):
    # Select a subtotal only if it also occurs as a monetary reading on the photo.
    from decimal import localcontext
    with localcontext() as ctx:
        ctx.prec=56
        gross=cash(sum(number(r['values']['qty'])*number(r['values']['rate']) for r in rows))
    region=im.crop((0,table.centers[-1]+table.step,round(im.width*.18),im.height))
    if min(region.size)<10:
        return
    c=vision.normalize(region)
    scale=max(1,min(4,4500//c.height))
    lines=vision.tesseract(c.resize((c.width*scale,c.height*scale), Image.Resampling.LANCZOS))
    for line in lines:
        for w in line:
            if re.fullmatch(r'[0-9,]+[.][0-9]{2}',w['t']) and number(w['t'])==gross:
                return w['t']


def local_page(im, table):
    data=read(im,table)
    if not data:
        return
    meta,details=top_fields(im,table)
    details['photo_lines']=table.count
    for row in data['rows']:
        if re.search('[0OD]',row['values']['batch']):
            row['confidence']['batch']=min(65,row['confidence'].get('batch',0))
    evidence=gross_evidence(im,table,data['rows'])
    if evidence:
        details['gross_subtotal']=evidence
    data.update(meta=meta,details=details,totals={},method='Local cell OCR',angle=0)
    return data


def reconcile(doc, im, table, local):
    """Adopt full cell readings only with independent invoice-level agreement."""
    from .crosscheck import normalized
    from decimal import localcontext
    if not local or len(local['rows'])!=table.count:
        return False
    rows=local['rows']
    if not all(supported(r['values']) for r in rows):
        return False
    with localcontext() as ctx:
        ctx.prec=56
        gross=cash(sum(number(r['values']['qty'])*number(r['values']['rate']) for r in rows))
        net=sum(number(r['values']['printed']) for r in rows)
    details=doc['details']
    footer=doc['totals']
    pieces=[number(footer.get(k,''),True) for k in ('total','cgst','sgst','igst','adjustment')]
    evidence=details.get('gross_subtotal','')
    if number(evidence)!=gross:
        evidence=gross_evidence(im,table,rows)
    # An incomplete page must not replace a longer reading or one with extra fields.
    if len(doc['rows'])>len(rows) or any(k not in local['fields'] and any(
            r['values'][k] for r in doc['rows']) for k in headings.FIELDS):
        return False
    if all(x is not None for x in pieces):
        other=number(footer.get('other') or '0',True)
        if other is None or abs(net+sum(pieces[1:])+other-pieces[0])>1:
            return False
    elif not evidence:
        return False

    # No positional joins. A missing item must never shift another batch.
    # Preserve conflicts for review even when financial checks pass.
    cloud=doc['rows']
    def ident(v):
        return (normalized('name',v['name']),normalized('pack',v['pack']))
    def similar(a,b):
        return len(a)==len(b) and sum(x!=y for x,y in zip(a,b))==1 and all(
            x==y or {x,y} <= set('0OD') for x,y in zip(a,b))
    names=[ident(r['values']) for r in rows]
    remote=[ident(r['values']) for r in cloud]
    matched=0
    for i,row in enumerate(rows):
        v=row['values']
        key=names[i]
        candidates=[j for j,other in enumerate(remote) if other==key]
        exact=[j for j in candidates if cloud[j]['values']['batch']==v['batch']]
        if len(exact)==1 and sum(x['values']['batch']==v['batch'] for x in rows)==1:
            j=exact[0]
        elif len(candidates)==1 and names.count(key)==1:
            j=candidates[0]
        else:
            row['confidence']['batch']=0
            continue
        other=cloud[j]
        matched+=1
        row['uncertain_fields']=sorted(set(row.get('uncertain_fields',[]))
                                       | set(other.get('uncertain_fields',[])))
        row['cloud_original']=other['original']
        if similar(v['batch'],other['values']['batch']):
            # Keep both readings and highlight the disagreement. Never infer digits.
            row.setdefault('alternates',{})['batch']=v['batch']
            v['batch']=other['values']['batch']
            row['confidence']['batch']=0
        for field in ('batch','pack','exp','rack','manufacturer','mrp','gst','sale_rate'):
            raw=other['values'][field]
            if raw and normalized(field,raw)!=normalized(field,v[field]):
                row.setdefault('alternates',{}).setdefault(field,raw)
    if evidence:
        if details.get('gross_subtotal') and number(details['gross_subtotal'])!=gross:
            details['first_subtotal']=details['gross_subtotal']
        details['gross_subtotal']=evidence
    doc.update(local)
    doc.update(method='GPT-6.1 Terra + local cell OCR',
               comparison=dict(status='cells',matched=matched,total=len(cloud),localRows=len(rows)))
    return True


def recheck(raw, saved):
    """Read the source photo with local OCR and use saved original readings as cross-checks."""
    import base64, io, json, time
    from . import cloud, pharmabytes, dates
    start=time.monotonic()
    if not vision.engine():
        raise ValueError('Recheck needs Tesseract 5 with English. Run Setup.cmd, install Tesseract and restart BillFlow.')
    data=pharmabytes.from_review(saved)
    head=data['meta']
    if len(data['rows'])>500:
        raise ValueError('Choose the matching single-invoice review.')
    originals=[]
    for item in data['rows']:
        v=item['values']
        try:
            original=cloud.checked(json.loads(v['original_cells']),headings.FIELDS)
        except (ValueError,TypeError,KeyError,RecursionError):
            raise ValueError('Choose an original BillFlow cloud review containing the saved OCR cells.') from None
        for k,value in original.items():
            if k=='exp':
                try:
                    value=dates.expiry_month(value)
                except ValueError:
                    pass
            if value!=v.get(k,'') or v.get('pharmabytes_t20') or v.get('pharmabytes_t15')=='1':
                raise ValueError('This review contains edits. Recheck uses the original unedited review so your work stays intact.')
        originals.append(dict(original=original,values=original.copy()))
    im=vision.read_image(raw)
    table=locate(im)
    if not table:
        raise ValueError('No complete ruled table found. Use the upright original photo.')
    meta,details=top_fields(im,table)
    def compact(s):
        return ' '.join(s.upper().split())
    if (not meta['invoice'] or compact(head['invoice'])!=compact(meta['invoice'])
        or not meta['company'] or compact(head['company'])!=compact(meta['company'])
        or not dates.parse_bill(details['bill_date'])
        or dates.parse_bill(details['bill_date'])!=dates.parse_bill(head.get('bill_date',''))):
        raise ValueError('Could not match the invoice number, supplier and bill date. Check the photo and saved review.')
    if (dates.parse_bill(details.get('purchase_date','')) and dates.parse_bill(head.get('purchase_date',''))
        and dates.parse_bill(details['purchase_date'])!=dates.parse_bill(head['purchase_date'])):
        raise ValueError('Purchase dates disagree. Check the selected review and photo.')
    doc=dict(meta={k:head[k] for k in ('company','invoice','month')}, details=details,
             totals=data['totals'],rows=originals)
    for k in ('bill_date','purchase_date','supplier_code','purchase_number'):
        if head.get(k):
            doc['details'][k]=head[k]
    doc['details']['photo_lines']=table.count
    cells=read(im,table)
    if not reconcile(doc,im,table,cells):
        raise ValueError('Could not independently verify all rows and totals. No changes made. Review the original photo.')
    stream=io.BytesIO()
    im.save(stream,format='JPEG',quality=94)
    doc.update(page=base64.b64encode(stream.getvalue()).decode('ascii'),turn=0,angle=0,
               elapsed=round(time.monotonic()-start,2),method='Saved scan + local cell OCR',cloud=False)
    return doc
