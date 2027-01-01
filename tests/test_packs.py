import unittest
from backend import packs,review
from backend.master import Master
from test_local import row


class Packs(unittest.TestCase):
    def test_exact_rule_keeps_original(self):
        line=row(name='STOLIN GUM PAINT -7%CD',pack='10TAB')
        line['alternates']={'pack':'10 TAB'}
        packs.apply({'rows':[line]})
        self.assertEqual(line['values']['pack'],'15ML')
        self.assertEqual(line['original']['pack'],'10TAB')
        self.assertNotIn('pack',line['alternates'])
        self.assertIn('pack',review.check([line],Master())[0]['warnings'])

    def test_preserve_other_sizes_and_products(self):
        for name,pack in [('STOLIN GUM PAINT -7%CD','30ML'),('Other','10TAB'),('OTHER GUM PAINT','10TAB')]:
            line=row(name=name,pack=pack)
            packs.apply({'rows':[line]})
            self.assertEqual(line['values']['pack'],pack)
            self.assertEqual(packs.mismatch(line['values']),name=='OTHER GUM PAINT')

    def test_manual_edit_survives_rechecking(self):
        line=row(name='Stolin Gum Paint - 7% CD',pack='10 TAB')
        packs.apply({'rows':[line]})
        self.assertEqual(line['values']['pack'],'15ML')
        line['values']['pack']='20ML'
        review.check([line],Master())
        self.assertEqual(line['values']['pack'],'20ML')
