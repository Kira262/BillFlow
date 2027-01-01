"""Read-only check of the observed 34-position H/T/F layout. No posting or field synthesis."""
import csv
import io
import re
from datetime import datetime
from decimal import Decimal as D, localcontext
from .money import cash, number

# All positions in the report and format notes are one-based.
MEANINGS = {
    'H': {1:'Header', 2:'Header marker 1', 3:'Invoice number', 4:'Header date (purchase in BillFlow drafts)', 8:'Observed flag 1'},
    'T': {1:'Item', 4:'Code A · role unknown', 5:'Code B · role unknown', 6:'Item name',
          7:'Pack', 8:'Manufacturer', 9:'Batch', 10:'Expiry date', 14:'Invoice rate',
          15:'Zero or rate · role unknown', 17:'MRP', 20:'Number · role unknown',
          21:'Billed quantity', 22:'Free quantity · provisional test mapping', 23:'Discount %', 24:'Discount amount',
          27:'HSN text', 28:'Taxable amount', 29:'Tax rate A', 30:'Tax rate B', 34:'Repeated rate'},
    'F': {1:'Footer', 2:'Gross', 21:'Number · role unknown', 23:'Adjustment', 24:'Total',
          29:'Tax amount A', 30:'Tax amount B'}
}
ZEROS={'H':(16,20,28,29,30,31,32,33,34),'T':(11,12,13,16,18,19,25,26,31,32,33),
       'F':(8,12,13,14,15,20,22,28,31,32,33,34)}
MARKERS={'H':{2:'1',8:'1'},'T':{},'F':{}}
PLACES={'T':{13:3,14:3,15:3,17:3,20:6,21:3,22:3,23:6,24:2,28:2,29:2,30:2,34:6},
        'F':{2:2,8:2,13:2,15:2,21:6,22:2,23:2,24:2,29:2,30:2},'H':{}}

def meanings(kind):
    return [MEANINGS[kind].get(i, 'Observed zero · role unknown' if i in ZEROS[kind]
            else 'Observed blank · role unknown') for i in range(1,35)]

def load(payload):
    try:
        raw=payload.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise ValueError('Choose a UTF-8 or ASCII CSV.') from exc
    if '\x00' in raw:raise ValueError('Unexpected binary data in CSV.')
    records=[]
    try:
        for i,row in enumerate(csv.reader(io.StringIO(raw,newline=''),strict=True),1):
            if i>502:raise ValueError('Check one invoice of up to 500 items at a time.')
            if len(row)!=34:raise ValueError(f'Record {i} has {len(row)} fields. Expected 34.')
            if any(len(v)>2000 for v in row):raise ValueError(f'Record {i} contains an oversized field.')
            records.append(row)
    except csv.Error as exc:
        raise ValueError(f'Invalid CSV quoting near record {len(records)+1}.') from exc
    if not re.fullmatch('HT+F',''.join(r[0] if len(r[0])==1 else '?' for r in records)):
        raise ValueError('Expected one H record, one or more T records and one F record, in order.')
    return records

