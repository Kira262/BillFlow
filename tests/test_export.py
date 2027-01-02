import unittest,json,csv,io
from backend import history, pharmabytes as pb,reference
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
    def test_missing_purchase_date_falls_back_to_bill_date(self):
        d=sample()
        d['details'].pop('purchase_date')
        d['rows'][0]['values']['exp']='06-28'
        result=pb.draft(d)
        rows=reference.load(result['csv'].encode())
        self.assertEqual(result['purchaseDate'],'23-11-2026')
        self.assertEqual(rows[0][3],'23-11-2026')
    def test_printed_amount_mismatch_is_warning_not_export_error(self):
        d=sample()
        d['rows'][0]['values']['printed']='175'
        result=pb.draft(d)
        rows=reference.load(result['csv'].encode())
        self.assertEqual(rows[1][27],'180')
        self.assertTrue(any('Line 1: printed amount differs' in warning for warning in result['warnings']))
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
            headers={**server.h,'X-BillFlow-Supplier-Codes':'true'}
            code,body=server.call('POST','/pharmabytes',json.dumps(d),headers)
            self.assertEqual(code,200)
            raw=json.loads(body)['csv']
            rec=dict(**d['meta'],**d['details'],**d['rows'][0]['values'],status='REVIEW ONLY')
            rec.update({'bill_'+k:v for k,v in d['totals'].items()})
            buf=io.StringIO()
            w=csv.DictWriter(buf,fieldnames=rec)
            w.writeheader()
            w.writerow(rec)
            code,body=server.call('POST','/convert-review',buf.getvalue(),headers)
            self.assertEqual(code,200)
            self.assertEqual(json.loads(body)['csv'],raw)
        finally:server.doCleanups()
    def test_master_code_uses_name_and_pack_for_new_batch_and_requires_ambiguous_choice(self):
        from backend.master import Master
        source=(b'Name,Code,Pack,HSN,Batch\nWidget,000067,10 TAB,12345678,OLD1\n'
                b'Widget,000067,10 TAB,12345678,OLD2\nGadget,000068,20 TAB,12345678,OLD3\n')
        master=Master()
        preview=master.load(source,'.csv')
        master.apply(0,preview['guesses'][0])
        doc=sample()
        doc['rows'][0]['values'].update(name='Widget',item_code='SUP-9',pack='10TAB',
                                        batch='NEW1',hsn='12345678')
        second=dict(values=dict(doc['rows'][0]['values']))
        second['values'].update(name='Gadget',item_code='SUP-10',pack='20TAB',batch='NEW2')
        doc['rows'].append(second)
        doc['totals'].update(total='378',cgst='9',sgst='9')
        rows=reference.load(pb.draft(doc,master=master,supplier_codes=False)['csv'].encode())
        self.assertEqual([row[3:5] for row in rows[1:-1]],
                         [['SUP-9','SUP-9'],['SUP-10','SUP-10']])
        source=b'Name,Code,Pack,HSN\nWidget,000067,10 TAB,12345678\nWidget,000068,10 TAB,12345678\n'
        master=Master()
        preview=master.load(source,'.csv')
        master.apply(0,preview['guesses'][0])
        doc=sample()
        doc['rows'][0]['values'].update(name='Widget',item_code='SUP-9',pack='10TAB',hsn='12345678')
        rows=reference.load(pb.draft(doc,master=master,supplier_codes=False)['csv'].encode())
        self.assertEqual(rows[1][3:5],['SUP-9','SUP-9'])
    def test_http_export_writes_supplier_item_code_to_t4_and_t5(self):
        server=test_local.LocalServer()
        server.setUp()
        self.addCleanup(server.doCleanups)
        source=b'Name,Code,Pack,HSN\nWidget,000067,10 TAB,12345678\n'
        code,data=server.call('POST','/master.csv',source,server.h)
        self.assertEqual(code,200)
        preview=json.loads(data)
        code,_=server.call('POST','/apply',json.dumps({
            'header':0,'mapping':preview['guesses'][0]}),server.h)
        self.assertEqual(code,200)
        doc=sample()
        doc['rows'][0]['values'].update(name='Widget',item_code='SUP-9',pack='10TAB',hsn='12345678')
        code,data=server.call('POST','/pharmabytes',json.dumps(doc),server.h)
        self.assertEqual(code,200)
        rows=reference.load(json.loads(data)['csv'].encode())
        self.assertEqual(rows[1][3:5],['SUP-9','SUP-9'])
    def test_export_history_confirmation_survives_server_restart(self):
        server=test_local.LocalServer()
        server.setUp()
        self.addCleanup(server.doCleanups)
        headers={**server.h,'X-BillFlow-Supplier-Codes':'true'}
        doc=sample()
        code,body=server.call('POST','/pharmabytes',json.dumps(doc),headers)
        self.assertEqual(code,200)
        result=json.loads(body)
        self.assertFalse(history.was_exported(result['supplier'],result['invoice'],result['purchaseDate']))
        code,body=server.call('POST','/history/record',json.dumps({
            'supplier':result['supplier'],'invoice':result['invoice'],
            'purchaseDate':result['purchaseDate']}),server.h)
        self.assertEqual(code,200)
        code,body=server.call('POST','/pharmabytes',json.dumps(doc),headers)
        self.assertEqual(code,422)
        self.assertTrue(json.loads(body)['needsDuplicateConfirmation'])
        second=test_local.LocalServer()
        second.storage_root=server.storage_root
        second.setUp()
        self.addCleanup(second.doCleanups)
        second_headers={**second.h,'X-BillFlow-Supplier-Codes':'true'}
        code,body=second.call('POST','/pharmabytes',json.dumps(doc),second_headers)
        self.assertEqual(code,422)
        second_headers['X-BillFlow-Duplicate']='confirm'
        code,body=second.call('POST','/pharmabytes',json.dumps(doc),second_headers)
        self.assertEqual(code,200)
        self.assertEqual(json.loads(body)['csv'],result['csv'])
    def test_default_export_uses_supplier_item_code_without_a_product_master(self):
        server=test_local.LocalServer()
        server.setUp()
        self.addCleanup(server.doCleanups)
        doc=sample()
        code,body=server.call('POST','/pharmabytes',json.dumps(doc),server.h)
        self.assertEqual(code,200)
