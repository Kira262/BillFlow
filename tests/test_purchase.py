"""Synthetic checks for purchase review and H/T/F reference inspection."""
import csv
import io
from pathlib import Path
import unittest
from backend import extract, headings, reference, review, money
from backend.master import Master

PRINT = 'Rack|Mfac|Item|Pack|Batch No|Exp|Qty|Sch|Sch Amt|Disc %|P. Rate|S. Rate|MRP|GST %|Amount'
SCREEN = 'Item|Item HSN Code|Batch|Exp.|Qty|Sch|Rpl|MRP|Old MRP|Pur Rt.|Sale Rate|ScD|D%|CGST|SGST|IGST'
SAMPLE = Path(__file__).resolve().parents[1]/'samples'/'reference-34.csv'

def words(groups,y=10):
    return [dict(x=150*i+40*j,t=k,w=36,h=18,y=y,c=98)
            for i,phrase in enumerate(groups.split('|')) for j,k in enumerate(phrase.split())]

def line(**values):
    v=dict.fromkeys(headings.FIELDS,'')
    v.update(name='Alpha CV 5',batch='00A',pack='10TAB',qty='5',rate='10.000',discount='10',exp='04-28')
    v.update(values)
    return {'values':v}

def encode(rows):
    buffer=io.StringIO(newline='')
    csv.writer(buffer).writerows(rows)
    return buffer.getvalue().encode('utf-8-sig')

class Headings(unittest.TestCase):
    def test_print(self):
        self.assertEqual([k for _,k in extract.header(words(PRINT))],
            'rack manufacturer name pack batch exp qty scheme scheme_amount discount rate sale_rate mrp gst printed'.split())

    def test_screen(self):
        self.assertEqual([k for _,k in extract.header(words(SCREEN))],
            'name hsn batch exp qty scheme rpl mrp old_mrp rate sale_rate scd discount cgst sgst igst'.split())

    def test_moved_and_missing(self):
        anchors=extract.header(words('Item|Batch|Qty|Sch|Sch Amt|S. Rate|P. Rate|NewCol|IGST'))
        row=extract.map_line(words('ALPHA|00023|3|||51.00|27.01|x|5'),anchors)
        self.assertEqual(row['values']['scheme'],'')
        self.assertEqual(row['values']['scheme_amount'],'')
        self.assertEqual(row['values']['sale_rate'],'51.00')
        self.assertEqual(row['values']['rate'],'27.01')
        self.assertEqual(row['values']['batch'],'00023')
        self.assertEqual(row['values']['igst'],'5')
        self.assertEqual(row['values']['gst'],'')
        self.assertEqual(row['unmapped'][0]['text'],'x')

    def test_unverified_duplicate(self):
        axes=extract.header(words('Item|Batch|Qty|Rate|Rate|MRP'))
        row=extract.map_line(words('Alpha|00B|5|21|19|35'),axes)
        self.assertEqual(row['values']['rate'],'')
        self.assertEqual([x['text'] for x in row['unmapped']],['21','19'])

    def test_wrapped_labels(self):
        cols=headings.specs(['Item','Item HSN\nCode','Old\nMRP','Sch Amt'],[0,80,120,150,190])
        self.assertEqual([c['key'] for c in cols],['name','hsn','old_mrp','scheme_amount'])

    def test_repeated_and_total(self):
        lines=[words('TEST|00AB|05-28|10|100.000|20.000|5.00',i*22) for i in range(1,41)]
        lines.insert(20,words(PRINT,450))
        lines.append(words('TOTAL|400|0.00|0.00|0.00',925))
        self.assertEqual(len(extract.candidates(lines,0)),40)

