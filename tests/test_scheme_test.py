"""Exercise the optional scheme/free test conversion using fictional values."""
from copy import deepcopy
import json
import unittest
from backend import pharmabytes as pb, reference, review
from backend.master import Master
from backend.cloud import parse
from test_ocr14 import mock_scan
import test_local


def invoice(**fields):
    doc=parse(mock_scan())
    row=doc['rows'][0]['values']
    row.update(fields)
    # Caller sets footer when changing the taxable basis.
    return doc


class Schemes(unittest.TestCase):
    def check_draft(self, doc):
        original=deepcopy(doc)
        with self.assertRaisesRegex(ValueError,'Confirm'):
            pb.draft(doc)
        out=pb.draft(doc,True)
        self.assertTrue(out['schemeTest'])
        self.assertEqual(doc,original)
        saved=review.review_csv(doc,Master())
        self.assertEqual(out,pb.draft(pb.from_review(saved),True))
        r=reference.inspect(out['csv'].encode())
        self.assertFalse(r['errors'])
        self.assertTrue(all(len(a)==34 for a in r['records']))
        return r['records']

    def test_single_flat_scheme(self):
        doc=invoice(scheme_amount='10',printed='171')
        doc['totals'].update(cgst='4.28',sgst='4.28',total='179.56')
        h,t,f=self.check_draft(doc)
        self.assertEqual([t[20],t[21],t[22],t[23],t[27]],['2','0','14.5','29','171'])
        self.assertEqual(f[23],'179.56')

    def test_percentage_and_free(self):
        doc=invoice(scd='5%',free_qty='1',printed='171')
        doc['totals'].update(cgst='4.28',sgst='4.28',total='179.56')
        h,t,f=self.check_draft(doc)
        self.assertEqual(t[20:24],['2','1','14.5','29'])
        self.assertEqual(t[9],'01-06-2028')

    def test_free_only(self):
        d=invoice(free_qty='3',printed='180')
        _,t,_=self.check_draft(d)
        self.assertEqual(t[20:24],['2','3','10','20'])

    def test_multiple_scheme_fields_are_not_added_or_cleared(self):
        import csv,io
        for values in (
            {'scheme':'5','scheme_amount':'10','scd':'5'},
            {'scheme':'10+1','scheme_amount':'10','scd':'5%'},
            {'scheme':'12','scheme_amount':'3.75','scd':'2.4','free_qty':'2'},
        ):
            with self.subTest(values=values):
                doc=invoice(printed='171',**values)
                doc['totals'].update(cgst='4.28',sgst='4.28',total='179.56')
                _,t,_=self.check_draft(doc)
                self.assertEqual(t[22:24],['14.5','29'])
                self.assertEqual(t[27],'171')
                self.assertEqual(t[21],values.get('free_qty','0'))
                saved=next(csv.DictReader(io.StringIO(review.review_csv(doc,Master()).decode('utf-8-sig'))))
                for key,value in values.items():self.assertEqual(saved[key],value)
                self.assertEqual(review.assess(doc,Master())['balance']['amounts']['taxable'],'171.00')

    def test_already_reflected_scheme_does_not_double_discount(self):
        doc=invoice(scheme='1',scheme_amount='9',scd='2',printed='180')
        _,t,_=self.check_draft(doc)
        self.assertEqual(t[22:24],['10','20'])
        self.assertEqual(t[27],'180')

    def test_precision(self):
        d=invoice(qty='100',rate='100',discount='0',scheme_amount='1.23',printed='9998.77')
        d['totals'].update(cgst='249.97',sgst='249.97',total='10498.71')
        _,t,f=self.check_draft(d)
        self.assertEqual(t[22:24],['0.0123','1.23'])
        self.assertEqual(f[20],'0.0123')

    def test_malformed_or_unreconciled(self):
        for changes in ({'scheme_amount':'10','printed':''},
                        {'scheme_amount':'10','printed':'201'},
                        {'scheme_amount':'10','printed':'-1'},
                        {'scheme_amount':'10','printed':'170.999'},
                        {'free_qty':'1','printed':'179'},
                        {'free_qty':'-1','printed':'180'},
                        {'free_qty':'0.0001','printed':'180'}):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    pb.draft(invoice(**changes),True)

    def test_confirmation_not_stored_and_both_routes(self):
        doc=invoice(scheme='5',scheme_amount='10',scd='2',printed='171')
        doc['totals'].update(cgst='4.28',sgst='4.28',total='179.56')
        srv=test_local.LocalServer()
        srv.setUp()
        self.addCleanup(srv.doCleanups)
        saved=review.review_csv(doc,Master())
        for route,body in (('/pharmabytes',json.dumps(doc)),('/convert-review',saved)):
            status,result=srv.call('POST',route,body,srv.h)
            self.assertEqual(status,422)
            self.assertTrue(json.loads(result)['needsSchemeTest'])
            status,result=srv.call('POST',route,body,dict(srv.h,**{
                'X-BillFlow-Scheme-Test':'confirm','X-BillFlow-Supplier-Codes':'true'}))
            self.assertEqual(status,200)
            self.assertTrue(json.loads(result)['schemeTest'])
            status,_=srv.call('POST',route,body,srv.h)
            self.assertEqual(status,422)
