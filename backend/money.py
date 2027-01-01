"""Reconcile reviewed purchase amounts without assuming the tax split or a scheme formula."""
import re
from decimal import Decimal as D, ROUND_HALF_UP, localcontext

ZERO=D('0')
CENT=D('.01')
FOOTER={'cgst':'CGST amount','sgst':'SGST amount','igst':'IGST amount','adjustment':'Round off',
        'other':'Other net charges (+/−)','total':'Shown total','tds':'TDS amount','payable':'Shown payable'}
def cash(value):
    return value.quantize(CENT,rounding=ROUND_HALF_UP)

def number(s,signed=False):
    if not isinstance(s,str):return None
    v=s.strip()
    if signed:v=v.removeprefix('+')
    prefix=r'-?' if signed else ''
    if len(v)>16 or not re.fullmatch(prefix+r'(?:(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3})(?:\.[0-9]+)?|\.[0-9]+)',v):return None
    return D(v.replace(',',''))

def compute(rows,values):
    with localcontext() as ctx:
        ctx.prec=50
        return _compute(rows,values)

def _compute(rows,values):
    result={}
    warnings=[]
    gross=net=units=ZERO
    missing_discount=False
    if not rows:return dict(amounts={},warnings=['Add an item to check totals.'])
    calculated={k:ZERO for k in ('cgst','sgst','igst')}
    for i,line in enumerate(rows,1):
        v=line['values']
        qty=number(v['qty'])
        rate=number(v['rate'])
        disc=number(v['discount'].strip().removesuffix('%') or '0')
        if not v['discount'].strip():missing_discount=True
        if qty is None or qty<=0 or rate is None or rate<=0 or disc is None or disc>100:
            return dict(amounts={},warnings=[f'Line {i} needs a valid quantity, purchase rate and discount.'])
        from . import schemes
        units+=qty
        line_gross=qty*rate
        try:
            taxable=schemes.taxable_amount(v,line_gross,disc,i)
        except ValueError as exc:
            return dict(amounts={},warnings=[str(exc)])
        if schemes.fields(v):
            warnings.append(f'Line {i}: estimated total uses the printed taxable amount including schemes and discounts. Verify that it excludes GST.')
        if number(v.get('free_qty','')):warnings.append(f'Line {i}: free units are excluded from billed gross. Verify billed and free quantities.')
        gross+=line_gross
        net+=taxable
        for k in calculated:
            percent=number(v[k].strip().removesuffix('%'))
            if percent is None or percent>100:calculated[k]=None
            elif calculated[k] is not None:calculated[k]+=cash(taxable*percent/100)
    gross=cash(gross)
    if missing_discount:warnings.append('Blank discounts counted as zero for this estimate.')
    result.update(units=format(units,'f'),gross=str(gross),discount=str(gross-net),taxable=str(net))
    footer={}
    for k,label in FOOTER.items():
        s=values.get(k,'').strip()
        if not s:continue
        v=number(s,k in ('other','adjustment'))
        if v is None:
            return dict(amounts=result,warnings=warnings+[f'Check {label}.'])
        footer[k]=v
    for k,tax in calculated.items():
        if tax is not None and k in footer and tax!=footer[k]:
            warnings.append(f'{k.upper()} at line rates gives {tax:.2f}. Footer shows {footer[k]:.2f}.')
    missing=[FOOTER[k] for k in ('cgst','sgst','igst','adjustment','total') if k not in footer]
    if missing:
        warnings.append('Enter '+', '.join(missing)+'. Use 0 only for confirmed zero amounts.')
    else:
        total=cash(net+sum(footer[k] for k in ('cgst','sgst','igst','adjustment'))+footer.get('other',ZERO))
        gap=cash(total-footer['total'])
        result.update(total=str(total),difference=str(gap))
        if gap:warnings.append(f'Calculated less shown total is ₹{gap:+.2f}. Check the source.')
        if 'tds' in footer:
            payable=cash(total-footer['tds'])
            result['payable']=str(payable)
            if 'payable' in footer and payable!=footer['payable']:warnings.append('Payable differs after deducting TDS.')
        elif 'payable' in footer:warnings.append('Enter TDS to compare payable.')
    return dict(amounts=result,warnings=warnings)
