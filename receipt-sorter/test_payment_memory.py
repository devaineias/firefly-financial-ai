import json, sqlite3, unittest
from unittest.mock import patch, Mock
from fastapi.testclient import TestClient
import app, core, payment_memory as payments
from test_receipts import CAT, FORM, Form
import test_receipts

ASSETS=[{'id':'4','name':'Cash','currency':'EUR'},
        {'id':'6','name':'Bank A','currency':'EUR'},
        {'id':'7','name':'Bank B','currency':'EUR'},
        {'id':'8','name':'USD','currency':'USD'},
        {'id':'9','name':'Inactive','currency':'EUR','active':False}]
CAT2={**CAT,'assets':ASSETS}
X={'currency':'EUR','payment':'card','card_last4':'0123','card_evidence':'ocr','uncertainties':[],'items':[]}
RESPONSE={'data':{'id':'20','attributes':{'transactions':[{'transaction_journal_id':'10'}]}}}

class PaymentTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(':memory:'); payments.init(self.con)
        payments.save(self.con,'0123','6',CAT2)
    def tearDown(self): self.con.close()
    def choose(self,**changes): return payments.suggest(self.con,{**X,**changes},CAT2)['source']
    def test_exact_card_leading_zero(self):
        self.assertEqual(self.choose(),'6')
        self.assertEqual(self.choose(card_last4='1234'),'')
        self.assertEqual(self.choose(card_last4=''),'')
    def test_unknown_model_legacy_and_conflict(self):
        for evidence in ('model',None,'conflict','none'):
            self.assertEqual(self.choose(card_evidence=evidence),'')
        self.assertEqual(self.choose(uncertainties=['Conflicting card endings detected; verify the payment card manually.']),'')
        self.assertEqual(self.choose(payment='cash'),'')
    def test_collision_never_guesses(self):
        payments.save(self.con,'0123','7',CAT2)
        self.assertEqual(self.choose(),'')
        payments.forget(self.con,'0123','7')
        self.assertEqual(self.choose(),'6')
    def test_cash_only_explicit_and_replace(self):
        payments.save(self.con,'cash','4',CAT2)
        self.assertEqual(self.choose(payment='cash',card_last4='',card_evidence='none'),'4')
        self.assertEqual(self.choose(payment='Μετρητά',card_last4='',card_evidence='none'),'4')
        self.assertEqual(self.choose(payment='',card_last4='',card_evidence='none'),'')
        self.assertEqual(self.choose(payment='cash',card_last4='',card_evidence='conflict'),'')
        payments.save(self.con,'cash','7',CAT2)
        self.assertEqual(self.choose(payment='cash',card_last4='',card_evidence='none'),'7')
    def test_invalid_key_or_account(self):
        for k,a in [('123','6'),('1234567890123456','6'),('abcd','6'),('0123','8'),('0123','9'),('0123','99')]:
            with self.assertRaises(core.ReceiptError): payments.save(self.con,k,a,CAT2)
        self.assertEqual(self.con.execute('SELECT count(*) FROM payment_memory').fetchone()[0],1)
    def test_stale_account_currency_and_rename(self):
        for accounts in [[],[{**ASSETS[1],'active':False}],[{**ASSETS[1],'currency':'USD'}]]:
            self.assertEqual(payments.suggest(self.con,X,{**CAT2,'assets':accounts})['source'],'')
        new={**CAT2,'assets':[{**ASSETS[1],'name':'Renamed'}]}
        self.assertIn('Renamed',payments.suggest(self.con,X,new)['message'])
        self.assertEqual(self.choose(currency='USD'),'')
    def test_provenance(self):
        for model,ocr,extra,expected in [('', 'PAN ****0123', [],'ocr'),('0123','',[],'model'),('0123','', ['0123'],'ocr'),('0123','****4321',[],'conflict'),('','',[],'none')]:
            self.assertEqual(core.resolve_card_last4({'card_last4':model},ocr,extra)['card_evidence'],expected)
    def test_food_rules_in_actual_prompt(self):
        response=Mock(); response.json.return_value={'message':{'content':'{"payment":"cash","items":[]}'}}
        with patch.object(core,'receipt_ocr',return_value=('','',False,set())),patch.object(core.requests,'post',return_value=response) as post:
            with patch.object(core,'vision_images',return_value=([b''],False)):
                core.extract(b'',CAT2)
        prompt=post.call_args.kwargs['json']['messages'][0]['content']
        for fragment in ('ordinary bread, focaccia','Coffee & Snacks','ζαμπονοτυρόπιτα','Dining Out','not automatically Groceries'):
            self.assertIn(fragment,prompt)

