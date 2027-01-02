"""Exercise both export routes with fictional, in-memory inputs only."""
from copy import deepcopy
import csv
import io
import json
import unittest

from backend import dates, extract, pharmabytes, reference
from test_export import sample
import test_local


class DateTests(unittest.TestCase):
    def test_expiry_from_ocr_and_export(self):
        for text in ('7-28', '07/28', '07 . 2028', '2028-07', '01-07-2028', '2028-07-31'):
            with self.subTest(text=text):
                self.assertEqual(extract.value('exp',[{'t':text}]),'07-28')
                doc = sample()
                doc['rows'][0]['values']['exp'] = text
                original = deepcopy(doc)
                report = reference.inspect(pharmabytes.draft(doc)['csv'].encode())
                self.assertEqual(doc, original)
                self.assertEqual(report['records'][0][3], '28-11-2026')
                self.assertEqual(report['records'][1][9], '01-07-2028')
                self.assertFalse(report['warnings'] or report['errors'])

    def test_ambiguous_or_missing_invoice_date(self):
        self.assertEqual(dates.find_bill_date(['Bill Date 24/12/26', 'Bill Date 25/12/26']), '')
        for raw in ('','11-2026','31/11/26','29/02/2025','01/12/2026'):
            doc = sample()
            doc['details'].update(bill_date=raw,purchase_date='23/11/26')
            with self.assertRaises(ValueError):
                pharmabytes.draft(doc)

    def test_date_priority(self):
        lines=['Date 29/12/26  Bill Date 01-02-26  Due Date 23/12/26', 'Pur Date 29/12/26']
        self.assertEqual(dates.find_bill_date(lines,screen=True),'01-02-26')
        self.assertEqual(dates.find_bill_date(['Date 29/12/26'],screen=True),'')
        self.assertEqual(dates.find_bill_date(['Pur Date 25-11-2026','Due Date 25-12-2026']),'')
        self.assertEqual(dates.find_bill_date(['Invoice Dt: 25/11/26 Pur Date 30/11/26']),'25/11/26')
        self.assertEqual(dates.month_of(dates.find_bill_date(['Date: 24/1 2/2026'])),'12-2026')
        self.assertEqual(dates.month_of(dates.find_bill_date(['Purchase invoice 24Dec 2026'])),'12-2026')
        self.assertEqual(dates.find_bill_date(['Due Date 24Dec 2026']),'')
        self.assertEqual(dates.month_of('29/02/2028'),'02-2028')

    def test_unknown_expiry(self):
        doc = sample()
        for raw in ('00-28','13-27','32/01/2028','31-02-2028','XX'):
            doc['rows'][0]['values']['exp'] = raw
            with self.assertRaisesRegex(ValueError,'line 1'):
                pharmabytes.draft(doc)
        doc['rows'][0]['values']['exp']=''
        draft = pharmabytes.draft(doc)
        self.assertTrue(any('expiry' in message for message in draft['warnings']))
        self.assertEqual(reference.load(draft['csv'].encode())[1][9],'')

    def test_expired_item_blocks_export_and_near_expiry_window_is_configurable(self):
        doc=sample()
        doc['rows'][0]['values']['exp']='10-26'
        with self.assertRaisesRegex(ValueError,'before the purchase month'):
            pharmabytes.draft(doc)
        doc['rows'][0]['values']['exp']='04-27'
        self.assertTrue(any('within 6 months' in message for message in pharmabytes.draft(doc)['warnings']))
        self.assertFalse(any('expires within' in message.lower()
                             for message in pharmabytes.draft(doc,near_expiry_months=0)['warnings']))

    def test_http_export_rejects_expired_item(self):
        server=test_local.LocalServer()
        server.setUp()
        self.addCleanup(server.doCleanups)
        doc=sample()
        doc['rows'][0]['values']['exp']='10-26'
        headers={**server.h,'X-BillFlow-Supplier-Codes':'true'}
        status,body=server.call('POST','/pharmabytes',json.dumps(doc),headers)
        self.assertEqual(status,400)
        self.assertIn('before the purchase month',json.loads(body)['error'])

    def test_validator_checks_expiry_even_without_tax(self):
        doc=sample()
        doc['totals'].update(igst='9',cgst='0',sgst='0')
        rows=reference.load(pharmabytes.draft(doc)['csv'].encode())
        rows[1][9]='14-26'
        buffer=io.StringIO()
        csv.writer(buffer).writerows(rows)
        report=reference.inspect(buffer.getvalue().encode())
        self.assertTrue(any('T10' in e for e in report['errors']))

    def test_missing_bill_date_on_each_route(self):
        server=test_local.LocalServer()
        server.setUp()
        self.addCleanup(server.doCleanups)
        doc=sample()
        doc['details']={'purchase_date':'28-11-2026'}
        status,_=server.call('POST','/pharmabytes',json.dumps(doc),server.h)
        self.assertEqual(status,400)
        record=dict(**doc['meta'],**doc['details'],**doc['rows'][0]['values'],status='REVIEW ONLY')
        record.update({'bill_'+k:v for k,v in doc['totals'].items()})
        buf=io.StringIO()
        writer=csv.DictWriter(buf,fieldnames=record)
        writer.writeheader()
        writer.writerow(record)
        status,body=server.call('POST','/convert-review',buf.getvalue(),server.h)
        self.assertEqual(status,422)
        self.assertTrue(json.loads(body)['needsBillDate'])
        headers={**server.h,'X-BillFlow-Date':'23/11/2026','X-BillFlow-Supplier-Codes':'true'}
        status,body=server.call('POST','/convert-review',buf.getvalue(),headers)
        self.assertEqual(status,200)
        rows=reference.load(json.loads(body)['csv'].encode())
        self.assertEqual(rows[0][3],'28-11-2026')
        self.assertEqual(rows[1][9],'01-06-2028')
