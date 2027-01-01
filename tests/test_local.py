import unittest,io,threading,csv,json,re
from http.client import HTTPConnection
from pathlib import Path
import openpyxl
from backend.master import Master
from backend.service import make_server
from backend.extract import metadata, FIELDS, header
from backend.review import check,review_csv
from backend.vision import read_image
from benchmark import SAMPLES

def row(**kwargs):
    data=dict.fromkeys(FIELDS,'')
    data.update(name='Test Product',pack='10TAB',batch='AB25',exp='12-29',qty='10',rate='5.00',discount='10',printed='45.00',gst='5',hsn='001234')
    data.update(kwargs)
    return dict(values=data)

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
        self.assertEqual(m.suggest(row()['values'])['match'],'ambiguous')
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
        self.assertEqual(m.suggest(missing_batch['values'])['match'],'verify batch')
        missing=row(name='K GEM TAB',pack='15TAB',batch='ZADA9999',hsn='30049099')
        self.assertEqual(m.suggest(missing['values'])['match'],'new batch')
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
    def test_label_order(self):
        words=[dict(x=i*100,w=45,h=10,t=t) for i,t in enumerate('HSN Product Name Batch Exp Qty MRP Rate GST Amount'.split())]
        self.assertEqual([a[1] for a in header(words)],['hsn','name','batch','exp','qty','mrp','rate','gst','printed'])
    def test_metadata(self):
        lines=[[dict(t=t,x=i*100) for i,t in enumerate(s.split())] for s in ['Test Pharma No. INV-004Z','24Dec 2026']]
        self.assertEqual(metadata(lines,1000),dict(company='Test Pharma',invoice='INV-004Z',month='12-2026'))

class LocalServer(unittest.TestCase):
    def setUp(self):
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
