"""Offline regression cases for physical rows, strict line slots and export safety."""
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch
from PIL import Image,ImageDraw
from backend import cloud,cellscan,pharmabytes,review
from backend.master import Master
from test_ocr14 import mock_scan, mock_response


def fixture(count=14):
    item=mock_scan()
    item['items']=[dict(item['items'][0],name='EXAMPLE',batch=f'AB{i:03}',printed='180') for i in range(count)]
    item['header']['gross_subtotal']=str(count*200)
    item['totals'].update(total=str(count*189),cgst=str(count*4.5),sgst=str(count*4.5))
    return item


def grid():
    im=Image.new('RGB',(900,540),'white')
    pen=ImageDraw.Draw(im)
    for y in (100,124):
        pen.rectangle((0,y,899,y+1),fill='black')
    for x in range(10,900,80):
        pen.line((x,100,x,470),fill='black',width=2)
    for y in [108]+[132+20*i for i in range(14)]:
        for x in range(20,890,16):
            pen.rectangle((x,y,x+4,y+8),fill='black')
    return im


class PhysicalRows(TestCase):
    def test_real_geometry(self):
        im=grid()
        table=cellscan.locate(im)
        self.assertEqual(table.count,14)
        self.assertTrue(all(len(r)==12 for r in table.limits))
        numbered=cellscan.numbered(im,table)
        self.assertGreater(numbered.height,im.height)
        self.assertEqual(im.size,(900,540))
        self.assertIsNone(cellscan.locate(Image.new('RGB',im.size,'white')))

    @patch('backend.cloud.HTTPSConnection')
    def test_fixed_slots_order_and_single_request(self,conn):
        data=fixture()
        data['items']={f'R{i:02}':data['items'][i-1] for i in range(14,0,-1)}
        mock_response(conn,data)
        doc=cloud.parse(cloud.request_ocr('image','key',14,True),14)
        self.assertEqual(doc['rows'][0]['values']['batch'],'AB000')
        conn.return_value.request.assert_called_once()
        body=json.loads(conn.return_value.request.call_args.args[2])
        schema=body['response_format']['json_schema']['schema']
        self.assertEqual(len(schema['properties']['items']['required']),14)
        self.assertIn('line',schema['$defs'])
        self.assertIn('uncertain_fields',schema['$defs']['line']['required'])
        del data['items']['R07']
        with self.assertRaises(ValueError):
            cloud.parse(data,14)

    def test_no_ordinal_join(self):
        full=cloud.parse(fixture())
        remote=deepcopy(full)
        remote['rows'][0]['uncertain_fields']=['batch']
        remote['rows'].pop(5)
        remote['rows'].pop(8)
        remote['rows'][5]['values']['qty']='501'
        table=cellscan.locate(grid())
        local={k:full[k] for k in ('rows','layout','fields','head')}
        self.assertTrue(cellscan.reconcile(remote,None,table,local))
        self.assertEqual([r['values']['batch'] for r in remote['rows']],[f'AB{i:03}' for i in range(14)])
        self.assertEqual(remote['rows'][6]['values']['qty'],'2')
        self.assertEqual(remote['rows'][6]['cloud_original']['batch'],'AB006')
        self.assertEqual(remote['rows'][0]['uncertain_fields'],['batch'])
        self.assertNotIn('cloud_original',remote['rows'][5])

    def test_wrong_footer_never_promotes(self):
        remote=cloud.parse(fixture())
        remote['totals']['total']='2'
        before=deepcopy(remote)
        self.assertFalse(cellscan.reconcile(remote,None,cellscan.locate(grid()),cloud.parse(fixture())))
        self.assertEqual(remote,before)

    def test_scheme_arithmetic(self):
        v=dict(qty='20',rate='10',discount='10',scheme_amount='30',printed='153')
        self.assertTrue(cellscan.supported(v))
        self.assertFalse(cellscan.supported(dict(v,printed='180')))
        self.assertFalse(cellscan.supported(dict(v,qty='')))

    def test_export_guard_and_rounding(self):
        doc=cloud.parse(fixture())
        doc['rows'][3]['values']['qty']='7'
        with self.assertRaisesRegex(ValueError,'lines 4'):
            pharmabytes.draft(doc)
        saved=review.review_csv(doc,Master())
        with self.assertRaisesRegex(ValueError,'lines 4'):
            pharmabytes.draft(pharmabytes.from_review(saved))
        doc['rows'][3]['values']['qty']='2'
        doc['rows'].pop()
        with self.assertRaisesRegex(ValueError,'differ'):
            pharmabytes.draft(doc)
        doc=cloud.parse(fixture())
        doc['totals']['total']='2646.11'
        self.assertIn('-0.11',' '.join(pharmabytes.draft(doc)['warnings']))

    def test_mismatched_review_and_edited_source(self):
        saved=review.review_csv(cloud.parse(fixture()),Master())
        import io
        photo=io.BytesIO()
        grid().resize((1800,1080)).save(photo,format='PNG')
        with patch('backend.vision.engine',return_value='mock'),patch.object(cellscan,'top_fields',return_value=(
            dict(company='Wrong supplier',invoice='not-the-same'),{})),patch.object(cloud,'request_ocr') as paid:
            with self.assertRaisesRegex(ValueError,'match'):
                cellscan.recheck(photo.getvalue(),saved)
            doc=cloud.parse(fixture())
            doc['rows'][2]['values']['rate']='50'
            with self.assertRaisesRegex(ValueError,'edits'):
                cellscan.recheck(photo.getvalue(),review.review_csv(doc,Master()))
            paid.assert_not_called()
