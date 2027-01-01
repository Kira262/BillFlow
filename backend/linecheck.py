"""Advisory checks only. Never assign or overwrite an invoice cell."""
from collections import defaultdict
from itertools import combinations
from statistics import median

from .money import number, CENT


def _runs(profile, include_header=False):
    """Find equally spaced text below a table heading, within one vertical strip."""
    from .vision import segments
    spans = [(int(a), int(b), float(profile[a:b].max()))
             for a, b in segments(profile > .048) if b - a >= 2]
    for i, (a, b, peak) in enumerate(spans):
        if peak < .40 or i < 2 or spans[i-2][2] < .40 or spans[i-1][2] >= .40:
            continue
        # The first rule, heading text and second rule must be close together.
        if b - spans[i-2][0] > len(profile) * .15:
            continue
        centers = []
        heights = []
        for lo, hi, strength in spans[i+1:]:
            if strength >= .40:
                break
            mid = (lo + hi) / 2
            if centers and mid - centers[-1] > 3 * median(heights):
                break
            centers.append(mid)
            heights.append(hi-lo)
        if not 5 <= len(centers) <= 500:
            continue
        gaps = [v-u for u,v in zip(centers, centers[1:])]
        step = median(gaps)
        if (centers[0] - b < step and .22*step <= median(heights) <= .78*step
                and all(.8*step <= gap <= 1.2*step for gap in gaps)):
            if include_header:
                top, bottom, _ = spans[i-1]
                yield [(top + bottom) / 2] + centers, step
            else:
                yield centers, step


def estimate(image):
    """Require agreement between two different regions of a ruled page."""
    import numpy as np
    from PIL import ImageFilter
    gray = image.convert('L')
    gray.thumbnail((1800, 2300))
    bg = gray.filter(ImageFilter.BoxBlur(max(3, gray.width//225)))
    ink = np.asarray(bg, dtype=np.int16) - np.asarray(gray, dtype=np.int16) > 32
    strips = [list(_runs(zone.mean(axis=1))) for zone in np.array_split(ink, 3, axis=1)]
    votes = set()
    for first, second in combinations(strips, 2):
        for rows, step in first:
            for other, pitch in second:
                if len(rows) == len(other) and all(abs(a-b) < .45*min(step,pitch)
                                                   for a,b in zip(rows, other)):
                    votes.add(len(rows))
    return votes.pop() if len(votes) == 1 else None


def warnings(doc, gross):
    details = doc.get('details') or {}
    rows = doc['rows']
    count = details.get('photo_lines')
    if isinstance(count, int) and 5 <= count <= 500 and count != len(rows):
        yield (f'Photo appears to have {count} item lines. Review has {len(rows)}. '
               'Check for missed, merged or extra batches before import.')
    suspect = copied_columns(rows)
    if suspect:
        yield (f'{len(suspect)} lines have Sch equal to Disc % and Sch Amt equal to P. Rate. '
               'Check those columns against the photo before using a combined discount.')
    printed = number(details.get('gross_subtotal'))
    if printed and gross is None:
        # Check gross independently when an invalid scheme prevents computing net.
        pairs = [(number(r['values'].get('qty')), number(r['values'].get('rate'))) for r in rows]
        if pairs and all(q and rate for q,rate in pairs):
            gross = sum(q*rate for q,rate in pairs)
    if gross is not None and printed and abs(printed - gross) > max(1, len(rows)) * CENT:
        yield (f'Photo subtotal read as INR {printed:.2f}. Quantity × purchase rate '
               f'totals INR {gross:.2f}. Verify the subtotal basis, quantities and rates.')
    groups = defaultdict(list)
    for i, line in enumerate(rows, 1):
        v = line['values']
        amount = number(v.get('printed'))
        q, rate = number(v.get('qty')), number(v.get('rate'))
        if amount and q and rate:
            groups[amount].append((i, q * rate))
    for amount, group in groups.items():
        if len(group) >= 3 and len({g for _,g in group}) > 1:
            indices = ', '.join(str(i) for i,_ in group[:8])
            if len(group) > 8:
                indices += ' and others'
            yield (f'Lines {indices} repeat INR {amount:.2f} with different gross values. '
                   'Check that each amount belongs to its batch.')


def copied_columns(rows):
    """Flag a repeated pair of matches. A single match may be legitimate."""
    suspect = []
    for i, line in enumerate(rows):
        v = line['values']
        sch, disc, amt, rate = (number((v.get(k) or '').strip().removesuffix('%').strip())
                                for k in ('scheme', 'discount', 'scheme_amount', 'rate'))
        if sch and amt and sch == disc and amt == rate:
            suspect.append(i)
    return suspect if len(suspect) >= 3 else []


def check_lines(rows, reports):
    suspect = set(copied_columns(rows))
    for i, (line, report) in enumerate(zip(rows, reports)):
        v = line['values']
        flags = report['warnings']
        q, r, d, amount = (number((v.get(k) or '').strip().removesuffix('%').strip())
                           for k in ('qty', 'rate', 'discount', 'printed'))
        if i in suspect:
            for key, label in [('scheme', 'Disc %'), ('scheme_amount', 'P. Rate')]:
                flags.setdefault(key, []).append(f'Matches {label} across multiple rows. Check for an empty cell on the photo.')
        if not q or not r or amount is None:
            continue
        if amount > q*r + CENT:
            for key in ('qty','rate','printed'):
                flags.setdefault(key, []).append('Printed amount exceeds quantity × purchase rate. Check for a shifted row.')
        elif i in suspect and d is not None and d <= 100 and abs(q*r*(100-d)/100 - amount) > CENT:
            for key in ('qty','rate','printed','discount'):
                flags.setdefault(key, []).append('Ordinary discount does not explain this amount. Check the batch and any real scheme.')