def inspect(payload):
    records=load(payload)
    warnings=[]
    errors=[]
    def parse(r,idx,position):
        v=number(r[position-1],signed=r[0]=='F' and position==23)
        if v is None:raise ValueError(f'Record {idx} · {r[0]}{position} needs a valid amount.')
        return v
    def date(value,idx,field):
        if field=='T10' and re.fullmatch(r'(?:0[1-9]|1[0-2])-\d\d',value):
            return
        try:
            fmt='%d-%m-%Y' if '-' in value else '%d/%m/%Y'
            d=datetime.strptime(value,fmt)
            if d.strftime(fmt)!=value:raise ValueError()
            if field=='T10' and d.day!=1:warnings.append(f'Record {idx} · expiry day differs from the reference.')
        except ValueError:
            expected='01-MM-YYYY or a valid legacy expiry' if field=='T10' else 'DD-MM-YYYY or DD/MM/YYYY'
            errors.append(f'Record {idx} · {field} requires {expected}.')
    for idx,r in enumerate(records,1):
        kind=r[0]
        unusual=[]
        for pos,v in enumerate(r,1):
            if kind=='H' and pos==2 and v=='1.0':continue  # Earlier reference.
            if pos in MARKERS[kind] and v!=MARKERS[kind][pos]:unusual.append(pos)
            if pos in ZEROS[kind] and number(v)!=0:unusual.append(pos)
            if pos not in MEANINGS[kind] and pos not in ZEROS[kind] and v!='':unusual.append(pos)
        if unusual:warnings.append(f'Record {idx} · unexpected marker, blank or zero at '+', '.join(kind+str(p) for p in unusual)+'.')
        # Accept compact numbers and earlier fixed-scale files including .xx adjustments.
        places=[kind+str(p) for p,n in PLACES[kind].items()
                if not re.fullmatch(r'[+-]?(?:\d+|\d*\.\d{1,'+str(n)+'})',r[p-1])]
        if places:warnings.append(f'Record {idx} · decimal formatting differs at '+', '.join(places)+'.')
    h,*items,f=records
    date(h[3],1,'H4')
    for idx,r in enumerate(items,2):date(r[9],idx,'T10')
    if not h[2].strip():errors.append('H3 is missing the invoice number.')
    missing_numbers=[f'{r[0]}{pos}' for r in [*items,f] for pos in
                     ((14,21,23,24,28,29,30,34) if r[0]=='T' else (2,23,24,29,30)) if not r[pos-1].strip()]
    if missing_numbers and set(missing_numbers).issubset({'T29','T30','F29','F30','F23','F24'}):
        errors.append('Incomplete draft. Arithmetic skipped because these fields are blank: '+', '.join(sorted(set(missing_numbers))))
        return dict(invoice=h[2],date=h[3],items=len(items),amounts={},errors=errors,warnings=warnings,
                    records=records,labels={kind:meanings(kind) for kind in MEANINGS})
    with localcontext() as ctx:
        ctx.prec=56
        gross=qty=discount=taxable=D(0)
        tax=[D(0),D(0)]
        by_line=[D(0),D(0)]
        seen=set()
        for idx,r in enumerate(items,2):
            missing=[f'T{p}' for p in (4,5,6,7,8,9,27) if not r[p-1].strip()]
            if missing:warnings.append(f'Record {idx} · missing '+', '.join(missing)+'.')
            if r[3]!=r[4]:warnings.append(f'Record {idx} · codes differ. Verify their roles.')
            identity=(r[5].strip().casefold(),r[8].strip().casefold())
            if identity in seen:warnings.append(f'Record {idx} · repeated item and batch.')
            seen.add(identity)
            rate,units,pct,disc,net,a,b,repeat=[parse(r,idx,p) for p in (14,21,23,24,28,29,30,34)]
            if not units or not rate or max(pct,a,b)>100:errors.append(f'Record {idx} · check quantity, rate or percentages.')
            if rate!=repeat:warnings.append(f'Record {idx} · T14 and T34 differ.')
            if number(r[14]) not in (0,rate):warnings.append(f'Record {idx} · T15 differs from the two observed patterns.')
            if number(r[21]) is None:errors.append(f'Record {idx} · T22 must be a nonnegative quantity.')
            elif number(r[21]):warnings.append(f'Record {idx} · T22 is unverified. Confirm free units in test import.')
            if pct!=pct.quantize(D('.01')):warnings.append(f'Record {idx} · higher precision discount. Verify importer rounding.')
            match=re.search(r'(\d+(?:\.\d+)?)\s*%\s*$',r[26])
            if match and D(match[1])!=a+b:
                warnings.append(f'Record {idx} · HSN suffix {match[1]}% differs from numeric rates totalling {a+b}%.')
            line=rate*units
            if cash(line*pct/100)!=disc:errors.append(f'Record {idx} · discount differs from quantity × rate × discount %.')
            if cash(line-disc)!=net:errors.append(f'Record {idx} · taxable amount differs from gross less discount.')
            gross+=line
            qty+=units
            taxable+=net
            discount+=disc
            for j,t in enumerate((a,b)):
                tax[j]+=net*t/100
                by_line[j]+=cash(net*t/100)
        last=len(records)
        shown,adj,total,tax_a,tax_b=[parse(f,last,p) for p in (2,23,24,29,30)]
        if cash(gross)!=shown:errors.append('F2 differs from the sum of quantity × rate.')
        for j,v in enumerate((tax_a,tax_b)):
            if v not in (cash(tax[j]),by_line[j]):
                errors.append(f'F{29+j} differs from both line and invoice rounding.')
        calculated=cash(taxable+tax_a+tax_b+adj)
        if calculated!=total:errors.append('F24 differs from taxable + both taxes + adjustment.')
        amounts=dict(units=format(qty.normalize(),'f'),gross=str(cash(gross)),discount=str(discount),
                     taxable=str(taxable),tax_a=str(tax_a),tax_b=str(tax_b),adjustment=str(adj),
                     total=str(total),difference=str(calculated-total))
    return dict(invoice=h[2],date=h[3],items=len(items),amounts=amounts,errors=errors,warnings=warnings,
                records=records,labels={kind:meanings(kind) for kind in MEANINGS})
