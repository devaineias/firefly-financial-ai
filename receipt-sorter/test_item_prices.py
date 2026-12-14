import json
import unittest
from unittest.mock import patch
import core
import app
import test_receipts as fixtures


def item(**changes):
    return dict(description='Bread', raw_description='BREAD', name_status='expanded',
                amount='1.20', quantity='3', unit_price='1.20',
                printed_line_total='', line_discount='0', category='Groceries') | changes


def reconcile(items, total):
    return core.reconcile_item_prices({'items':items, 'total':total, 'uncertainties':[]})


class ItemPriceTests(unittest.TestCase):
    def test_quantity_times_unit_price(self):
        x=reconcile([item()], '3.60')
        self.assertEqual(x['items'][0]['amount'], '3.60')
        self.assertEqual(x['items'][0]['price_basis'], 'calculated')
        self.assertEqual(x['uncertainties'], [])

    def test_printed_net_not_multiplied(self):
        x=reconcile([item(amount='3.60', printed_line_total='3.60')], '3.60')
        self.assertEqual(x['items'][0]['amount'], '3.60')
        self.assertEqual(x['items'][0]['price_basis'], 'printed')

    def test_unit_price_replaced_by_printed_net(self):
        x=reconcile([item(printed_line_total='3.60')], '3.60')
        self.assertEqual(x['items'][0]['amount'], '3.60')

    def test_discount(self):
        x=reconcile([item(quantity='2',unit_price='2',line_discount='.50')], '3.50')
        self.assertEqual(x['items'][0]['amount'], '3.50')

    def test_weight_and_rounding(self):
        x=reconcile([item(quantity='0,750',unit_price='3,99')], '2.99')
        self.assertEqual(x['items'][0]['amount'], '2.99')
        x=reconcile([item(quantity='0.5',unit_price='2.01')], '1.01')
        self.assertEqual(x['items'][0]['amount'], '1.01')

    def test_separate_discount(self):
        x=reconcile([item(),item(description='Discount',quantity='',unit_price='',line_discount='',printed_line_total='-0.60')], '3.00')
        self.assertEqual(x['items'][1]['amount'], '-0.60')
        self.assertEqual(x['uncertainties'], [])

    def test_unknown_discount_no_guess(self):
        x=reconcile([item(line_discount='')], '3.60')
        self.assertEqual(x['items'][0]['amount'], '1.20')
        self.assertIn('evidence is missing',x['items'][0]['price_review'])
        self.assertIn('do not reconcile',x['uncertainties'][-1])

    def test_conflict_printed_amount_preferred_and_flagged(self):
        x=reconcile([item(printed_line_total='3.20')], '3.20')
        self.assertEqual(x['items'][0]['amount'], '3.20')
        self.assertIn('disagree',x['items'][0]['price_review'])

    def test_legacy_and_invalid_factors(self):
        x=reconcile([{'description':'Bread','amount':'2.50'}],'2.50')
        self.assertEqual(x['items'][0]['amount'],'2.50')
        for bad in ['NaN','-2','1e9','250G','1000001','']:
            self.assertIsNone(core.price_factor(bad))
        x=reconcile([item(quantity='250G',unit_price='1.20',line_discount='0')],'1.20')
        self.assertEqual(x['items'][0]['amount'],'1.20')

    def test_sum_and_missing_amount(self):
        self.assertEqual(core.item_price_summary([item(amount='1.20')],'3.60')['difference'],'2.40')
        self.assertFalse(core.item_price_summary([item(amount='')],'0')['matches'])
        self.assertFalse(core.item_price_summary([], '0')['matches'])


class ApprovalPriceTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.StateTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.rid=self.fixture.rid
        app.update(self.rid,extracted=json.dumps({'items':[item()], 'total':'12.50'}))

    def form(self, **kw):
        return self.fixture.form(line_desc=['Bread','','',''],line_amount=['1.20','','',''],
                                 line_category=['1','','',''],line_budget=['3','','',''],**kw)

    def test_unreconciled_single_blocked(self):
        with patch.object(app,'catalog',return_value=fixtures.CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api') as api:
            with self.assertRaisesRegex(core.ReceiptError,'Item amounts do not reconcile'):
                app.approve(self.rid,self.form())
            api.assert_not_called()

    def test_explicit_total_only(self):
        response={'data':{'id':'20','attributes':{'transactions':[{'transaction_journal_id':'10'}]}}}
        with patch.object(app,'catalog',return_value=fixtures.CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api',return_value=response) as api:
            app.approve(self.rid,self.form(omit_unreconciled_items='yes'))
            transaction=api.call_args.kwargs['json']['transactions'][0]
            self.assertEqual(transaction['amount'],'12.50')
            self.assertIn('not reconciled',transaction['notes'])
            self.assertNotIn('Bread',transaction['notes'])

    def test_split_cannot_bypass(self):
        with patch.object(app,'catalog',return_value=fixtures.CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api') as api:
            with self.assertRaisesRegex(core.ReceiptError,'Line amounts must add up'):
                app.approve(self.rid,self.form(split='yes',omit_unreconciled_items='yes'))
            api.assert_not_called()

    def test_review_shows_extracted_sum_and_quantity(self):
        from fastapi.testclient import TestClient
        client=TestClient(app.app,base_url='http://localhost:3080')
        with patch.object(app,'catalog',return_value=fixtures.CAT):
            response=client.get(f'/receipt/{self.rid}')
        self.assertEqual(response.status_code,200)
        self.assertIn('Extracted item sum: 1.20',response.text)
        self.assertIn('Qty: 3',response.text)
        self.assertIn('Unit: 1.20',response.text)
