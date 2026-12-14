import json
import unittest
from unittest.mock import patch
import app, core
import test_receipts as fixtures

RESPONSE={'data':{'id':'20','attributes':{'transactions':[{'transaction_journal_id':'10'}]}}}

class DiscountNotesTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.StateTests();self.fixture.setUp();self.addCleanup(self.fixture.tearDown)
        self.rid=self.fixture.rid
        self.items=[{'description':'Carrots','raw_description':'CARROTS','amount':'4.60','line_discount':'-0.60','printed_line_total':'4.60'},
                    {'description':'Detergent','raw_description':'DETERGENT A','amount':'9.00','line_discount':'-2.50','printed_line_total':'9.00'}]
        app.update(self.rid,extracted=json.dumps({'items':self.items,'total':'10.50','uncertainties':[]}),status='review')
    def form(self,**kw):
        return self.fixture.form(**({'total':'10.50','description':'Shopping','line_desc':['Carrots','Detergent','','',''],'line_amount':['4.00','6.50','','',''],'line_discount':['-0.60','-2.50','','',''],'line_category':['1','2','','',''],'line_budget':['3','3','','','']} | kw))
    def imported(self,**kw):
        with patch.object(app,'catalog',return_value=fixtures.CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api',return_value=RESPONSE) as api:
            app.approve(self.rid,self.form(**kw))
            return api.call_args.kwargs['json']
    def test_single_transaction_keeps_net_and_appends_title(self):
        tx=self.imported()['transactions'][0]
        self.assertEqual(tx['amount'],'10.50')
        self.assertEqual(tx['description'],'Shopping (linked discounts EUR 3.10)')
        self.assertIn('Carrots — 4.00 [Before discount EUR 4.60; discount EUR 0.60] [Receipt: CARROTS]',tx['notes'])
        self.assertIn('Detergent — 6.50 [Before discount EUR 9.00; discount EUR 2.50]',tx['notes'])
        self.assertIn('not income',tx['notes'])
    def test_split_scopes_discount_and_notes(self):
        body=self.imported(split='yes',note='Verified purchase')
        a,b=body['transactions']
        self.assertEqual(body['group_title'],'Shopping')
        self.assertEqual(a['amount'],'4.00');self.assertEqual(b['amount'],'6.50')
        self.assertIn('EUR 0.60',a['description']);self.assertIn('EUR 2.50',b['description'])
        self.assertNotIn('Detergent',a['notes']);self.assertNotIn('Carrots',b['notes'])
        self.assertNotIn('2.50',a['notes']);self.assertNotIn('0.60',b['notes'])
        self.assertIn('Verified purchase',a['notes']);self.assertIn('Verified purchase',b['notes'])
    def test_discount_edit_is_authoritative(self):
        tx=self.imported(line_discount=['0.50','','','',''])['transactions'][0]
        self.assertIn('EUR 0.50',tx['description']);self.assertIn('Before discount EUR 4.50',tx['notes'])
        self.assertNotIn('2.50',tx['notes']);self.assertEqual(tx['amount'],'10.50')
    def test_all_clear(self):
        tx=self.imported(line_discount=['','','','',''])['transactions'][0]
        self.assertEqual(tx['description'],'Shopping');self.assertNotIn('discount',tx['notes'])
    def test_unreconciled_omits_discount_metadata(self):
        tx=self.imported(line_amount=['4.60','9.00','','',''],omit_unreconciled_items='yes')['transactions'][0]
        self.assertEqual(tx['description'],'Shopping');self.assertNotIn('discount',tx['notes']);self.assertIn('not reconciled',tx['notes'])
    def test_invalid_discount_rejected(self):
        with patch.object(app,'catalog',return_value=fixtures.CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api') as api:
            for values in [['oops','','','',''],['1.00'],['','','1.00','','']]:
                with self.assertRaises(core.ReceiptError): app.approve(self.rid,self.form(line_discount=values))
            api.assert_not_called()
    def test_negative_adjustment_not_linked_twice(self):
        items=[{'description':'Item','amount':'9.00','line_discount':''},{'description':'Separate reduction','amount':'-2.50','line_discount':''}]
        self.assertEqual(core.linked_discount_total(items),0)
        self.assertIn('Separate reduction — -2.50',core.receipt_item_notes(items))
        with self.assertRaises(core.ReceiptError): app.verified_note_items([{'description':'Reduction','amount':'-2.50','line_discount':'2.50'}],{})
    def test_bounded_title_and_notes(self):
        title=core.discount_title('x'*180,[{'amount':'6.50','line_discount':'2.50'}]);self.assertLessEqual(len(title),180);self.assertTrue(title.endswith('EUR 2.50)'))
        notes=core.receipt_item_notes([{'description':'x'*100,'amount':'1','line_discount':'1'}]*150)
        self.assertLessEqual(len(notes),3000);self.assertIn('truncated',notes);self.assertIn('EUR 150.00',notes)
    def test_review_discount_input_and_reconciled_preview(self):
        from fastapi.testclient import TestClient
        with patch.object(app,'catalog',return_value=fixtures.CAT):
            response=TestClient(app.app,base_url='http://localhost:3080').get(f'/receipt/{self.rid}')
        self.assertEqual(response.status_code,200);self.assertIn('name="line_discount"',response.text)
        self.assertIn('Linked item discounts: EUR 3.10',response.text)
