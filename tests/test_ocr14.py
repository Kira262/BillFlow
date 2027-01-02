"""No keys, customer data, external requests or disk exports."""
import csv
import io
import json
import os
from unittest import TestCase
from unittest.mock import patch

from backend import cloud, dates, pharmabytes, reference, review
from backend.master import Master
from test_export import sample
import test_local


def mock_scan():
    d = sample()
    header = dict.fromkeys(cloud.HEADER,'')
    header.update(company='Lab',invoice='007',bill_label_and_date='Bill Date 23/11/26',
                  purchase_label_and_date='Pur Date 01/12/26')
    headings = dict.fromkeys(cloud.FIELDS,'')
    headings.update(name='Item',exp='Exp.')
    totals = dict.fromkeys(cloud.FOOTER,'')
    totals.update(d['totals'])
    item = dict.fromkeys(cloud.FIELDS,'')
    item.update(d['rows'][0]['values'])
    item['exp'] = 'Jun 2028'
    item['uncertain_fields'] = []
    return dict(header=header,items=[item],totals=totals,headings=headings)


def mock_response(connection, result, finish='stop'):
    res = connection.return_value.getresponse.return_value
    res.status = 200
    res.read.return_value = json.dumps({'choices':[dict(
        message={'content':json.dumps(result)},finish_reason=finish)]}).encode()
    return res


class Dates(TestCase):
    def test_both_paths_preserve_actual_purchase_day_and_month_only_expiry(self):
        doc=cloud.parse(mock_scan())
        for purchase,expected in [('01/12/26','01-12-2026'),('2028-02-29','29-02-2028'),
                                  ('4 Jan 2027','04-01-2027'),('8.11.26','08-11-2026')]:
            doc['details']['purchase_date']=purchase
            for expiry in ('06-28','06/2028','Jun-28','2028-06','01/06/2028'):
                doc['rows'][0]['values']['exp']=expiry
                saved=review.review_csv(doc, Master())
                parsed=pharmabytes.from_review(saved)
                self.assertEqual(parsed['details']['purchase_date'],expected)
                self.assertEqual(parsed['details']['bill_date'],'23/11/26')
                direct=pharmabytes.draft(doc)
                self.assertEqual(direct,pharmabytes.draft(parsed))
                records=reference.inspect(direct['csv'].encode())
                self.assertFalse(records['errors'])
                h,t,f=records['records']
                self.assertEqual(h[3],expected)
                self.assertEqual([h[9],t[9],f[9]],['','01-06-2028',''])
                self.assertEqual(t[3],'00011')
                self.assertTrue(all(len(row)==34 for row in (h,t,f)))

    def test_missing_or_invalid_purchase_does_not_fall_back(self):
        for text in ('','11-26','2026-11','31-11-26','29-02-2027'):
            doc=sample()
            doc['details']['purchase_date']=text
            with self.assertRaisesRegex(ValueError,'purchase date'):
                pharmabytes.draft(doc)

    def test_labelled_purchase_only(self):
        find=dates.find_purchase_date
        self.assertEqual(find(['Bill Date 01/12/26 Pur. Dt: 6-12-26 Due Date 30/12/26']),'6-12-26')
        self.assertEqual(find(['Entry Date 3 Jan 2027']),'3 Jan 2027')
        self.assertEqual(find(['Date 29/12/26 Bill Date 22/12/26'],screen=True),'29/12/26')
        self.assertEqual(find(['Date 29/12/26 Bill Date 22/12/26']),'')
        self.assertEqual(find(['Purchase Date 12-26','Due Date 29-12-2026']),'')
        self.assertEqual(find(['Pur Date 3/11/26','Purchase Date 4/11/26']),'')

    def test_conflicting_dates_in_one_review(self):
        doc=cloud.parse(mock_scan())
        buf=io.StringIO(review.review_csv(doc,Master()).decode('utf-8-sig'))
        record=next(csv.DictReader(buf))
        stream=io.StringIO()
        writer=csv.DictWriter(stream,fieldnames=record)
        writer.writeheader()
        writer.writerow(record)
        writer.writerow(dict(record,purchase_date='02/12/26'))
        with self.assertRaisesRegex(ValueError,'matching header'):
            pharmabytes.from_review(stream.getvalue().encode())

    def test_old_reviews_prompt_without_editing(self):
        srv=test_local.LocalServer()
        srv.setUp()
        self.addCleanup(srv.doCleanups)
        doc=cloud.parse(mock_scan())
        doc['details']={}
        raw=review.review_csv(doc,Master())
        def convert(**extra):
            status,body=srv.call('POST','/convert-review',raw,{**srv.h,**extra})
            return status,json.loads(body)
        status,result=convert()
        self.assertEqual(status,422)
        self.assertTrue(result['needsBillDate'] and result['needsPurchaseDate'])
        headers={'X-BillFlow-Date':'23/11/2026','X-BillFlow-Supplier-Codes':'true'}
        self.assertEqual(convert(**headers)[0],422)
        headers['X-BillFlow-Purchase']='31-11-2026'
        self.assertEqual(convert(**headers)[0],400)
        headers['X-BillFlow-Purchase']='28-11-2026'
        status,result=convert(**headers)
        self.assertEqual(status,200)
        self.assertEqual(reference.load(result['csv'].encode())[0][3],'28-11-2026')
        self.assertEqual(convert()[0],422)


