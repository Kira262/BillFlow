"""Conservative merge rules for the pages of one supplier invoice."""
from .extract import FIELDS
from .money import number
from . import linecheck

MAX_PAGES=6
MAX_ROWS=500


class GrandTotalPageRequired(ValueError):
    def __init__(self,pages):
        self.pages=pages
        super().__init__('Select the page that shows the invoice grand total.')


def _identity(value):
    return ' '.join(value.split()).casefold() if isinstance(value,str) else ''


def _total_page(pages,selected):
    if selected is not None and (type(selected) is not int or not 1<=selected<=len(pages)):
        raise ValueError('Choose a valid grand-total page.')
    marked=[i+1 for i,page in enumerate(pages)
            if (page.get('details') or {}).get('shows_grand_total') is True]
    if marked:
        amounts=[]
        for index in marked:
            total=number((pages[index-1].get('totals') or {}).get('total',''))
            amounts.append(total)
        if len(marked)>1 and any(total is None for total in amounts):
            raise ValueError('A page labelled with a grand total has no readable amount. Check the source pages.')
        if len(marked)==1 and amounts[0] is None:
            if selected is None:raise GrandTotalPageRequired(marked)
            if selected!=marked[0]:raise ValueError('The selected page is not labelled as showing the grand total.')
            return selected
        if len(set(amounts))>1:
            raise ValueError('Pages show different grand totals. Check the source pages before merging.')
        if selected is not None and selected not in marked:
            raise ValueError('The selected page is not labelled as showing the grand total.')
        return selected or marked[0]
    if selected is not None:
        return selected
    candidates=[i+1 for i,page in enumerate(pages)
                if number((page.get('totals') or {}).get('total','')) is not None]
    raise GrandTotalPageRequired(candidates or list(range(1,len(pages)+1)))


def merge_pages(pages,grand_total_page=None):
    if not isinstance(pages,list) or not 2<=len(pages)<=MAX_PAGES:
        raise ValueError(f'Combine 2 to {MAX_PAGES} invoice pages.')
    if not all(isinstance(page,dict) and isinstance(page.get('rows'),list)
               and isinstance(page.get('meta'),dict) and isinstance(page.get('details'),dict)
               and isinstance(page.get('totals'),dict) for page in pages):
        raise ValueError('One or more pages have an incomplete scan.')
    if any(not isinstance(page['meta'].get(key,''),str)
           for page in pages for key in ('company','invoice','month')):
        raise ValueError('One or more pages have invalid invoice details.')
    if any(not isinstance(value,str) for page in pages for value in page['totals'].values()):
        raise ValueError('One or more pages have invalid totals.')
    if any(not isinstance(row,dict) or not isinstance(row.get('values'),dict)
           for page in pages for row in page['rows']):
        raise ValueError('One or more pages have invalid item rows.')
    row_count=sum(len(page['rows']) for page in pages)
    if row_count>MAX_ROWS:
        raise ValueError(f'A merged invoice can contain at most {MAX_ROWS} item rows.')

    first=pages[0]['meta']
    for index,page in enumerate(pages[1:],2):
        for key,label in (('company','supplier'),('invoice','invoice number')):
            expected=_identity(first.get(key,''))
            found=_identity(page['meta'].get(key,''))
            if expected and found and expected!=found:
                raise ValueError(f'Page {index} has a different {label}.')

    numbered=[(page.get('details') or {}).get('page_number') for page in pages]
    if any(value is not None for value in numbered):
        if not all(type(value) is int and 1<=value<=MAX_PAGES for value in numbered):
            raise ValueError('Some pages have a printed page number and others do not. Check the selected pages.')
        if numbered!=list(range(1,len(pages)+1)):
            raise ValueError('Printed page numbers have a gap or are out of order. Check the selected pages.')
    counts=[(page.get('details') or {}).get('page_count') for page in pages]
    known_counts={value for value in counts if type(value) is int}
    if len(known_counts)>1 or known_counts and next(iter(known_counts))!=len(pages):
        raise ValueError('The selected pages do not include every page of the invoice.')

    total_page=_total_page(pages,grand_total_page)
    rows=[]
    page_warnings=[]
    fields=[]
    elapsed=0
    methods=[]
    auto_pages=[]
    for number_on_page,page in enumerate(pages,1):
        rows.extend({**row,'values':dict(row.get('values') or {}),'page_number':number_on_page}
                    for row in page['rows'])
        page_warnings.extend(f'Page {number_on_page}: {warning}'
                             for warning in linecheck.warnings(page,None))
        fields.extend(key for key in page.get('fields',[]) if key in FIELDS and key not in fields)
        elapsed+=page.get('elapsed',0) if isinstance(page.get('elapsed',0),(int,float)) else 0
        method=page.get('method','')
        if method and method not in methods:methods.append(method)
        if isinstance(page.get('auto'),dict):auto_pages.append((number_on_page,page['auto']))

    details=dict(pages[0]['details'])
    details.pop('photo_lines',None)
    details.pop('gross_subtotal',None)
    details['grand_total_page']=total_page
    details['grand_total_label']=(pages[total_page-1].get('details') or {}).get('grand_total_label','')
    details['shows_grand_total']=True
    details['page_count']=len(pages)
    result={
        'meta':dict(first),
        'details':details,
        'totals':dict(pages[total_page-1]['totals']),
        'rows':rows,
        'fields':fields,
        'layout':list(pages[0].get('layout') or []),
        'method':' + '.join(methods) if methods else 'Merged page OCR',
        'cloud':any(page.get('cloud') for page in pages),
        'head':None,
        'elapsed':round(elapsed,2),
        'page_count':len(pages),
        'grand_total_page':total_page,
        'merge_warnings':page_warnings,
    }
    if auto_pages:
        messages=[f'Page {index}: {auto["message"]}' for index,auto in auto_pages
                  if auto.get('message')]
        result['auto']={
            'route':'openai' if any(auto.get('route')=='openai' for _,auto in auto_pages) else 'local',
            'reason':'; '.join(auto.get('reason','') for _,auto in auto_pages if auto.get('reason')),
            'message':' '.join(messages),
        }
    return result
