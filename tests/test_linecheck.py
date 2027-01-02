"""Exercise row drift detection with synthetic pages and offline OCR responses."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from io import BytesIO
from PIL import Image, ImageDraw
from backend import cloud, linecheck, pharmabytes, recheck, review
from backend.master import Master
from test_ocr14 import mock_scan


def page(n=14, strips=3):
    im = Image.new('L', (900, 520), 215)
    draw = ImageDraw.Draw(im)
    for s in range(strips):
        left = s * 300
        for y in (110, 134):
            draw.rectangle((left,y,left+298,y+1),fill=30)
        for y in [118]+[141+20*i for i in range(n)]:
            for x in range(left+12, left+252, 12):
                draw.rectangle((x,y,x+3,y+8),fill=45)
    return im


def scan(im, n=12):
    out = BytesIO()
    im.resize((1800, 1040)).save(out, format='PNG')
    data = mock_scan()
    data['header']['gross_subtotal'] = '2,800.00'
    data['items'] = [dict(data['items'][0], batch=str(i), printed="180", cgst="2.5", sgst="2.5") for i in range(n)]
    data['totals'].update(cgst=str(4.5*n),sgst=str(4.5*n),total=str(189*n))
    with patch.object(cloud, 'api_key',return_value='mock'), \
         patch.object(cloud.vision,'engine',return_value=None), \
         patch.object(cloud,'request_ocr',return_value=data) as read:
        doc = cloud.extract(out.getvalue())
        read.assert_called_once()
        return doc


class LineCheck(TestCase):
    def test_missing_printed_is_read_from_amount_column(self):
        gray = Image.new('L', (900, 520), 255)
        row = {
            'values': {'printed': ''},
            'confidence': {},
            'band': (100, 120),
        }
        layout = [dict(key='printed', label='Amount', left=800, right=900)]
        words = [[dict(t='12154.66', c=92, x=0, y=0, w=50, h=10)]]
        with patch.object(recheck.vision, 'tesseract', return_value=words):
            recheck.check_crops(gray, [row], layout)
        self.assertEqual(row['values']['printed'], '12154.66')
        self.assertEqual(row['confidence']['printed'], 92)

    def test_count_requires_consensus(self):
        for n in (5, 8, 14, 17):
            self.assertEqual(linecheck.estimate(page(n)),n)
        for im in (page(3), page(strips=1), Image.new('L',(650,900),255)):
            self.assertIsNone(linecheck.estimate(im))

    def test_alerts_and_resolution(self):
        doc = scan(page())
        original = deepcopy(doc)
        for warnings in (review.assess(doc,Master())['balance']['warnings'],
                         pharmabytes.draft(doc)['warnings']):
            self.assertIn('14 item lines. Review has 12', warnings[0])
            self.assertIn('2800.00', warnings[1])
            self.assertIn('2400.00', warnings[1])
        self.assertEqual(doc,original)
        doc['rows'].extend(deepcopy(doc['rows'][:2]))
        doc['totals'].update(cgst='63',sgst='63',total='2646')
        self.assertEqual(list(linecheck.warnings(doc, linecheck.number('2800'))), [])
        self.assertFalse(any('Photo' in w for w in pharmabytes.draft(doc)['warnings']))

    def test_amount_repeated_across_different_gross(self):
        doc = scan(page(),14)
        doc['details'].pop('gross_subtotal')
        doc['rows'][2]['values']['qty'] = '7'
        warnings = list(linecheck.warnings(doc, None))
        self.assertEqual(len(warnings),1)
        self.assertIn('repeat INR',warnings[0])
        doc['rows'][2]['values']['printed'] = '630.00'
        self.assertEqual(list(linecheck.warnings(doc, None)),[])

    def test_no_retry_on_image_error(self):
        with patch.object(linecheck,'estimate',side_effect=ValueError()):
            doc = scan(page())
        self.assertNotIn('photo_lines',doc['details'])
        self.assertEqual(len(doc['rows']),12)
