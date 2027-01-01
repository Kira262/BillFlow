"""Explicit test-draft policy for adjustments without a verified import slot."""
from decimal import Decimal as D, ROUND_HALF_UP
from .money import cash, number

MONEY_FIELDS=('scheme','scheme_amount','scd')


def raw(v,k):
    return (v.get(k,'') or '').strip()


def fields(v):
    # Non-numeric text also needs review, so never mistake it for a zero.
    return [k for k in MONEY_FIELDS if raw(v,k) and number(raw(v,k).removesuffix('%').strip())!=0]


def requires_test(doc):
    return any(fields(line['values']) or
               (raw(line['values'],'free_qty') and number(raw(line['values'],'free_qty'))!=0)
               for line in doc['rows'])


def taxable_amount(v,gross,pct,idx):
    """Use the observed net amount for a reviewed scheme line.

    Sch, Sch Amt and ScD may describe the same deduction or several
    adjustments. Their relationship is supplier-specific. A confirmed
    before-GST taxable amount is the basis of the combined test export.
    No source field is cleared, added to another, or treated as free units.
    """
    if not fields(v):
        return cash(gross*(100-pct)/100)
    printed=number(raw(v,'printed'))
    if printed is None:
        raise ValueError(f'Line {idx}: enter the printed taxable amount after discounts and schemes, before GST.')
    if gross<=0 or printed>cash(gross) or cash(printed)!=printed:
        raise ValueError(f'Line {idx}: printed taxable must be a nonnegative paise amount no greater than billed gross. Check its meaning against the bill.')
    return cash(printed)


def combined(v,gross,pct,idx):
    """Represent the observed deduction using T23/T24 without double counting."""
    printed=taxable_amount(v,gross,pct,idx)
    if not fields(v):
        return pct,printed
    deduction=cash(gross)-printed
    if cash(gross-deduction)!=printed:
        raise ValueError(f'Line {idx}: billed gross and taxable cannot be represented at paise precision.')
    exact=deduction*100/gross
    # Prefer the reference's compact percentages. Also try the adjacent
    # precision steps so half-paise rounding does not cause a false refusal.
    for places in (2,6):
        step=D(1).scaleb(-places)
        rounded=exact.quantize(step,rounding=ROUND_HALF_UP)
        for p in (rounded,rounded-step,rounded+step):
            if (0<=p<=100 and cash(gross*p/100)==deduction
                    and cash(gross*(100-p)/100)==printed):
                return p,printed
    raise ValueError(f'Line {idx}: the combined deduction cannot reproduce the printed taxable amount at six decimal places.')
