"""Non-destructive checks for one invoice. Never infer missing codes, prices or tax."""
import csv,io,re,json
from decimal import Decimal
from .extract import FIELDS
from .crosscheck import reconciles
from . import packs, linecheck

from .money import number, compute, FOOTER
from .dates import month_of, expiry_month, parse_bill

def check(rows,master,purchase_date=None,near_expiry_months=6):
    if type(near_expiry_months) is not int or not 0<=near_expiry_months<=36:
        raise ValueError('Near-expiry warning window must be from 0 to 36 months.')
    purchase=parse_bill(purchase_date or '')
    if not isinstance(rows,list) or len(rows)>500:raise ValueError('Review up to 500 rows per page.')
    keys={}
    for i,line in enumerate(rows):
        row=line['values']
        if set(row)!=set(FIELDS) or any(not isinstance(s,str) or len(s)>1000 for s in row.values()):
            raise ValueError('Check the item fields.')
        name,batch=(row[k].upper().strip() for k in ('name','batch'))
        if name and batch:keys.setdefault((name,batch),[]).append(i)
    duplicates={i for group in keys.values() if len(group)>1 for i in group}
    result=[]
    for i,line in enumerate(rows):
        row={k:v.strip() for k,v in line['values'].items()}
        warning={}
        def flag(k,message):
            warning.setdefault(k,[]).append(message)
        for k in ('name','pack','batch','exp','qty','rate','printed','gst','hsn'):
            if k=='gst' and any(row[f] for f in ('cgst','sgst','igst')):continue
            if not row[k]:flag(k,'Check if printed')
        for k,c in line.get('confidence',{}).items():
            if k in FIELDS and row[k] and c<70:flag(k,'Low OCR confidence')
        for k in line.get('uncertain_fields',[]):
            if k in FIELDS:flag(k,'Cloud model marked this field visually uncertain')
        for k in line.get('alternates',{}):
            if k in FIELDS:
                resolves=(k in ('qty','rate','discount','printed') and not reconciles(row)
                          and reconciles({**row,k:line['alternates'][k]}))
                flag(k,'Alternate matches line arithmetic' if resolves else 'OCR readings disagree')
        if packs.mismatch(row):
            flag('pack','Tablet or capsule pack on gum paint. Verify the volume against the photo.')
        fix=line.get('pack_correction')
        if fix and row['pack']==fix.get('after') and row['name']==fix.get('name'):
            flag('pack','Confirmed pack rule applied. Verify against the photo.')
        if i in duplicates:flag('batch','Repeated product and batch')
        if row['rpl'] and row['rpl'].lower() not in ('checked','unchecked','yes','no','0','1'):flag('rpl','Verify checkbox on the source')
        if row['item_code'] and row['item_code']==row['hsn']:flag('item_code','Same as HSN')
        if row['hsn'] and not re.fullmatch(r'(?:[0-9]{4}|[0-9]{6}|[0-9]{8})',row['hsn']):flag('hsn','Check digits against source')
        if row['exp'] and not re.fullmatch(r'(?:0[1-9]|1[012])-[0-9]{2}',row['exp']):flag('exp','Use MM-YY')
        if row['exp'] and purchase:
            try:
                expiry=expiry_month(row['exp'])
                mm,yy=map(int,expiry.split('-'))
                difference=(2000+yy-purchase.year)*12+mm-purchase.month
                if difference<0:flag('exp','Expiry month is before the purchase month')
                elif difference<=near_expiry_months:
                    flag('exp',f'Expires within {near_expiry_months} months of the purchase month')
            except ValueError:pass
        vals={}
        for k in ('qty','free_qty','rate','sale_rate','old_mrp','mrp','discount','scheme','scheme_amount','scd','gst','cgst','sgst','igst','printed'):
            raw=row[k]
            if k in ('discount','gst','cgst','sgst','igst','scheme','scd'):raw=raw.removesuffix('%').strip()
            v=number(raw)
            vals[k]=v
            if row[k] and v is None and k!='scheme':flag(k,'Check number')
            elif v is not None:
                if k in ('qty','rate') and v<=0:flag(k,'Expected positive value')
                if k in ('discount','gst','cgst','sgst','igst') and v>100:flag(k,'Check percentage')
        local=(vals['cgst'] or 0)+(vals['sgst'] or 0)
        if local and vals['igst']:flag('igst','Both local and interstate rates are populated')
        if vals['gst'] is not None and all(vals[k] is not None for k in ('cgst','sgst','igst')) and vals['gst']!=local+vals['igst']:
            flag('gst','Combined rate and components disagree')
        if vals['free_qty']:flag('free_qty','Confirm that free units are separate from billed units')
        scheme_fields=[k for k in ('scheme','scheme_amount','scd') if row[k] and vals[k]!=0]
        for k in scheme_fields:flag(k,'Preserve as printed; scheme test uses the confirmed taxable amount')
        if not scheme_fields and all(vals[k] is not None for k in ('qty','rate','printed')) and (not row['discount'] or vals['discount'] is not None) and not (row['scheme'] and vals['scheme'] is None):
            expected=vals['qty']*vals['rate']*(100-(vals['discount'] or 0))/100
            if abs(expected-vals['printed'])>Decimal('0.01'):
                flag('printed',f'Check taxable basis. Qty × rate after discount gives {expected:.2f}')
                for k in ('qty','rate','discount'):flag(k,'Check against line amount')
        match=master.suggest(row,line.get('master_selection',''))
        if match.get('master_issue'):flag('hsn','Master: '+match['master_issue'])
        if match['match'] not in ('no master','suggestion','selected'):
            field={'verify pack':'pack','pack mismatch':'pack','verify batch':'batch',
                   'new batch':'batch','HSN conflict':'hsn','invalid selection':'item_code'}.get(match['match'],'name')
            flag(field,'Master: '+match['match'])
        result.append(dict(warnings=warning,**match))
    linecheck.check_lines(rows, result)
    return result