class Purchase(unittest.TestCase):
    def test_decimal_and_negative(self):
        self.assertEqual(money.number('.36'),money.D('0.36'))
        self.assertEqual(money.number('1,01,020.05'),money.D('101020.05'))
        self.assertIsNone(money.number('-10'))
        self.assertIsNone(money.number('1e50'))
        self.assertIsNone(money.number('NaN'))
        self.assertIsNone(money.number('1,2'))

    def test_totals(self):
        items=[line(igst='5',sale_rate='16.12'),line(batch='00B',igst='5')]
        bill=dict(cgst='0',sgst='0',igst='4.50',adjustment='-.50',total='94',tds='1',payable='93')
        b=money.compute(items,bill)
        self.assertFalse(b['warnings'])
        self.assertEqual(b['amounts']['payable'],'93.00')
        self.assertEqual(b['amounts']['difference'],'0.00')
        self.assertEqual(money.compute(items,dict(bill,total='93.90'))['amounts']['difference'],'0.10')
        self.assertNotIn('total',money.compute(items,dict(bill,cgst=''))['amounts'])

    def test_half_up_and_conflict(self):
        b=money.compute([line(qty='1',rate='1.05',discount='10')],{})
        self.assertEqual(b['amounts']['taxable'],'0.95')
        r=review.check([line(gst='5',sgst='2.5',cgst='2.5',igst='5')],Master())[0]
        self.assertIn('gst',r['warnings'])
        self.assertIn('igst',r['warnings'])

    def test_scheme_kept(self):
        d=dict(meta=dict(company='Example',invoice='01',month='07-2026'),
               rows=[line(scheme='1',scheme_amount='4.00',scd='.00',sale_rate='15.00')])
        self.assertFalse(review.assess(d,Master())['balance']['amounts'])
        exported=next(csv.DictReader(io.StringIO(review.review_csv(d,Master()).decode('utf-8-sig'))))
        self.assertEqual([exported[k] for k in ('scheme','scheme_amount','scd','rate','sale_rate','status')],
                         ['1','4.00','.00','10.000','15.00','REVIEW ONLY'])

    def test_original_and_correction(self):
        rec=line()
        rec['original']={'batch':'O0A','exp':'04/28'}
        doc=dict(meta=dict(company='Example',invoice='01A',month='04-2026'),rows=[rec],
                 details=dict(bill_date='26/05/26'))
        data=next(csv.DictReader(io.StringIO(review.review_csv(doc,Master()).decode('utf-8-sig'))))
        self.assertEqual(data['batch'],'00A')
        self.assertIn('O0A',data['original_cells'])
        self.assertIn('bill date',data['bill_warnings'])

class Reference(unittest.TestCase):
    def setUp(self):
        self.data=SAMPLE.read_bytes()
        self.rows=reference.load(self.data)

    def test_valid(self):
        r=reference.inspect(self.data)
        self.assertFalse(r['errors']+r['warnings'])
        self.assertEqual(r['amounts']['total'],'189.00')
        self.assertEqual(r['records'][1][3],'00011')
        self.assertEqual(r['records'][1][5],'Example, CV 10')
        self.assertTrue(all(len(row)==34 for row in r['labels'].values()))

    def test_shape_and_order(self):
        for content in (b'',b'H,1.0,4',encode(self.rows[:1]+self.rows[-1:]),encode(self.rows[::-1]),self.data+self.data):
            with self.assertRaises(ValueError):reference.inspect(content)

    def test_foot_and_discount(self):
        self.rows[-1][23]='199.00'
        self.rows[1][23]='1.00'
        r=reference.inspect(encode(self.rows))
        self.assertGreaterEqual(len(r['errors']),3)

    def test_hsn_and_blank_zero(self):
        self.rows[1][26]='12345678 12%'
        self.rows[1][10]=''
        r=reference.inspect(encode(self.rows))
        self.assertEqual(len(r['warnings']),2)
        self.assertEqual(r['amounts']['total'],'189.00')

    def test_invalid_quantity(self):
        self.rows[1][20]=''
        with self.assertRaisesRegex(ValueError,'T21'):reference.inspect(encode(self.rows))

if __name__=='__main__':unittest.main()
