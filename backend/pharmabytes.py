"""Unverified 34-position purchase drafts. The source review remains authoritative."""
import csv
import io
import re
from .dates import expiry_month, parse_bill, pharmabytes_expiry
from decimal import Decimal as D, localcontext
from .money import number, cash, FOOTER
from .reference import ZEROS, PLACES, MARKERS, load
from . import schemes, linecheck

def hsn_text(raw):
    """Preserve leading zeroes and any printed suffix. Never invent a tax rate."""
    text = (raw or '').strip()
    suffix = re.fullmatch(r'([0-9]{8})\s*([0-9]{1,2})\s*%',text)
    return f'{suffix[1]}{suffix[2]:>3}%' if suffix else text


def record(kind, values):
    r=['']*34
    r[0]=kind
    for pos in ZEROS[kind]:
        r[pos-1]='0'
    for pos,v in {**MARKERS[kind],**values}.items():
        if v is None:continue
        if isinstance(v,D):
            n=PLACES[kind].get(pos,2)
            raw=format(v,f'.{n}f')
            if D(raw)!=v:raise ValueError(f'{kind}{pos} exceeds {n} decimal places. Review before export.')
            if '.' in raw:raw=raw.rstrip('0').rstrip('.')
            if not v:raw='0'
        else:
            raw=str(v).strip()
            if raw.startswith(('=','+','-','@')) or any(ord(c)<32 for c in raw):
                raise ValueError(f'Check unsafe text at {kind}{pos}.')
        r[pos-1]=raw
    return r

def from_review(payload):
    try:
        reader=csv.DictReader(io.StringIO(payload.decode('utf-8-sig'),newline=''),strict=True)
        rows=list(reader)
    except (UnicodeError,csv.Error) as exc:raise ValueError('Select a UTF-8 BillFlow review CSV.') from exc
    required={'company','invoice','month','name','qty','rate','status','batch'}
    if not rows or not required.issubset(reader.fieldnames) or len(set(reader.fieldnames))!=len(reader.fieldnames):
        raise ValueError('Select an exported BillFlow review CSV.')
    first=rows[0]
    keys=['company','invoice','month','bill_date','purchase_date',*['bill_'+k for k in FOOTER]]
    for row in rows:
        if None in row or None in row.values() or row['status']!='REVIEW ONLY' or any(row.get(k)!=first.get(k) for k in keys):
            raise ValueError('Choose one invoice with matching header and footer data.')
    return dict(meta=first,details=first,rows=[
                    dict(values=r,master_selection=r.get('master_code',''),
                         uncertain_fields=[key for key in r.get('ocr_uncertain_fields','').split('|') if key])
                    for r in rows],
                totals={k:first.get('bill_'+k,'').removeprefix("'") for k in FOOTER})

def has_item_values(line):
    return any(value is not None and str(value).strip()
               for value in line['values'].values())

def draft(doc, scheme_test=False, master=None, supplier_codes=None, near_expiry_months=6):
    if type(near_expiry_months) is not int or not 0<=near_expiry_months<=36:
        raise ValueError('Near-expiry warning window must be from 0 to 36 months.')
    with localcontext() as ctx:
        ctx.prec=56
        return build(doc,scheme_test,master,supplier_codes,near_expiry_months)