def safe(v):
    s=str(v)
    if s.startswith('-') and number(s,True) is not None and ',' not in s:return s
    return "'"+s if s.lstrip().startswith(('=','+','-','@')) or s.startswith(('\t','\r','\n')) else s

def assess(doc,master,near_expiry_months=6):
    reports=check(doc['rows'],master,doc.get('details',{}).get('purchase_date'),near_expiry_months)
    result=compute(doc['rows'],doc.get('totals',{}))
    gross = number(result['amounts'].get('gross'))
    result['warnings'][:0] = doc.get('merge_warnings',[])
    result['warnings'][:0] = list(linecheck.warnings(doc, gross))
    raw=doc.get('details',{}).get('bill_date','')
    invoice=doc.get('meta',{}).get('invoice','')
    if doc.get('details',{}).get('invoice_first_read'):
        result['warnings'].append('Two OCR passes differ on invoice letter case. Check against the image.')
    if re.search('[a-z]',invoice) and re.search('[A-Z]',invoice):
        result['warnings'].append('Check the mix of upper and lower case letters in the invoice number.')
    if any(c.get('key') in ('_unknown','_duplicate') for c in doc.get('layout',[])):
        result['warnings'].append('Check unmapped or duplicate columns under Source headings.')
    if not parse_bill(doc.get('details',{}).get('purchase_date')):
        result['warnings'].append('Enter the purchase date (DD-MM-YYYY) before PharmaBytes export.')
    if not month_of(raw):
        result['warnings'].append('Enter the full printed bill date before PharmaBytes export.')
    elif month_of(raw)!=doc.get('meta',{}).get('month',''):
        result['warnings'].append('Check the printed bill date against the invoice month.')
    return dict(reports=reports,balance=result)

def review_csv(doc,master,near_expiry_months=6):
    meta=doc['meta']
    rows=doc['rows']
    if not rows:raise ValueError('Add a product first.')
    if not all(meta.get(k,'').strip() for k in ('company','invoice','month')) or not re.fullmatch(r'(0[1-9]|1[0-2])-[0-9]{4}',meta['month']):
        raise ValueError('Enter supplier, invoice number and month as MM-YYYY.')
    analysis=assess(doc,master,near_expiry_months)
    decisions=analysis['reports']
    balance=analysis['balance']
    details=doc.get('details',{}).copy()
    purchase=parse_bill(details.get('purchase_date'))
    if purchase:details['purchase_date']=purchase.strftime('%d-%m-%Y')
    totals=doc.get('totals',{})
    extra=['bill_date','supplier_code','purchase_number','purchase_date','invoice_first_read']
    amounts=['units','gross','discount','taxable','total','difference','payable']
    output=io.StringIO(newline='')
    writer=csv.writer(output)
    has_overrides=any(r.get('source_order') or r.get('repeat_rate')=='1' for r in rows)
    override_fields=['pharmabytes_t15','pharmabytes_t20'] if has_overrides else []
    uncertainty_fields=['ocr_uncertain_fields'] if any(r.get('uncertain_fields') for r in rows) else []
    writer.writerow(['company','invoice','month',*FIELDS[:14],'master_code','master_hsn','match','review_fields','status',
        *FIELDS[14:],*extra,*['bill_'+k for k in FOOTER],*['calculated_'+k for k in amounts],
        'bill_warnings','source_headings','original_cells','unmapped_cells',*uncertainty_fields,*override_fields])
    for rec,report in zip(rows,decisions):
        values=rec['values'].copy()
        try:values['exp']=expiry_month(values['exp'])
        except ValueError:pass  # Review remains available for unresolved readings.
        writer.writerow([safe(v) for v in [meta['company'],meta['invoice'],meta['month'],
          *(values[k] for k in FIELDS[:14]),report.get('master_code',''),report.get('master_hsn',''),
          report['match'],', '.join(report['warnings']),'REVIEW ONLY',
          *(rec['values'][k] for k in FIELDS[14:]),*(details.get(k,'') for k in extra),
          *(totals.get(k,'') for k in FOOTER),*(balance['amounts'].get(k,'') for k in amounts),
          ' | '.join(balance['warnings']),json.dumps(doc.get('layout',[]),ensure_ascii=False),
          json.dumps(rec.get('original',{}),ensure_ascii=False),json.dumps(rec.get('unmapped',[]),ensure_ascii=False),
          *(['|'.join(sorted(rec.get('uncertain_fields',[])))] if uncertainty_fields else []),
          *([rec.get('repeat_rate','0'),rec.get('source_order','')] if has_overrides else [])]])
    return output.getvalue().encode('utf-8-sig')
