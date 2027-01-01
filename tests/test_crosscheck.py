import unittest
from copy import deepcopy
from unittest.mock import patch
from backend import crosscheck, review, cloud, extract
from backend.master import Master
from test_local import row, SAMPLES
from test_ocr14 import mock_scan


class CrossCheck(unittest.TestCase):
    def test_shift_and_disagreement(self):
        rows=[row(batch=f'B{i}') for i in range(1,15)]
        local=deepcopy(rows)
        del local[2]
        rows[7]['values']['qty']='100'
        rows[9]['values']['rate']='50'
        original=deepcopy(rows)
        doc=dict(rows=rows)
        crosscheck.compare(doc,dict(rows=local[::-1],page='x',head=[]))
        self.assertEqual(doc['comparison']['matched'],13)
        for i,k in [(7,'qty'),(9,'rate')]:
            self.assertEqual(rows[i]['values'],original[i]['values'])
            self.assertEqual(rows[i]['alternates'][k],row()['values'][k])
            self.assertIn('Alternate matches line arithmetic',review.check(rows,Master())[i]['warnings'][k])
        self.assertNotIn('alternates',rows[2])

    def test_ambiguous_and_conflicting_batches(self):
        self.assertFalse(crosscheck.links([row()],[row(),row()]))
        self.assertFalse(crosscheck.links([row(),row()],[row()]))
        self.assertFalse(crosscheck.links([row()],[row(batch='other')]))

    def test_missing_hsn_and_decimal_equivalence(self):
        a=row(hsn='',rate='5.000')
        b=row()
        b['confidence']={'hsn':91,'rate':97}
        crosscheck.compare(dict(rows=[a]),dict(rows=[b],page='x',head=[]))
        self.assertEqual(a['alternates'],{'hsn':'001234'})
        self.assertEqual(a['values']['hsn'],'')

    def test_local_failure_keeps_cloud_result(self):
        with patch.object(cloud,'api_key',return_value='mock'),patch.object(cloud,'request_ocr',return_value=mock_scan()) as read,patch.object(cloud.vision,'engine',return_value=True),patch.object(extract,'extract',side_effect=ValueError()):
            result=cloud.extract((SAMPLES/'sample-20-1.png').read_bytes())
            read.assert_called_once()
            self.assertEqual(result['comparison']['status'],'failed')
            self.assertEqual(len(result['rows']),1)

    def test_real_local_read_with_simulated_cloud_error(self):
        raw=(SAMPLES/'sample-20-1.png').read_bytes()
        local=extract.extract(raw,0)
        doc=deepcopy(local)
        self.assertEqual(len(doc['rows']),20)
        doc['rows'][7]['values']['qty']='9999'
        crosscheck.compare(doc,local)
        self.assertEqual(doc['comparison']['matched'],20)
        self.assertEqual(doc['rows'][7]['alternates']['qty'],local['rows'][7]['values']['qty'])
