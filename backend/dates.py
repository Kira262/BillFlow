"""Keep transaction dates and product expiry months distinct throughout BillFlow."""
from datetime import date
import re

_MONTHS = {name: i for i, name in enumerate(
    'jan feb mar apr may jun jul aug sep oct nov dec'.split(), 1)}
_MONTH_NAME = '|'.join(_MONTHS)
_NUMERIC = r'(?:[0-9]{4}\s*[-./]\s*[0-9]{1,2}\s*[-./]\s*[0-9]{1,2}|[0-9]{1,2}\s*[-./]\s*[0-9]\s*[0-9]?\s*[-./]\s*(?:[0-9]{4}|[0-9]{2}))'
_NAMED = rf'[0-9]{{1,2}}[\s./-]*(?:{_MONTH_NAME})[\s./-]*(?:[0-9]{{4}}|[0-9]{{2}})'
_DATE = rf'(?:{_NUMERIC}|{_NAMED})(?![0-9])'
_BILL = re.compile(rf'\b(?:bill|inv(?:oice)?|b)\.?\s*(?:date|dt)\b[|. :#=-]*({_DATE})', re.I)
_GENERIC = re.compile(rf'\b(?:date|dt)\b[|. :#=-]*({_DATE})', re.I)
_OTHER = re.compile(r'\b(?:pur(?:chase)?|entry|due|dispatch|payment|order|posting|delivery|expiry|mfg|exp|challan|lr|po|grn)\W*$', re.I)


def parse_bill(raw):
    """Accept day-first dates and unambiguous ISO dates. Never supply a missing day."""
    text = (raw or '').strip().lower()
    try:
        if re.fullmatch(_NUMERIC, text):
            left, month, right = re.split('[-./]', re.sub(r'\s+', '', text))
            year, day = (left, right) if len(left) == 4 else (right, left)
            return date(int(year) + (2000 if len(year) == 2 else 0), int(month), int(day))
        named = re.fullmatch(r'([0-9]{1,2})[\s./-]*([a-z]{3})[\s./-]*([0-9]{4}|[0-9]{2})', text)
        if named and named[2] in _MONTHS:
            year = int(named[3]) + (2000 if len(named[3]) == 2 else 0)
            return date(year, _MONTHS[named[2]], int(named[1]))
    except ValueError:
        pass
    return None


def month_of(raw):
    parsed = parse_bill(raw)
    return parsed.strftime('%m-%Y') if parsed else ''


def expiry_month(raw):
    """Convert recognized expiry readings to MM-YY. Leave missing values blank."""
    text = (raw or '').strip()
    if not text:
        return ''
    m = re.fullmatch(r'(0?[1-9]|1[0-2])\s*[-./]\s*(?:20)?([0-9]{2})', text)
    if m:
        return f'{int(m[1]):02d}-{m[2]}'
    m = re.fullmatch(r'20([0-9]{2})[-/](0?[1-9]|1[0-2])', text)
    if m:
        return f'{int(m[2]):02d}-{m[1]}'
    named = re.fullmatch(r'([a-z]{3})[ ./-]*(?:20)?([0-9]{2})',text.lower())
    if named and named[1] in _MONTHS:
        return f'{_MONTHS[named[1]]:02d}-{named[2]}'
    parsed = parse_bill(text)
    if parsed and 2000 <= parsed.year <= 2099:
        return parsed.strftime('%m-%y')
    raise ValueError('Invalid expiry. Use MM-YY.')


def pharmabytes_expiry(raw):
    """Represent a product expiry month in the reference file's first-of-month convention."""
    month = expiry_month(raw)
    if not month:
        return ''
    mm, yy = month.split('-')
    return f'01-{mm}-20{yy}'


def find_bill_date(lines, screen=False):
    """Prefer explicit invoice labels, then a unique generic date on supplier documents."""
    explicit, generic, standalone = {}, {}, {}
    bill_label = False
    for line in lines:
        if re.search(r'\b(?:bill|inv(?:oice)?)\.?\s*(?:date|dt)\b', line, re.I):
            bill_label = True
        for match in _BILL.finditer(line):
            parsed = parse_bill(match[1])
            if parsed:
                explicit[parsed] = match[1]
        if screen:
            continue
        for match in _GENERIC.finditer(line):
            prefix = line[:match.start()].strip()
            if _OTHER.search(prefix) or re.search(r'(?:pur(?:chase)?|due|entry)\s*$', prefix, re.I):
                continue
            if prefix and not re.search(r'(?:^|\b)(?:inv(?:oice)?|bill)\b|[|:;/]$|\bdate$', prefix, re.I):
                continue
            parsed = parse_bill(match[1])
            if parsed:
                generic[parsed] = match[1]
        # A compact date may follow an invoice reference without a Date label.
        if not re.search(r'\b(?:due|pur(?:chase)?(?!\s+invoice\b)|entry|delivery|dispatch|exp|expiry|mfg|order|payment)\b', line, re.I):
            for match in re.finditer(rf'\b({_NAMED})\b', line, re.I):
                parsed = parse_bill(match[1])
                if parsed:
                    standalone[parsed] = match[1]
    candidates = explicit if bill_label or explicit else generic or standalone
    return next(iter(candidates.values())) if len(candidates) == 1 else ''

_PURCHASE = re.compile(rf'\b(?:pur(?:chase)?|entry)\.?\s*(?:date|dt)\b[|. :#=-]*({_DATE})', re.I)
_SCREEN_DATE = re.compile(rf'^\W*(?:date|dt)\b[|. :#=-]*({_DATE})', re.I)


def find_purchase_date(lines, screen=False):
    """Read labelled purchases only. A leading Date can identify a screen entry."""
    dates = {}
    for line in lines:
        matches = list(_PURCHASE.finditer(line))
        if screen:
            matches.extend(_SCREEN_DATE.finditer(line))
        for match in matches:
            parsed = parse_bill(match[1])
            if parsed:
                dates[parsed] = match[1]
    return next(iter(dates.values())) if len(dates) == 1 else ''
