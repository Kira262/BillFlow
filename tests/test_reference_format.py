"""Fictional data only. Verify the compact purchase format in memory."""
from copy import deepcopy
from decimal import Decimal
import unittest
from backend import dates, pharmabytes, reference, review
from backend.master import Master
from test_ocr14 import mock_scan
from backend.cloud import parse


class Format(unittest.TestCase):
    def test_expiry_representation(self):
        for mm in range(1,13):
            raw=f'{mm:02d}-30'
            self.assertEqual(dates.pharmabytes_expiry(raw), f'01-{mm:02d}-2030')
            self.assertEqual(dates.expiry_month(dates.pharmabytes_expiry(raw)),raw)
        self.assertEqual(dates.pharmabytes_expiry(''), '')
        with self.assertRaises(ValueError):
            dates.pharmabytes_expiry('31/02/29')

    def test_numbers_and_text(self):
        h=pharmabytes.record('H',{3:'00012'})
        self.assertEqual(h[1:3],['1','00012'])
        self.assertEqual(h[9],'')
        t=pharmabytes.record('T',{14:Decimal('10.010'),17:Decimal('300.00'),20:Decimal(10)})
        self.assertEqual(t[12:20],['0','10.01','','0','300','0','0','10'])
        for adj,out in [('0.20','0.2'),('-0.10','-0.1'),('-0.00','0'),('0.01','0.01')]:
            self.assertEqual(pharmabytes.record('F',{23:Decimal(adj)})[22],out)
        with self.assertRaises(ValueError):
            pharmabytes.record('T',{14:Decimal('1.2345')})
        self.assertEqual(pharmabytes.hsn_text('01234567 5%'),'01234567  5%')
        self.assertEqual(pharmabytes.hsn_text('01234567 12%'),'01234567 12%')
        self.assertEqual(pharmabytes.hsn_text('01234567'),'01234567')

    def test_reference_overrides_both_paths(self):
        doc=parse(mock_scan())
        doc['rows'].append(deepcopy(doc['rows'][0]))
        doc['rows'][0].update(repeat_rate='1',source_order='2')
        doc['rows'][1].update(source_order='1')
        doc['rows'][1]['values']['batch']='00042'
        doc['totals'].update(cgst='9',sgst='9',total='378')
        before=deepcopy(doc)
        raw=pharmabytes.draft(doc)['csv']
        self.assertEqual(doc,before)
        saved=review.review_csv(doc,Master())
        self.assertEqual(raw,pharmabytes.draft(pharmabytes.from_review(saved))['csv'])
        self.assertTrue(raw.startswith('H,1,') and raw.endswith('\r\n'))
        self.assertEqual(raw.count('\r\n'),4)
        result=reference.inspect(raw.encode())
        self.assertEqual(result['errors']+result['warnings'],[])
        h,a,b,f=result['records']
        self.assertEqual(h[3],'01-12-2026')
        self.assertEqual([r[9] for r in (h,a,b,f)],['','01-06-2028','01-06-2028',''])
        self.assertEqual([a[14],b[14],a[19],b[19]],['100','0','2','1'])
        self.assertEqual(b[8],'00042')

    def test_reject_invalid_overrides(self):
        for change in ({'source_order':'2'},{'source_order':'0'},{'repeat_rate':'5'}):
            doc=parse(mock_scan())
            doc['rows'][0].update(change)
            with self.assertRaises(ValueError):
                pharmabytes.draft(doc)

    def test_no_new_review_fields_by_default(self):
        raw=review.review_csv(parse(mock_scan()),Master())
        self.assertNotIn(b'pharmabytes_t15',raw)
        self.assertNotIn(b'pharmabytes_t20',raw)
        self.assertNotIn(b'ocr_uncertain_fields',raw)

    def test_uncertain_cloud_fields_block_both_draft_paths(self):
        doc=parse(mock_scan())
        doc['rows'][0]['uncertain_fields']=['batch']
        with self.assertRaisesRegex(ValueError,'visually uncertain OCR fields'):
            pharmabytes.draft(doc)
        saved=review.review_csv(doc,Master())
        self.assertIn(b'ocr_uncertain_fields',saved)
        converted=pharmabytes.from_review(saved)
        self.assertEqual(converted['rows'][0]['uncertain_fields'],['batch'])
        with self.assertRaisesRegex(ValueError,'visually uncertain OCR fields'):
            pharmabytes.draft(converted)