class Cloud(TestCase):
    def test_total_and_printed_page_labels_are_retained(self):
        data=mock_scan()
        data['header']['grand_total_label']='Grand Total'
        data['header']['page_label']='Page No: 2 of 6'
        doc=cloud.parse(data)
        self.assertTrue(doc['details']['shows_grand_total'])
        self.assertEqual(doc['details']['page_number'],2)
        self.assertEqual(doc['details']['page_count'],6)

    def test_uncertain_fields_are_retained_and_flagged(self):
        data=mock_scan()
        data['items'][0]['uncertain_fields']=['batch','printed']
        doc=cloud.parse(data)
        self.assertEqual(doc['rows'][0]['uncertain_fields'],['batch','printed'])
        warnings=review.check(doc['rows'],Master())[0]['warnings']
        for key in ('batch','printed'):
            self.assertIn('Cloud model marked this field visually uncertain',warnings[key])

    def test_uncertain_fields_reject_unknown_and_duplicate_keys(self):
        for fields in (['not-a-field'],['batch','batch']):
            data=mock_scan()
            data['items'][0]['uncertain_fields']=fields
            with self.assertRaises(ValueError):
                cloud.parse(data)

    def test_dates_never_derived_from_expiry(self):
        data=mock_scan()
        data['header'].update(bill_label_and_date='Due date 01/12/26',
                              purchase_label_and_date='Bill date 01/12/26')
        data['items'][0]['exp']='xx/29'
        doc=cloud.parse(data)
        self.assertFalse(doc['details']['purchase_date'] or doc['details']['bill_date'])
        self.assertIn('exp',review.check(doc['rows'],Master())[0]['warnings'])

    @patch.dict(os.environ,OPENAI_API_KEY='')
    @patch('backend.cloud.HTTPSConnection')
    def test_missing_key(self,connection):
        with self.assertRaisesRegex(ValueError,'OPENAI_API_KEY'):
            cloud.extract(b'')
        connection.assert_not_called()

    @patch('backend.cloud.HTTPSConnection')
    def test_failures_are_safe(self,connection):
        res=mock_response(connection,mock_scan(),'length')
        with self.assertRaisesRegex(ValueError,'Incomplete'):
            cloud.request_ocr('x','secret')
        res.status=429
        with self.assertRaisesRegex(ValueError,'429'):
            cloud.request_ocr('x','secret')
        res.status=200
        res.read.return_value=b'broken'
        with self.assertRaisesRegex(ValueError,'Incomplete'):
            cloud.request_ocr('x','secret')
        self.assertEqual(connection.call_count,3)
        data=mock_scan()
        data['items'][0]['qty']=7
        with self.assertRaises(ValueError):
            cloud.parse(data)

    @patch.dict(os.environ,OPENAI_API_KEY='fictional-test-token')
    @patch('backend.cloud.HTTPSConnection')
    def test_explicit_upload_only(self,connection):
        srv=test_local.LocalServer()
        srv.setUp()
        self.addCleanup(srv.doCleanups)
        def post(route,body,consent=False,extra=None):
            headers=dict(srv.h)
            headers.update(extra or {})
            if consent:headers['X-BillFlow-Cloud']='confirm'
            status,data=srv.call('POST',route,body,headers)
            self.assertNotIn(b'fictional-test-token',data)
            return status,json.loads(data)
        image=(test_local.SAMPLES/'sample-20-1.png').read_bytes()
        self.assertTrue(post('/info',b'')[1]['openai'])
        self.assertEqual(post('/read?engine=openai',image)[0],403)
        self.assertEqual(post('/sample20?engine=openai',b'',True)[0],403)
        self.assertEqual(post('/read?engine=openai',b'invalid',True)[0],400)
        connection.assert_not_called()
        mock_response(connection,mock_scan())
        status,doc=post('/read?engine=openai&turn=1',image,True)
        self.assertEqual(status,200)
        self.assertTrue(doc['cloud'])
        self.assertEqual(doc['turn'],1)
        self.assertEqual(doc['rows'][0]['values']['exp'],'06-28')
        self.assertEqual(doc['rows'][0]['original']['exp'],'Jun 2028')
        self.assertEqual(len(doc['reports']),1)
        args=connection.return_value.request.call_args.args
        self.assertEqual(args[:2],('POST','/v1/chat/completions'))
        request=json.loads(args[2])
        self.assertEqual(request['model'],'gpt-6.1-terra')
        self.assertFalse(request['store'])
        self.assertEqual(request['reasoning_effort'],'low')
        self.assertNotIn('temperature',request)
        self.assertTrue(request['response_format']['json_schema']['strict'])
        self.assertIn('data:image/jpeg;base64,',request['messages'][1]['content'][0]['image_url']['url'])
        self.assertEqual(post('/pharmabytes',json.dumps(doc),False,
                              {'X-BillFlow-Supplier-Codes':'true'})[0],200)
        connection.assert_called_once()
