import unittest,json,csv,io
from backend import pharmabytes as pb,reference
import test_local

def sample():
    v=dict(name='Example, CV',item_code='00011',batch='0B',exp='06-28',qty='2',rate='100',
           discount='10',mrp='150',hsn='12345678',pack='10TAB',manufacturer='Example',gst='5')
    return dict(meta=dict(company='Lab',invoice='007',month='11-2026'),details=dict(bill_date='23-11-2026',purchase_date='28/11/26'),
                totals=dict(total='189',cgst='4.50',sgst='4.50',igst='0',adjustment='0'),rows=[dict(values=v)])

class Draft(unittest.TestCase):
    def test_blank_item_rows_are_filtered_without_mutating_source(self):
        d=sample()
        blank=dict(values={key:' ' for key in d['rows'][0]['values']})
        d['rows']=[blank,d['rows'][0],dict(values={'qty':'\t'})]
        result=pb.draft(d)
        records=reference.load(result['csv'].encode())
        self.assertEqual([record[0] for record in records],['H','T','F'])
        self.assertTrue(all(len(record)==34 for record in records))
        self.assertEqual(result['items'],1)
        self.assertEqual(len(d['rows']),3)
    def test_zero_counts_as_an_item_value(self):
        self.assertTrue(pb.has_item_values({'values':{'qty':'0'}}))
        self.assertFalse(pb.has_item_values({'values':{'qty':'  '}}))
    def test_empty_item_rows_cannot_create_header_footer_only_draft(self):
        d=sample()
        d['rows']=[dict(values={'name':' ','qty':''})]
        with self.assertRaisesRegex(ValueError,'1 to 500 items'):
            pb.draft(d)
    def test_shape(self):
        d=sample()
        r=reference.inspect(pb.draft(d)['csv'].encode())
        self.assertFalse(r['errors']+r['warnings'])
        self.assertEqual(r['records'][1][3:6],['00011','00011','Example, CV'])
        d['rows']*=40
        d['totals'].update(total='7560',cgst='180',sgst='180')
        report=reference.inspect(pb.draft(d)['csv'].encode())
        self.assertFalse(report['errors'])
        self.assertEqual(len(report['records']),42)
    def test_igst(self):
        d=sample()
        d['totals'].update(igst='9',cgst='0',sgst='0')
        data=pb.draft(d)
        check=reference.inspect(data['csv'].encode())
        self.assertTrue(check['errors'])
        self.assertEqual(check['records'][1][28:30],['',''])
    def test_unmapped(self):
        for key in ('scheme','scheme_amount','scd','free_qty'):
            d=sample()
            d['rows'][0]['values'][key]='1'
            with self.assertRaises(ValueError):pb.draft(d)
    def test_total(self):
        d=sample()
        d['totals']['total']='188.90'
        result=pb.draft(d)
        self.assertIn('+0.10',' '.join(result['warnings']))
        self.assertEqual(reference.load(result['csv'].encode())[-1][23],'188.9')
    def test_paths(self):
        server=test_local.LocalServer()
        server.setUp()
        try:
            self.assertIn(b'id="pharmabytes"',server.call('GET','/')[1])
            d=sample()
            code,body=server.call('POST','/pharmabytes',json.dumps(d),server.h)
            self.assertEqual(code,200)
            raw=json.loads(body)['csv']
            rec=dict(**d['meta'],**d['details'],**d['rows'][0]['values'],status='REVIEW ONLY')
            rec.update({'bill_'+k:v for k,v in d['totals'].items()})
            buf=io.StringIO()
            w=csv.DictWriter(buf,fieldnames=rec)
            w.writeheader()
            w.writerow(rec)
            code,body=server.call('POST','/convert-review',buf.getvalue(),server.h)
            self.assertEqual(code,200)
            self.assertEqual(json.loads(body)['csv'],raw)
        finally:server.doCleanups()