def build(doc,scheme_test=False,master=None,supplier_codes=None,near_expiry_months=6):
    rows=[line for line in doc['rows'] if has_item_values(line)]
    doc={**doc,'rows':rows}
    notes=[]
    def warn(message):
        if message not in notes:notes.append(message)
    meta=doc['meta']
    if not 1<=len(rows)<=500:raise ValueError('Choose an invoice with 1 to 500 items.')
    if not all(meta.get(k,'').strip() for k in ('invoice','company')):
        raise ValueError('Enter supplier and invoice number first.')
    parsed = parse_bill(doc.get('details',{}).get('bill_date'))
    if not parsed:
        raise ValueError('Enter the full printed bill date (DD/MM/YYYY). A purchase date or month alone cannot be used.')
    if meta.get('month','').strip() and parsed.strftime('%m-%Y') != meta['month'].strip():
        raise ValueError('Bill date and invoice month disagree. Check the printed bill date before export.')
    purchase = parse_bill(doc['details'].get('purchase_date'))
    if not purchase:
        raise ValueError('Enter the purchase date (DD-MM-YYYY). BillFlow cannot infer a day or substitute the bill date.')
    purchase_month=purchase.year*12+purchase.month
    date = purchase.strftime('%d-%m-%Y')
    out=[record('H',{3:meta['invoice'],4:date})]
    foot=doc.get('totals',{})
    def num(src,k,default='',signed=False):
        s=src.get(k,'').strip().removesuffix('%').strip() or default
        if not s:return None
        value=number(s,signed)
        if value is None:raise ValueError(f'Check the number in {k}.')
        return value
    ca,sa,ia=[num(foot,k) for k in ('cgst','sgst','igst')]
    adj=num(foot,'adjustment',signed=True)
    total=num(foot,'total')
    interstate=bool(ia)
    gross=net=D(0)
    conflicts=[]
    split_total=rounded_total=D(0)
    split=False
    # The reference allows T15 to be zero or the rate and T20 to differ
    # from file order. Use only explicit overrides for these unlabelled fields.
    positions=set()
    test_lines=[]
    if schemes.requires_test(doc) and not scheme_test:
        raise ValueError('Confirm the scheme/free quantity test export first.')
    for idx,line in enumerate(rows,1):
        uncertain=line.get('uncertain_fields') or []
        if uncertain:
            fields=', '.join(uncertain) if isinstance(uncertain,list) else 'one or more fields'
            raise ValueError(f'Confirm visually uncertain OCR fields on line {idx} ({fields}) before PharmaBytes export.')
        v=line['values']
        if not v.get('name','').strip():raise ValueError(f'Enter the product on line {idx}.')
        free=num(v,'free_qty','0')
        active_scheme=schemes.fields(v)
        q,r=num(v,'qty'),num(v,'rate')
        if not q or not r:raise ValueError(f'Check quantity and rate on line {idx}.')
        if not v.get('discount','').strip():warn('Blank discounts were treated as zero.')
        pct=num(v,'discount','0')
        if pct>100:raise ValueError(f'Check discount on line {idx}.')
        subtotal=q*r
        taxable=cash(subtotal*(100-pct)/100)
        if active_scheme:
            regular_taxable=taxable
            pct,taxable=schemes.combined(v,subtotal,pct,idx)
            warn(f'Line {idx}: T23/T24 combine the deduction using the confirmed printed taxable amount. All original scheme fields remain in Review CSV.')
            if taxable>regular_taxable:
                warn(f'Line {idx}: printed taxable exceeds the ordinary discounted value. Confirm the supplier pricing basis.')
            if pct!=pct.quantize(D('.01')):
                warn(f'Line {idx}: six-place combined percentage. PharmaBytes may round it; test the import.')
        if free:
            # Proposed test-only T22 mapping from prior layout work. No
            # original example demonstrates a nonzero value in this field.
            if free!=free.quantize(D('.001')):
                raise ValueError(f'Line {idx}: free quantity exceeds three decimal places.')
            printed=num(v,'printed')
            if printed!=taxable:
                raise ValueError(f'Line {idx}: confirm Free is separate from billed Qty and enter the matching printed taxable amount.')
            warn(f'Line {idx}: free units kept in provisional T22. Verify stock quantity in a test import.')
        if active_scheme or free:test_lines.append(idx)
        if idx==1:first=pct
        discount=cash(subtotal)-taxable
        gross+=subtotal
        net+=taxable
        shown=num(v,'printed')
        if shown not in (None,taxable):
            if abs(shown-taxable)>D('.01'):
                conflicts.append(str(idx))
            warn('A printed line amount differs from the discounted calculation. T28 uses the calculation.')
        a,b,i,g=[num(v,k) for k in ('cgst','sgst','igst','gst')]
        if i or ia:
            interstate=True
            a=b=None
        elif a is None and b is None and g is not None and ca and ca==sa and ia==0:
            a=b=g/2
            split=True
        if split_total is not None and a is not None and b is not None and a==b:
            split_total+=taxable*a/100
            rounded_total+=cash(taxable*a/100)
        else:split_total=None
        if num(v,'sale_rate') not in (None,r):warn('Sale rate differs. T14 and T34 use purchase rate only.')
        try:
            expiry_month_value=expiry_month(v.get('exp'))
        except ValueError:
            raise ValueError(f'Check expiry on line {idx}. Use MM-YY.') from None
        expiry=''
        if expiry_month_value:
            expiry_mm,expiry_yy=map(int,expiry_month_value.split('-'))
            expiry_index=(2000+expiry_yy)*12+expiry_mm
            month_difference=expiry_index-purchase_month
            if month_difference<0:
                raise ValueError(f'Expiry on line {idx} is before the purchase month. Do not export expired stock.')
            expiry=pharmabytes_expiry(expiry_month_value)
            if month_difference<=near_expiry_months:
                warn(f'Line {idx}: expires within {near_expiry_months} months of the purchase month.')
        if not expiry:warn('Missing expiry dates remain blank. Check the original bill.')
        if supplier_codes is None:
            code=v.get('item_code','')
        elif supplier_codes:
            code=v.get('item_code','')
            if not code:
                raise ValueError(f'Enter the supplier item code on line {idx}, or connect a product master.')
        else:
            match=master.suggest(v,line.get('master_selection','')) if master else {'match':'no master'}
            if match.get('match') not in ('suggestion','selected') or not match.get('master_code'):
                raise ValueError(f'Select a confirmed product from the master on line {idx} before PharmaBytes export.')
            code=match['master_code']
        if not code or not v.get('hsn'):warn('Missing item codes or HSNs stay blank. Master suggestions are excluded.')
        if not all(v.get(k) for k in ('batch','exp','pack','manufacturer','mrp')):warn('Some item details are blank.')
        repeat=line.get('repeat_rate','') or v.get('pharmabytes_t15','') or '0'
        order=line.get('source_order','') or v.get('pharmabytes_t20','') or str(idx)
        if repeat not in ('0','1'):
            raise ValueError(f'Check T15 on line {idx}.')
        if not re.fullmatch('[1-9][0-9]{0,2}',order) or int(order)>len(rows) or int(order) in positions:
            raise ValueError('T20 must use each line number once. Check the source order overrides.')
        positions.add(int(order))
        out.append(record('T',{4:code,5:code,6:v['name'],7:v.get('pack'),8:v.get('manufacturer'),
            9:v.get('batch'),10:expiry,14:r,15:r if repeat=='1' else D(0),17:num(v,'mrp'),20:D(order),21:q,22:free,
            23:pct,24:discount,27:hsn_text(v.get('hsn')),28:taxable,29:a,30:b,34:r}))
    if conflicts:
        raise ValueError('Check quantity, rate, discount and printed amount on lines '+', '.join(conflicts[:12])+'. The draft would replace the printed amount.')
    if None not in (total,adj,ca,sa,ia):
        gap=cash(net+ca+sa+ia+adj+(num(foot,'other',signed=True) or D(0))-total)
        if abs(gap)>D('1.00'):
            raise ValueError(f'Items and taxes differ from the invoice by INR {gap:+.2f}. Check missing batches, totals and charges before export.')
    notes[:0] = list(linecheck.warnings(doc, cash(gross)))
    if split:
        if split_total is None or ca not in (cash(split_total),rounded_total):
            raise ValueError('The proposed tax split disagrees with the footer. Enter component rates.')
        warn('Equal GST halves inferred from matching CGST and SGST totals.')
    if interstate:
        warn('IGST position unknown. Tax fields 29 and 30 are blank. The shown total includes tax.')
        ca=sa=None
        for row in out[1:]:row[28]=row[29]=''
    elif any(not row[28] or not row[29] for row in out[1:]):warn('Unconfirmed line tax rates remain blank.')
    if num(foot,'other',signed=True):warn('Other charges have no verified position.')
    if num(foot,'tds'):warn('F24 uses the bill total before TDS. Payable and TDS are excluded.')
    if None in (total,adj,ca,sa) and not interstate:warn('Check missing footer amounts.')
    if None not in (total,adj,ca,sa):
        gap=cash(net+ca+sa+adj+(num(foot,'other',signed=True) or D(0))-total)
        if gap:warn(f'Calculated less shown total is INR {gap:+.2f}. F24 keeps the shown total.')
    if test_lines:
        if interstate or None in (total,adj,ca,sa) or ia is None:
            warn('Scheme/free test draft has incomplete or interstate tax details. Confirm all tax fields before any import.')
        elif not interstate:
            for pos,shown in ((28,ca),(29,sa)):
                if any(not row[pos] for row in out[1:]):
                    warn('Scheme/free test draft has missing component rates. Verify tax before import.')
                    break
                tax=[D(row[27])*D(row[pos])/100 for row in out[1:]]
                if shown not in (cash(sum(tax,D(0))),sum((cash(t) for t in tax),D(0))):
                    warn('Scheme/free test draft tax differs from the printed footer. Verify before import.')
        if num(foot,'other',signed=True):
            warn('Other charges have no confirmed import field for this test draft.')
    out.append(record('F',{2:cash(gross),21:first,23:adj,24:total,29:ca,30:sa}))
    stream=io.StringIO(newline='')
    csv.writer(stream,delimiter=',',quoting=csv.QUOTE_MINIMAL,lineterminator='\r\n').writerows(out)
    data=stream.getvalue()
    assert load(data.encode())==out
    if supplier_codes:warn('Supplier invoice item codes are used for PharmaBytes T4/T5.')
    return dict(csv=data,purchaseDate=date,supplier=meta['company'],invoice=meta['invoice'],
                warnings=notes,items=len(rows),schemeTest=bool(test_lines))
