import unittest
from PIL import Image
from backend import billing, merge, review
from backend.extract import FIELDS
from backend.master import Master


def page(number,*,company='Example Supplier',invoice='INV-004',total='20',
         shows_total=False,page_count=2,batch=None,photo_lines=1):
    values=dict.fromkeys(FIELDS,'')
    values.update(name='Example Product',pack='10TAB',batch=batch or f'BATCH{number}',
                  exp='12-29',qty='2',rate='10',discount='0',printed='20',
                  hsn='12345678',item_code='000123',gst='0',cgst='0',sgst='0')
    return dict(
        meta={'company':company,'invoice':invoice,'month':'11-2026'},
        details={'bill_date':'23-11-2026','purchase_date':'28-11-2026',
                 'page_number':number,'page_count':page_count,
                 'photo_lines':photo_lines,'shows_grand_total':shows_total},
        totals={'cgst':'0','sgst':'0','igst':'0','adjustment':'0','total':total},
        rows=[{'values':values,'confidence':{},'band':[100,120]}],
        fields=['name','qty','rate','printed'],layout=[],method='Local OCR',elapsed=1)


class PageMerge(unittest.TestCase):
    def test_rows_dates_and_grand_total_follow_their_source_pages(self):
        first=page(1,total='20',photo_lines=5)
        second=page(2,total='40',shows_total=True)
        second['meta']={'company':'','invoice':'','month':''}
        result=merge.merge_pages([first,second])
        self.assertEqual(result['rows'][0]['page_number'],1)
        self.assertEqual(result['rows'][1]['page_number'],2)
        self.assertEqual(result['meta'],first['meta'])
        self.assertEqual(result['details']['bill_date'],first['details']['bill_date'])
        self.assertEqual(result['grand_total_page'],2)
        self.assertEqual(result['totals']['total'],'40')
        self.assertTrue(any(w.startswith('Page 1: Photo appears') for w in result['merge_warnings']))
        assessed=review.assess(result,Master())
        self.assertTrue(any(w.startswith('Page 1: Photo appears') for w in assessed['balance']['warnings']))

    def test_later_header_conflicts_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'different supplier'):
            merge.merge_pages([page(1),page(2,company='Other Supplier',shows_total=True)])
        with self.assertRaisesRegex(ValueError,'different invoice number'):
            merge.merge_pages([page(1),page(2,invoice='INV-999',shows_total=True)])

    def test_different_grand_totals_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'different grand totals'):
            merge.merge_pages([page(1,total='20',shows_total=True),
                               page(2,total='40',shows_total=True)])

    def test_ambiguous_total_page_requires_explicit_selection(self):
        pages=[page(1,total='20'),page(2,total='40')]
        with self.assertRaises(merge.GrandTotalPageRequired) as caught:
            merge.merge_pages(pages)
        self.assertEqual(caught.exception.pages,[1,2])
        self.assertEqual(merge.merge_pages(pages,2)['totals']['total'],'40')
        with self.assertRaises(merge.GrandTotalPageRequired) as unique:
            merge.merge_pages([page(1,total=''),page(2,total='40')])
        self.assertEqual(unique.exception.pages,[2])
        unreadable=page(2,total='',shows_total=True)
        with self.assertRaises(merge.GrandTotalPageRequired):
            merge.merge_pages([page(1),unreadable])
        self.assertEqual(merge.merge_pages([page(1),unreadable],2)['grand_total_page'],2)

    def test_printed_page_count_and_gaps_block_merge(self):
        pages=[page(n,page_count=6) for n in (1,2,4,5,6)]
        with self.assertRaisesRegex(ValueError,'page numbers|every page'):
            merge.merge_pages(pages,5)

    def test_six_pages_merge_all_rows_and_match_the_invoice_total(self):
        pages=[page(n,total='120' if n==6 else '20',shows_total=n==6,page_count=6)
               for n in range(1,7)]
        result=merge.merge_pages(pages)
        self.assertEqual(len(result['rows']),6)
        self.assertEqual([row['page_number'] for row in result['rows']],list(range(1,7)))
        self.assertEqual(review.assess(result,Master())['balance']['amounts']['difference'],'0.00')

    def test_auto_fallback_reason_is_kept_with_the_merged_invoice(self):
        first=page(1,shows_total=False)
        second=page(2,shows_total=True,total='40')
        first['auto']={'route':'local','reason':'Page 1 passed locally.'}
        second['auto']={'route':'openai','reason':'Page 2 line arithmetic mismatch.',
                        'message':'Auto used paid OCR on page 2.'}
        result=merge.merge_pages([first,second])
        self.assertEqual(result['auto']['route'],'openai')
        self.assertIn('Page 2: Auto used paid OCR',result['auto']['message'])

    def test_duplicate_product_batch_is_flagged_after_merging(self):
        first=page(1,total='40',batch='SAME')
        second=page(2,total='40',shows_total=True,batch='SAME')
        merged=merge.merge_pages([first,second])
        reports=review.assess(merged,Master())['reports']
        self.assertTrue(all('Repeated product and batch' in r['warnings']['batch'] for r in reports))

    def test_page_markers_are_parsed_conservatively(self):
        self.assertTrue(billing.grand_total_label('Net Payable 40.00'))
        self.assertFalse(billing.grand_total_label('Sub Total 20.00'))
        self.assertEqual(billing.page_sequence('Page No: 2 of 6'),
                         {'page_number':2,'page_count':6})
        self.assertEqual(billing.page_sequence('Page 2'),{'page_number':2})
        self.assertEqual(billing.page_sequence('Invoice 2/6'),{})
    def test_local_page_and_grand_total_labels_are_extracted(self):
        lines=[
            [dict(t='Page',x=10,y=10,w=30,h=10),dict(t='1',x=45,y=10,w=8,h=10),
             dict(t='of',x=58,y=10,w=12,h=10),dict(t='2',x=74,y=10,w=8,h=10)],
            [dict(t='Grand',x=10,y=200,w=35,h=10),dict(t='Total',x=50,y=200,w=30,h=10)],
        ]
        details,_=billing.detect_details(Image.new('L',(400,300),255),[],lines,
                                         [{'band':[100,120]}],'screen grid',{})
        self.assertEqual(details['page_number'],1)
        self.assertEqual(details['page_count'],2)
        self.assertTrue(details['shows_grand_total'])


if __name__=='__main__':
    unittest.main()
