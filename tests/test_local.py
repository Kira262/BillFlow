import unittest,io,threading,csv,json,re
from http.client import HTTPConnection
from pathlib import Path
import tempfile
from unittest.mock import patch
import openpyxl
from PIL import Image
from backend.master import Master
from backend.service import auto_escalation_reason,make_server
from backend.extract import metadata, FIELDS, header
from backend.review import check,review_csv
from backend.vision import read_image,ImageQualityError
from benchmark import SAMPLES

def row(**kwargs):
    data=dict.fromkeys(FIELDS,'')
    data.update(name='Test Product',pack='10TAB',batch='AB25',exp='12-29',qty='10',rate='5.00',discount='10',printed='45.00',gst='5',hsn='001234')
    data.update(kwargs)
    return dict(values=data)

def auto_doc():
    fields=['name','qty','rate','printed']
    record=row()
    record['confidence']={key:95 for key in fields}
    return dict(meta={'company':'Example Supplier','invoice':'INV-004'},
                rows=[record],fields=fields,details={'photo_lines':1})

class Checks(unittest.TestCase):
    def test_validation(self):
        self.assertEqual(check([row()],Master())[0]['warnings'],{})
        self.assertIn('printed',check([row(qty='9')],Master())[0]['warnings'])
        self.assertIn('scheme',check([row(scheme='2.00')],Master())[0]['warnings'])
        self.assertIn('exp',check([row(exp='15-28')],Master())[0]['warnings'])
        self.assertIn('hsn',check([row(hsn='12345')],Master())[0]['warnings'])
        self.assertIn('item_code',check([row(item_code='001234')],Master())[0]['warnings'])
    def test_duplicate(self):
        for r in check([row(),row()],Master()):self.assertIn('batch',r['warnings'])
    def test_safe_csv(self):
        doc=dict(meta={'company':'=test','invoice':'004','month':'12-2026'},rows=[row(item_code='000765',name='@formula')])
        decoded=list(csv.DictReader(io.StringIO(review_csv(doc,Master()).decode('utf-8-sig'))))
        self.assertEqual(decoded[0]['name'],"'@formula")
        self.assertEqual(decoded[0]['item_code'],'000765')
        self.assertEqual(decoded[0]['status'],'REVIEW ONLY')
        doc['meta']['month']='31-12-2026'
        with self.assertRaises(ValueError):review_csv(doc,Master())
    def test_csv_master(self):
        m=Master()
        header='Product Name,Item Code,Pack,HSN\n'
        item='Test Product,000067,10 TAB,001234\n'
        d=m.load((header+item).encode(),'.csv')
        m.apply(0,d['guesses'][0])
        self.assertEqual(m.suggest(row()['values'])['master_code'],'000067')
        self.assertEqual(m.suggest(row(hsn='002222')['values'])['match'],'HSN conflict')
        self.assertEqual(m.suggest(row(pack='5TAB')['values'])['match'],'pack mismatch')
        m.load((header+item+item).encode(),'.csv')
        m.apply(0,d['guesses'][0])
        self.assertEqual(m.suggest(row()['values'])['match'],'suggestion')
    def test_batch_aware_master_matching_and_add(self):
        source=(
            'Product Name,Item Code,Pack,HSN,Batch Number\n'
            'K GEM TAB,000067,15TAB,30049099,ZADA2614\n'
            'K GEM TAB,000067,15TAB,30049099,ZADA2503\n'
        )
        m=Master()
        preview=m.load(source.encode(),'.csv')
        result=m.apply(0,preview['guesses'][0])
        self.assertTrue(result['has_batch'])
        existing=row(name='K GEM TAB',pack='15TAB',batch=' zada 2614 ',hsn='30049099')
        self.assertEqual(m.suggest(existing['values'])['match'],'suggestion')
        missing_batch=row(name='K GEM TAB',pack='15TAB',batch='',hsn='30049099')
        self.assertEqual(m.suggest(missing_batch['values'])['match'],'suggestion')
        missing=row(name='K GEM TAB',pack='15TAB',batch='ZADA9999',hsn='30049099')
        self.assertEqual(m.suggest(missing['values'])['match'],'suggestion')
        with self.assertRaisesRegex(ValueError,'and batch are already'):
            m.add({'name':'K GEM TAB','code':'000067','pack':'15 TAB',
                   'hsn':'30049099','batch':' zada 2614 '})
        with self.assertRaisesRegex(ValueError,'confirmed invoice batch'):
            m.add({'name':'K GEM TAB','code':'000067','pack':'15 TAB','hsn':'30049099'})
        self.assertEqual(m.add({'name':'K GEM TAB','code':'000067','pack':'15 TAB',
                                'hsn':'30049099','batch':'ZADA9999'})['count'],3)
        self.assertEqual(m.suggest(missing['values'])['match'],'suggestion')
        conflict=row(name='K GEM TAB',pack='15TAB',batch='ZADA2614',hsn='30049000')
        self.assertEqual(m.suggest(conflict['values'])['match'],'HSN conflict')
    def test_excel_not_renamed(self):
        book=openpyxl.Workbook()
        sheet=book.active
        sheet.append(['Inventory list'])
        sheet.append(['Name','Code','Pack','HSN'])
        sheet.append(['Test Product',7,'10 TAB','001234'])
        sheet['B3'].number_format='00000'
        buf=io.BytesIO();book.save(buf)
        m=Master();d=m.load(buf.getvalue(),'.xlsx')
        self.assertEqual(d['header'],1)
        self.assertEqual(d['rows'][1],['Name','Code','Pack','HSN'])
        m.apply(1,d['guesses'][1])
        self.assertEqual(m.suggest(row()['values'])['master_code'],'00007')
    def test_add_master_item_and_reject_ambiguous_entries(self):
        m=Master()
        with self.assertRaisesRegex(ValueError,'Load a product master'):
            m.add({'name':'Test Product','code':'0007','pack':'10 TAB','hsn':'001234'})
        m.load(b'Name,Code,Pack,HSN\nTest Product,0007,10 TAB,001234\n','.csv')
        m.apply(0,{'name':0,'code':1,'pack':2,'hsn':3})
        with self.assertRaisesRegex(ValueError,'already in the master'):
            m.add({'name':'test product','code':'0007','pack':'10TAB','hsn':'001234'})
        with self.assertRaisesRegex(ValueError,'conflict'):
            m.add({'name':'TEST PRODUCT','code':'0007','pack':'10 TAB','hsn':'002222'})
        with self.assertRaisesRegex(ValueError,'conflict'):
            m.add({'name':'TEST PRODUCT','code':'0008','pack':'10 TAB','hsn':'001234'})
        with self.assertRaisesRegex(ValueError,'already assigned'):
            m.add({'name':'Another Product','code':'0007','pack':'10 TAB','hsn':'001234'})
        self.assertEqual(m.add({'name':'Test Product','code':'0009','pack':'20 TAB','hsn':'001234'})['count'],2)
        self.assertEqual(m.suggest(row(pack='20TAB')['values'])['master_code'],'0009')
    def test_add_master_requires_code_and_pack(self):
        m=Master()
        m.load(b'Name,Code,Pack\nTest Product,0007,10 TAB\n','.csv')
        m.apply(0,{'name':0,'code':1,'pack':2,'hsn':-1})
        for item in ({'name':'New Product','code':'','pack':'10 TAB'},
                     {'name':'New Product','code':'0008','pack':''}):
            with self.assertRaisesRegex(ValueError,'confirmed product'):
                m.add(item)
    def test_unreadable(self):
        with self.assertRaises(ValueError):read_image(b'not an image')
    def test_photo_minimum_long_side(self):
        def encoded(size):
            image=Image.new('RGB',size,'white')
            stream=io.BytesIO()
            image.save(stream,format='PNG')
            return stream.getvalue()
        with self.assertRaisesRegex(ValueError,'Retake the photo'):
            read_image(encoded((1100,800)))
        self.assertEqual(read_image(encoded((2200,1400))).size,(2200,1400))
    def test_label_order(self):
        words=[dict(x=i*100,w=45,h=10,t=t) for i,t in enumerate('HSN Product Name Batch Exp Qty MRP Rate GST Amount'.split())]
        self.assertEqual([a[1] for a in header(words)],['hsn','name','batch','exp','qty','mrp','rate','gst','printed'])
    def test_metadata(self):
        lines=[[dict(t=t,x=i*100) for i,t in enumerate(s.split())] for s in ['Test Pharma No. INV-004Z','24Dec 2026']]
        self.assertEqual(metadata(lines,1000),dict(company='Test Pharma',invoice='INV-004Z',month='12-2026'))
    def test_auto_escalation_uses_ocr_quality_not_business_warnings(self):
        doc=auto_doc()
        self.assertEqual(auto_escalation_reason(doc),'')
        for field in ('batch','pack','exp'):
            doc=auto_doc()
            doc['rows'][0]['confidence'][field]=20
            self.assertEqual(auto_escalation_reason(doc),'')
        doc=auto_doc()
        doc['rows'][0]['values']['printed']='40'
        self.assertIn('do not agree',auto_escalation_reason(doc))
        doc=auto_doc()
        doc['rows'][0]['values'].update(printed='40',scheme='2')
        self.assertEqual(auto_escalation_reason(doc),'')
        for key in ('company','invoice'):
            doc=auto_doc()
            doc['meta'][key]=''
            self.assertIn('Could not identify',auto_escalation_reason(doc))
            self.assertEqual(auto_escalation_reason(doc,check_header=False),'')
        doc=auto_doc()
        doc['rows'][0]['values']['rate']=''
        self.assertIn('missing rate',auto_escalation_reason(doc))
        doc=auto_doc()
        doc['rows'][0]['confidence']['printed']=55
        self.assertIn('low OCR confidence',auto_escalation_reason(doc))
        doc=auto_doc()
        doc['details']['photo_lines']=2
        self.assertIn('appears to have 2 item lines',auto_escalation_reason(doc))
    def test_clean_twenty_item_auto_sample_stays_local(self):
        doc=auto_doc()
        doc['rows']=[row() for _ in range(20)]
        for record in doc['rows']:
            record['confidence']={key:95 for key in ('name','qty','rate','printed')}
        doc['details']['photo_lines']=20
        self.assertEqual(auto_escalation_reason(doc),'')