class PaymentIntegrationTests(unittest.TestCase):
    setUp=test_receipts.StateTests.setUp
    tearDown=test_receipts.StateTests.tearDown
    def prepare(self):
        app.update(self.rid,extracted=json.dumps({**X,'date':'2024-01-01','total':'12.50'}))
        with app.db() as c: payments.save(c,'0123','6',CAT2)
    def test_ui_save_persistence_delete(self):
        client=TestClient(app.app,base_url='http://localhost:3080')
        data={'csrf':app.CSRF,'kind':'card','last4':'0123','account_id':'6'}
        with patch.object(app,'catalog',return_value=CAT2):
            self.assertEqual(client.post('/payments/save',data={**data,'csrf':'bad'}).status_code,403)
            self.assertEqual(client.post('/payments/save',data={**data,'last4':'1234567890123456'}).status_code,400)
            self.assertEqual(client.post('/payments/save',data=data).status_code,200)
            app.init()
            self.assertIn('0123',client.get('/payments').text)
            self.assertIn('Bank A',client.get('/payments').text)
            self.assertEqual(client.post('/payments/delete',data={'csrf':app.CSRF,'payment_key':'0123','account_id':'6'}).status_code,200)
        with app.db() as c: self.assertEqual(c.execute('SELECT count(*) FROM payment_memory').fetchone()[0],0)
    def test_preselection_and_manual_override(self):
        self.prepare(); client=TestClient(app.app,base_url='http://localhost:3080')
        with patch.object(app,'catalog',return_value=CAT2),patch.object(app,'candidates',return_value=[]),patch.object(app,'api',return_value=RESPONSE) as api:
            html=client.get(f'/receipt/{self.rid}').text
            self.assertIn('value="6" selected',html)
            self.assertIn('Suggested from saved card ending mapping: Bank A',html)
            api.assert_not_called()
            # The submitted account is authoritative, not the suggestion.
            app.approve(self.rid,Form({**FORM,'source':'7','verified':'yes','no_duplicate':'yes','category':'1','budget':'3'}))
            self.assertEqual(api.call_args.kwargs['json']['transactions'][0]['source_id'],'7')
    def test_failed_or_legacy_not_preselected(self):
        self.prepare(); client=TestClient(app.app,base_url='http://localhost:3080')
        with patch.object(app,'catalog',return_value=CAT2),patch.object(app,'candidates',return_value=[]):
            app.update(self.rid,status='failed')
            self.assertNotIn('value="6" selected',client.get(f'/receipt/{self.rid}').text)
            app.update(self.rid,status='review',extracted=json.dumps({**X,'card_evidence':None}))
            html=client.get(f'/receipt/{self.rid}').text
            self.assertNotIn('value="6" selected',html)
            self.assertIn('no OCR evidence',html)
    def test_no_import_without_selected_account(self):
        self.prepare()
        with patch.object(app,'catalog',return_value=CAT2),patch.object(app,'candidates',return_value=[]),patch.object(app,'api') as api:
            with self.assertRaises(core.ReceiptError):
                app.approve(self.rid,Form({**FORM,'source':'','verified':'yes','no_duplicate':'yes','category':'1','budget':'3'}))
            api.assert_not_called()

if __name__=='__main__': unittest.main()
