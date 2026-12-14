import json
import unittest
from unittest.mock import patch
import core
import app
import test_receipts as fixtures
from test_item_prices import item, reconcile


def printed(value, discount='0', **kw):
    return item(amount=value, printed_line_total=value, line_discount=discount,
                quantity='', unit_price='') | kw


class DiscountTests(unittest.TestCase):
    def test_synthetic_discount_basket(self):
        values=['2.00','8.40','1.60','8.40','3.20']
        discounts={1:'-2.10',3:'-2.10',4:'-0.40'}
        x=reconcile([printed(v,discounts.get(i,'0')) for i,v in enumerate(values)],'19.00')
        self.assertTrue(core.item_price_summary(x['items'],x['total'])['matches'])
        self.assertEqual([x['items'][i]['amount'] for i in discounts], ['6.30','6.30','2.80'])
        self.assertEqual(x['items'][3]['printed_line_total'],'8.40')
        self.assertEqual(x['items'][3]['line_discount'],'-2.10')
        self.assertNotIn(core.ITEM_SUM_WARNING,x['uncertainties'])
        before=json.dumps(x);core.reconcile_printed_discounts(x);self.assertEqual(json.dumps(x),before)

    def test_already_net(self):
        x=reconcile([printed('6.70','-5.30')],'6.70')
        self.assertEqual(x['items'][0]['amount'],'6.70')
        self.assertEqual(x['uncertainties'],[])

    def test_no_subset_guessing(self):
        x=reconcile([printed('12','5.30'),printed('12','5.30')],'18.70')
        self.assertEqual([i['amount'] for i in x['items']],['12.00','12.00'])
        self.assertIn(core.ITEM_SUM_WARNING,x['uncertainties'])

    def test_separate_negative_row_no_double_deduction(self):
        x=reconcile([printed('12','5.30'),printed('-5.30')],'1.40')
        self.assertEqual(x['items'][0]['amount'],'12.00')
        self.assertIn(core.ITEM_SUM_WARNING,x['uncertainties'])

    def test_signed_discount_with_quantity(self):
        x=reconcile([item(quantity='2',unit_price='2',line_discount='-0.50')],'3.50')
        self.assertEqual(x['items'][0]['amount'],'3.50')

    def test_independently_proven_net_not_deducted(self):
        x=reconcile([printed('6.70','5.30',quantity='1',unit_price='12'),printed('12','5.30')],'13.40')
        self.assertEqual([i['amount'] for i in x['items']],['6.70','6.70'])

    def test_contradictory_quantity_refuses_correction(self):
        x=reconcile([printed('12','5.30',quantity='2',unit_price='10')],'6.70')
        self.assertEqual(x['items'][0]['amount'],'12.00')
        self.assertIn(core.ITEM_SUM_WARNING,x['uncertainties'])

    def test_invalid_or_missing_value_no_correction(self):
        for bad in [printed('','1'),printed('2','3'),printed('2','oops')]:
            x=reconcile([printed('12','5.30'),bad],'6.70')
            self.assertEqual(x['items'][0]['amount'],'12.00')

    def test_positive_discount(self):
        x=reconcile([printed('12','5.30')],'6.70')
        self.assertEqual(x['items'][0]['amount'],'6.70')

    def test_missing_printed_amount_not_guessed(self):
        x=reconcile([printed('12','5.30',printed_line_total='')],'6.70')
        self.assertEqual(x['items'][0]['amount'],'12')
        self.assertIn(core.ITEM_SUM_WARNING,x['uncertainties'])

    def test_pending_review_without_reextracting(self):
        from fastapi.testclient import TestClient
        fixture=fixtures.StateTests();fixture.setUp();self.addCleanup(fixture.tearDown)
        x={'items':[printed('12','-5.30',price_basis='printed')],'total':'6.70','uncertainties':[core.ITEM_SUM_WARNING]}
        app.update(fixture.rid,extracted=json.dumps(x),status='review')
        with patch.object(app,'catalog',return_value=fixtures.CAT):
            response=TestClient(app.app,base_url='http://localhost:3080').get(f'/receipt/{fixture.rid}')
        self.assertEqual(response.status_code,200)
        self.assertIn('Extracted item sum: 6.70',response.text)
        self.assertIn('Proposed discount correction',response.text)
        self.assertEqual(json.loads(app.get(fixture.rid)['extracted']),x)
