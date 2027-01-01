from copy import deepcopy
from unittest import TestCase
from backend import cloud, linecheck, review
from backend.master import Master
from test_ocr14 import mock_scan


class ColumnCheck(TestCase):
    def test_shift_preserves_values(self):
        data = mock_scan()
        data['header']['gross_subtotal'] = '750'
        data['items'] = [dict(data['items'][0], scheme='10.00', scheme_amount='100',
                              printed=p) for p in ('180','300','190','210')]
        doc = cloud.parse(data)
        original = deepcopy(doc)
        out = review.assess(doc, Master())
        self.assertEqual(doc, original)
        self.assertIn('4 lines have Sch', out['balance']['warnings'][0])
        self.assertIn('800.00',out['balance']['warnings'][1])
        self.assertIn('exceeds',str(out['reports'][3]['warnings']['qty']))
        self.assertIn('Ordinary discount',str(out['reports'][2]['warnings']['printed']))
        self.assertFalse(linecheck.copied_columns(doc['rows'][:2]))
        for row in doc['rows']:
            row['values']['scheme'] = ''
        self.assertFalse(linecheck.copied_columns(doc['rows']))

    def test_request_keys(self):
        self.assertCountEqual(cloud.OCR_FIELDS, cloud.FIELDS)
        self.assertEqual(cloud.OCR_FIELDS[6:12], ['qty','scheme','scheme_amount','discount','rate','sale_rate'])