class LocalServer(unittest.TestCase):
    def setUp(self):
        self.storage_temp=None
        if not getattr(self,'storage_root',None):
            self.storage_temp=tempfile.TemporaryDirectory()
            self.storage_root=Path(self.storage_temp.name)
            self.addCleanup(self.storage_temp.cleanup)
        master_store=patch('backend.master.db_path',return_value=self.storage_root/'master.sqlite3')
        history_store=patch('backend.history.db_path',return_value=self.storage_root/'history.sqlite3')
        master_store.start();history_store.start()
        self.addCleanup(master_store.stop);self.addCleanup(history_store.stop)
        self.server,self.url=make_server()
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        code,html=self.call('GET','/')
        self.assertEqual(code,200)
        token=re.search('name="session" content="([^"]+)',html.decode())[1]
        self.h={'X-BillFlow':token,'Origin':self.url}
    def call(self,method,path,data=b'',headers=None):
        c=HTTPConnection(self.url[7:],timeout=90)
        c.request(method,path,data,headers or {})
        r=c.getresponse();out=(r.status,r.read());c.close()
        return out
    def test_guard(self):
        self.assertEqual(self.call('POST','/info')[0],403)
        self.assertEqual(self.call('POST','/info',headers=self.h)[0],200)
        self.assertEqual(self.call('GET','/../app.py')[0],404)
    def test_workflow(self):
        code,data=self.call('POST','/master.csv',(SAMPLES/'demo-master.csv').read_bytes(),self.h)
        self.assertEqual(code,200);d=json.loads(data)
        payload=json.dumps({'header':0,'mapping':d['guesses'][0]})
        code,_=self.call('POST','/apply',payload,self.h)
        self.assertEqual(code,200)
        code,data=self.call('POST','/sample20',b'',self.h)
        self.assertEqual(code,200)
        doc=json.loads(data)
        self.assertEqual(len(doc['rows']),20)
        self.assertEqual(len(doc['reports']),20)
        self.assertTrue(any(r['match']=='suggestion' for r in doc['reports']))
        doc.pop('page')
        code,data=self.call('POST','/csv',json.dumps(doc),self.h)
        self.assertEqual(code,200)
        self.assertEqual(len(data.decode('utf-8-sig').splitlines()),21)
    def test_auto_escalates_once_without_per_photo_confirmation(self):
        local=auto_doc()
        local['rows'][0]['confidence']['rate']=55
        paid=auto_doc()
        paid.update(method='GPT-6.1 Terra',cloud=True,page='image')
        with patch('backend.service.extract.extract',return_value=local), \
             patch('backend.service.cloud.configured',return_value=True), \
             patch('backend.service.cloud.extract',return_value=paid) as paid_read, \
             patch('backend.service.packs.apply'), \
             patch('backend.service.review.assess',return_value={'reports':[],'balance':{}}):
            code,data=self.call('POST','/read?engine=auto',b'image',self.h)
        self.assertEqual(code,200)
        result=json.loads(data)
        self.assertEqual(result['auto']['route'],'openai')
        self.assertEqual(paid_read.call_count,1)
    def test_auto_keeps_good_local_reading_without_cloud_call(self):
        local=auto_doc()
        with patch('backend.service.extract.extract',return_value=local), \
             patch('backend.service.cloud.configured',return_value=True), \
             patch('backend.service.cloud.extract') as paid_read, \
             patch('backend.service.packs.apply'), \
             patch('backend.service.review.assess',return_value={'reports':[],'balance':{}}):
            code,data=self.call('POST','/read?engine=auto',b'image',self.h)
        self.assertEqual(code,200)
        result=json.loads(data)
        self.assertEqual(result['auto']['route'],'local')
        paid_read.assert_not_called()
    def test_auto_keeps_clean_twenty_item_scan_local(self):
        local=auto_doc()
        local['rows']=[row() for _ in range(20)]
        for record in local['rows']:
            record['confidence']={key:95 for key in ('name','qty','rate','printed')}
        local['details']['photo_lines']=20
        with patch('backend.service.extract.extract',return_value=local), \
             patch('backend.service.cloud.configured',return_value=True), \
             patch('backend.service.cloud.extract') as paid_read, \
             patch('backend.service.packs.apply'), \
             patch('backend.service.review.assess',return_value={'reports':[{} for _ in range(20)],'balance':{}}):
            code,data=self.call('POST','/read?engine=auto',b'image',self.h)
        self.assertEqual(code,200)
        result=json.loads(data)
        self.assertEqual(len(result['rows']),20)
        self.assertEqual(result['auto']['route'],'local')
        paid_read.assert_not_called()
    def test_auto_uses_paid_fallback_for_quantity_mismatch(self):
        local=auto_doc()
        local['rows'][0]['values']['qty']='9'
        paid=auto_doc()
        with patch('backend.service.extract.extract',return_value=local), \
             patch('backend.service.cloud.configured',return_value=True), \
             patch('backend.service.cloud.extract',return_value=paid) as paid_read, \
             patch('backend.service.packs.apply'), \
             patch('backend.service.review.assess',return_value={'reports':[],'balance':{}}):
            code,data=self.call('POST','/read?engine=auto',b'image',self.h)
        self.assertEqual(code,200)
        result=json.loads(data)
        self.assertEqual(result['auto']['route'],'openai')
        self.assertIn('do not agree',result['auto']['reason'])
        paid_read.assert_called_once()
    def test_auto_keeps_low_confidence_batch_local_and_flags_it_for_review(self):
        local=auto_doc()
        for field in ('batch','pack','exp'):
            local['rows'][0]['confidence'][field]=20
        warnings={field:['Low OCR confidence'] for field in ('batch','pack','exp')}
        with patch('backend.service.extract.extract',return_value=local), \
             patch('backend.service.cloud.configured',return_value=True), \
             patch('backend.service.cloud.extract') as paid_read, \
             patch('backend.service.packs.apply'), \
             patch('backend.service.review.assess',side_effect=lambda doc,*args: {
                 'reports':[{'warnings':warnings}],
                 'balance':{}}):
            code,data=self.call('POST','/read?engine=auto',b'image',self.h)
        self.assertEqual(code,200)
        result=json.loads(data)
        self.assertEqual(result['auto']['route'],'local')
        for field in ('batch','pack','exp'):
            self.assertIn('Low OCR confidence',result['reports'][0]['warnings'][field])
        paid_read.assert_not_called()
    def test_auto_does_not_require_later_page_header(self):
        local=auto_doc()
        local['meta'].update(company='',invoice='')
        with patch('backend.service.extract.extract',return_value=local), \
             patch('backend.service.cloud.configured',return_value=True), \
             patch('backend.service.cloud.extract') as paid_read, \
             patch('backend.service.packs.apply'), \
             patch('backend.service.review.assess',return_value={'reports':[],'balance':{}}):
            code,data=self.call('POST','/read?engine=auto&page=2',b'image',self.h)
        self.assertEqual(code,200)
        self.assertEqual(json.loads(data)['auto']['route'],'local')
        paid_read.assert_not_called()
    def test_merge_route_returns_one_assessed_invoice(self):
        from backend import reference
        from test_merge import page
        pages=[page(1,total='20'),page(2,total='40',shows_total=True)]
        pages[1]['meta']={'company':'','invoice':'','month':''}
        code,data=self.call('POST','/merge',json.dumps({
            'pages':pages,'grand_total_page':None}),self.h)
        self.assertEqual(code,200)
        merged=json.loads(data)
        self.assertEqual(len(merged['rows']),2)
        self.assertEqual([r['page_number'] for r in merged['rows']],[1,2])
        self.assertEqual(merged['totals']['total'],'40')
        self.assertEqual(len(merged['reports']),2)
        headers={**self.h,'X-BillFlow-Supplier-Codes':'true'}
        code,data=self.call('POST','/pharmabytes',json.dumps(merged),headers)
        self.assertEqual(code,200)
        csv_text=json.loads(data)['csv']
        records=reference.inspect(csv_text.encode())
        self.assertFalse(records['errors'])
        self.assertEqual(len(records['records']),4)
        self.assertTrue(all(len(record)==34 for record in records['records']))
        self.assertEqual(self.call('POST','/history/record',json.dumps({
            'supplier':merged['meta']['company'],'invoice':merged['meta']['invoice'],
            'purchaseDate':merged['details']['purchase_date']}),self.h)[0],200)
        code,data=self.call('POST','/pharmabytes',json.dumps(merged),headers)
        self.assertEqual(code,422)
        self.assertTrue(json.loads(data)['needsDuplicateConfirmation'])
        headers['X-BillFlow-Duplicate']='confirm'
        self.assertEqual(self.call('POST','/pharmabytes',json.dumps(merged),headers)[0],200)
    def test_merge_route_requires_grand_total_page_when_ambiguous(self):
        from test_merge import page
        pages=[page(1,total='20',shows_total=False),page(2,total='40',shows_total=False)]
        code,data=self.call('POST','/merge',json.dumps({'pages':pages}),self.h)
        self.assertEqual(code,422)
        result=json.loads(data)
        self.assertTrue(result['needsGrandTotalPage'])
        self.assertEqual(result['candidatePages'],[1,2])
    def test_merge_route_blocks_an_invoice_with_a_missing_middle_page(self):
        from test_merge import page
        pages=[page(n,total='120' if n==6 else '20',shows_total=n==6,page_count=6)
               for n in (1,2,4,5,6)]
        code,data=self.call('POST','/merge',json.dumps({'pages':pages}),self.h)
        self.assertEqual(code,400)
        self.assertRegex(json.loads(data)['error'],'page numbers|every page')
    def test_missing_middle_page_without_page_numbers_fails_total_check(self):
        from test_merge import page
        pages=[page(n,total='120' if n==6 else '20',shows_total=n==6,page_count=None)
               for n in (1,2,4,5,6)]
        for item in pages:
            item['details'].pop('page_number')
            item['details'].pop('page_count')
        code,data=self.call('POST','/merge',json.dumps({'pages':pages}),self.h)
        self.assertEqual(code,200)
        headers={**self.h,'X-BillFlow-Supplier-Codes':'true'}
        code,data=self.call('POST','/pharmabytes',json.dumps(json.loads(data)),headers)
        self.assertEqual(code,400)
        self.assertIn('differ from the invoice',json.loads(data)['error'])
    def test_auto_keeps_local_reading_when_paid_fallback_is_unavailable(self):
        local=auto_doc()
        local['rows'][0]['confidence']['rate']=55
        with patch('backend.service.extract.extract',return_value=local), \
             patch('backend.service.cloud.configured',return_value=False), \
             patch('backend.service.cloud.extract') as paid_read, \
             patch('backend.service.packs.apply'), \
             patch('backend.service.review.assess',return_value={'reports':[],'balance':{}}):
            code,data=self.call('POST','/read?engine=auto',b'image',self.h)
        self.assertEqual(code,200)
        result=json.loads(data)
        self.assertEqual(result['auto']['route'],'local')
        self.assertIn('not configured',result['auto']['message'])
        paid_read.assert_not_called()
    def test_auto_reports_paid_failure_and_keeps_local_reading(self):
        local=auto_doc()
        local['rows'][0]['confidence']['rate']=55
        with patch('backend.service.extract.extract',return_value=local), \
             patch('backend.service.cloud.configured',return_value=True), \
             patch('backend.service.cloud.extract',side_effect=ValueError('quota unavailable')), \
             patch('backend.service.packs.apply'), \
             patch('backend.service.review.assess',return_value={'reports':[],'balance':{}}):
            code,data=self.call('POST','/read?engine=auto',b'image',self.h)
        self.assertEqual(code,200)
        result=json.loads(data)
        self.assertEqual(result['auto']['route'],'local')
        self.assertIn('quota unavailable',result['auto']['message'])
    def test_auto_rejects_small_photo_without_paid_fallback(self):
        with patch('backend.service.extract.extract',
                   side_effect=ImageQualityError('Photo too small. Retake the photo.')), \
             patch('backend.service.cloud.configured',return_value=True), \
             patch('backend.service.cloud.extract') as paid_read:
            code,data=self.call('POST','/read?engine=auto',b'image',self.h)
        self.assertEqual(code,400)
        self.assertIn(b'Retake the photo',data)
        paid_read.assert_not_called()
    def test_add_master_item_route(self):
        code,data=self.call('POST','/master.csv',(SAMPLES/'demo-master.csv').read_bytes(),self.h)
        self.assertEqual(code,200)
        preview=json.loads(data)
        code,data=self.call('POST','/apply',json.dumps({
            'header':0,'mapping':preview['guesses'][0]}),self.h)
        self.assertEqual(code,200)
        initial_count=json.loads(data)['count']
        code,data=self.call('POST','/master/add',json.dumps({
            'name':'New Product','code':'900001','pack':'10 TAB','hsn':'001234'}),self.h)
        self.assertEqual(code,200)
        self.assertEqual(json.loads(data)['count'],initial_count+1)
        values=dict.fromkeys(FIELDS,'')
        values.update(name='New Product',pack='10TAB',hsn='001234')
        code,data=self.call('POST','/check',json.dumps({'rows':[{'values':values}]}),self.h)
        self.assertEqual(code,200)
        self.assertEqual(json.loads(data)[0]['match'],'suggestion')
        code,data=self.call('POST','/master/add',json.dumps({
            'name':'New Product','code':'900001','pack':'10 TAB','hsn':'001234'}),self.h)
        self.assertEqual(code,400)
    def test_master_catalog_and_additions_survive_server_restart(self):
        source=b'Product Name,Item Code,Pack,HSN\nWidget,000067,10 TAB,12345678\n'
        code,data=self.call('POST','/master.csv',source,self.h)
        self.assertEqual(code,200)
        preview=json.loads(data)
        code,data=self.call('POST','/apply',json.dumps({
            'header':0,'mapping':preview['guesses'][0]}),self.h)
        self.assertEqual(code,200)
        code,data=self.call('POST','/master/add',json.dumps({
            'name':'New Widget','code':'000099','pack':'20 TAB','hsn':'12345678'}),self.h)
        self.assertEqual(code,200)
        second=LocalServer()
        second.storage_root=self.storage_root
        second.setUp()
        self.addCleanup(second.doCleanups)
        self.assertEqual(json.loads(second.call('POST','/info',headers=second.h)[1])['count'],2)
        values=dict.fromkeys(FIELDS,'')
        values.update(name='Widget',pack='10TAB',hsn='12345678',batch='NEWBATCH')
        code,data=second.call('POST','/check',json.dumps({'rows':[{'values':values}]}),second.h)
        self.assertEqual(code,200)
        self.assertEqual(json.loads(data)[0]['master_code'],'000067')
    def test_batch_master_route_skips_existing_and_confirms_new(self):
        source=b'Product Name,Item Code,Pack,HSN,Batch\nK GEM TAB,000067,15TAB,30049099,ZADA2614\n'
        code,data=self.call('POST','/master.csv',source,self.h)
        self.assertEqual(code,200)
        preview=json.loads(data)
        self.assertEqual(preview['guesses'][0]['batch'],4)
        code,data=self.call('POST','/apply',json.dumps({
            'header':0,'mapping':preview['guesses'][0]}),self.h)
        self.assertEqual(code,200)
        self.assertTrue(json.loads(data)['has_batch'])
        values=dict.fromkeys(FIELDS,'')
        values.update(name='K GEM TAB',pack='15TAB',batch='ZADA2614',hsn='30049099')
        code,data=self.call('POST','/check',json.dumps({'rows':[{'values':values}]}),self.h)
        self.assertEqual(code,200)
        self.assertEqual(json.loads(data)[0]['match'],'suggestion')
        duplicate={'name':'K GEM TAB','code':'000067','pack':'15 TAB',
                   'hsn':'30049099','batch':'ZADA2614'}
        self.assertEqual(self.call('POST','/master/add',json.dumps(duplicate),self.h)[0],400)
        duplicate['batch']='ZADA9999'
        code,data=self.call('POST','/master/add',json.dumps(duplicate),self.h)
        self.assertEqual(code,200)
        self.assertTrue(json.loads(data)['has_batch'])
if __name__=='__main__':unittest.main()
