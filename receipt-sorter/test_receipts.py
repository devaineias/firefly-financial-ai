import io, os, tempfile, unittest, json
from datetime import date
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import core, app

CAT={'categories':[{'id':'1','name':'Groceries'},{'id':'2','name':'Household Supplies'}], 'budgets':[{'id':'3','name':'Needs'}], 'assets':[{'id':'4','name':'Cash','currency':'EUR'}], 'merchants':[{'id':'5','name':'Example Market'}]}
FORM={'merchant':'Example Market','date':'2024-01-01','total':'12.50','currency':'EUR','source':'4','destination':'5'}
LINES=[{'description':'Bread','amount':'10.00','category':'1','budget':'3'},{'description':'Soap','amount':'3.00','category':'2','budget':'3'},{'description':'Discount','amount':'-0.50','category':'1','budget':'3'}]

class CoreTests(unittest.TestCase):
    def test_card_endings(self):
        for text in ('**** **** **** 0123', 'XXXX-XXXX-XXXX-0123',
                     'ΧΧΧΧ ΧΧΧΧ 0123', '••••0123', 'PAN: 0123',
                     'Card ending in 0123', 'Αριθμός κάρτας: 0123'):
            with self.subTest(text=text):
                self.assertEqual(core.card_endings(text), {'0123'})
        for text in ('Receipt: 1234', 'AUTH CODE: 1234', '12:34',
                     'Loyalty card: ****1234', 'PAN: 1234 5678 9012 3456',
                     '****12345678', '****1234 5678'):
            with self.subTest(text=text):
                self.assertEqual(core.card_endings(text), set())

    def test_card_visible_prefix(self):
        for text in ('12345678****0123', '1234 5678 ** ** 0123',
                     '12345678....0 1 2 3', '12345678XX0123',
                     'PAN: 12345678-XXXX-0123', '12345678____0123'):
            with self.subTest(text=text):
                self.assertEqual(core.card_endings(text), {'0123'})
        for text in ('12345678 0123', '123456780123', '12345678****01234567',
                     'Loyalty card: 12345678****0123', '12345678....0123 4567'):
            with self.subTest(text=text):
                self.assertEqual(core.card_endings(text), set())

    def test_footer_ocr(self):
        from types import SimpleNamespace
        b = io.BytesIO(); Image.new('RGB',(400,1000),'white').save(b,'JPEG')
        def ocr(command, **kwargs):
            with Image.open(command[1]) as crop:
                self.assertEqual(crop.size, (800,900))
                self.assertEqual(crop.mode, 'L')
            return SimpleNamespace(stdout='PAN: 12345678****0123')
        with patch.object(core.subprocess,'run',side_effect=ocr) as run:
            self.assertEqual(core.footer_card_endings(b.getvalue()), {'0123'})
            self.assertEqual(run.call_count,2)
        with patch.object(core.subprocess,'run',side_effect=OSError):
            self.assertEqual(core.footer_card_endings(b.getvalue()),set())

    def test_footer_conflict(self):
        result=core.resolve_card_last4({'card_last4':'1234'}, '', {'5678'})
        self.assertEqual(result['card_last4'],'')
        self.assertTrue(result['uncertainties'])

    def test_extract_footer_fallback(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        b = io.BytesIO(); Image.new('RGB',(100,150),'white').save(b,'JPEG')
        for payment, ocr, extra, expected in [('card','',{'0123'},'0123'),
                                               ('card','PAN: 12345678****0123',set(),'0123'),
                                               ('cash','',set(),'')]:
            with self.subTest(payment=payment, ocr=ocr):
                response=Mock(); response.json.return_value={'message':{'content':json.dumps({'payment':payment,'card_last4':'','items':[]})}}
                with patch.object(core.requests,'post',return_value=response), patch.object(core,'receipt_ocr',return_value=(ocr,ocr,not bool(ocr),core.card_endings(ocr))), patch.object(core,'footer_card_endings',return_value=extra) as footer:
                    result, original_ocr=core.extract(b.getvalue(),CAT)
                    self.assertEqual(result['card_last4'],expected)
                    self.assertEqual(original_ocr,ocr)
                    self.assertEqual(footer.call_count,int(payment=='card' and not ocr))

    def test_greek_transliteration_not_expansion(self):
        pairs = [('ΠΙΤ. ΣΠΑΝ. 200Γ','PIT. SPAN. 200G'),
                 ('ΣΑΠ. ΕΛ. 1ΤΕΜ','SAP. EL. 1TEM'),
                 ('ΣΠΑΝΑΚΟΠΙΤΑ 240Γ','SPANAKOPITA 240G'),
                 ('ΑΡΤ. ΑΡΓΗΣ ΟΡΙΜ. 550Γ','ART. OLIKIS 400G'),
                 ('ΜΗΛΑ 500Γ','MILA 500G')]
        items = [{'raw_description':raw,'description':name,'name_status':'expanded','amount':'1.00','category':'Groceries'} for raw,name in pairs]
        result=core.normalize_item_names({'items':items})
        self.assertEqual(len(result['uncertainties']),len(pairs))
        for item,(raw,_) in zip(items,pairs):
            self.assertEqual(item['description'],raw)
            self.assertEqual(item['name_status'],'uncertain')
            self.assertEqual(item['amount'],'1.00')
        item={'raw_description':'ΣΑΠ. ΕΛ. 1ΤΕΜ','description':'Σαπούνι ελιάς','name_status':'expanded','amount':'0.92'}
        core.normalize_item_names({'items':[item]})
        self.assertEqual(item['name_status'],'expanded')

    def test_card_ocr_fallback(self):
        for model in ('', '0123', '****0123'):
            self.assertEqual(core.resolve_card_last4({'card_last4':model}, 'PAN ****0123')['card_last4'], '0123')
        self.assertEqual(core.resolve_card_last4({'card_last4':'0123'}, '')['card_last4'], '0123')
        self.assertEqual(core.resolve_card_last4({'card_last4':'1234567890123456'}, '')['card_last4'], '')
        self.assertEqual(core.resolve_card_last4({'card_last4':''}, 'Receipt 1234')['card_last4'], '')

    def test_card_conflicts(self):
        for model,ocr in [('1234','****5678'), ('','****1234\n****5678')]:
            result = core.resolve_card_last4({'card_last4':model, 'uncertainties':[]}, ocr)
            self.assertEqual(result['card_last4'], '')
            self.assertTrue(result['uncertainties'])

    def test_normalized_item_names(self):
        items = [
            {'raw_description':'ΑΡΤ. ΟΛΙΚΗΣ 400G','description':'Άρτος ολικής 400 g','name_status':'expanded','amount':'2.79','category':'Groceries'},
            {'raw_description':'ΠΙΤ. ΣΠΑΝ. 200G','description':'Invented brand','name_status':'uncertain','amount':'0.99','category':''},
            {'raw_description':'ΜΗΛΑ 500G','description':'ΜΗΛΑ 500G','name_status':'exact','amount':'2.89','category':'Groceries'},
        ]
        result = core.normalize_item_names({'items':items,'uncertainties':[]})
        self.assertEqual(items[0]['description'],'Άρτος ολικής 400 g')
        self.assertEqual(items[1]['description'],'ΠΙΤ. ΣΠΑΝ. 200G')
        self.assertEqual(items[1]['category'],'')
        self.assertEqual(items[0]['amount'],'2.79')
        self.assertEqual(len(result['uncertainties']),1)
        self.assertIn('[Receipt: ΑΡΤ. ΟΛΙΚΗΣ 400G]',core.receipt_item_notes(items))

    def test_name_metadata_missing_and_legacy_notes(self):
        item = {'description':'Bread','amount':'2.00','category':'Groceries'}
        self.assertEqual(core.receipt_item_notes([item]),'Bread — 2.00')
        result = core.normalize_item_names({'items':[item]})
        self.assertEqual(item['name_status'],'uncertain')
        self.assertEqual(item['description'],'Bread')
        self.assertTrue(result['uncertainties'])

    def test_exact_name_mismatch(self):
        item = {'description':'Milk','raw_description':'Unknown','name_status':'exact','amount':'1.00'}
        core.normalize_item_names({'items':[item]})
        self.assertEqual(item['description'],'Unknown')
        self.assertEqual(item['name_status'],'uncertain')

    def test_money(self):
        self.assertEqual(core.amount('12,50'),'12.50')
        for x in ('NaN','Infinity','1.001','abc','1e9'):
            with self.assertRaises(core.ReceiptError): core.money(x)
    def test_split(self):
        p=core.payload(FORM,CAT,'hash',LINES)
        self.assertFalse(p['apply_rules']); self.assertTrue(p['error_if_duplicate_hash'])
        self.assertEqual([x['amount'] for x in p['transactions']],['9.50','3.00'])
        self.assertEqual(p['transactions'][0]['destination_id'],'5')
    def test_purchase_titles(self):
        p=core.payload({**FORM,'split':'yes'},CAT,'hash',LINES)
        self.assertEqual(p['group_title'],'Groceries & Household Supplies')
        self.assertEqual([x['description'] for x in p['transactions']],['Bread','Soap'])
        self.assertTrue(all(x['destination_id']=='5' for x in p['transactions']))
    def test_custom_description(self):
        lines=[{'description':'Receipt','amount':'12.50','category':'1','budget':'3'}]
        p=core.payload({**FORM,'description':'Weekly groceries'},CAT,'hash',lines)
        self.assertEqual(p['transactions'][0]['description'],'Weekly groceries')
        self.assertEqual(core.payload(FORM,CAT,'hash',lines)['transactions'][0]['description'],'Groceries')
    def test_multi_item_description(self):
        rows=[{'description':'Bread','amount':'1','category':'1'}, {'description':'Milk','amount':'2','category':'1'}, {'description':'Discount','amount':'-0.50','category':'1'}]
        self.assertEqual(core.purchase_description(rows,CAT),'Groceries')
        self.assertEqual(core.purchase_description([],CAT,'2'),'Household Supplies')
        self.assertEqual(core.purchase_description([],CAT),'Purchase')
    def test_split_group_override(self):
        p=core.payload({**FORM,'split':'yes','description':'Weekly supermarket supplies'},CAT,'hash',LINES)
        self.assertEqual(p['group_title'],'Weekly supermarket supplies')
        self.assertEqual([x['description'] for x in p['transactions']],['Bread','Soap'])
    def test_mismatch(self):
        with self.assertRaises(core.ReceiptError): core.payload({**FORM,'total':'13'},CAT,'hash',LINES)
    def test_bad_account(self):
        with self.assertRaises(core.ReceiptError): core.payload({**FORM,'source':'99'},CAT,'hash',LINES)
    def test_bad_category(self):
        with self.assertRaises(core.ReceiptError): core.payload(FORM,CAT,'hash',[{**LINES[0],'category':'99','amount':'12.50'}])
    def test_negative_group(self):
        with self.assertRaises(core.ReceiptError): core.payload(FORM,CAT,'hash',[{**LINES[0],'amount':'13.50'},{**LINES[1],'amount':'-1'}])
    def test_pages(self):
        with patch.object(core,'api',side_effect=[{'data':[1],'meta':{'pagination':{'total_pages':2}}},{'data':[2],'meta':{'pagination':{'total_pages':2}}}]):
            self.assertEqual(core.pages('accounts'),[1,2])
    def test_candidates(self):
        row={'transaction_journal_id':'10','type':'withdrawal','currency_code':'EUR','source_id':'4','amount':'6.25','date':'2024-01-01'}
        with patch.object(core,'pages',return_value=[{'id':'20','attributes':{'transactions':[row,row]}},{'id':'21','attributes':{'transactions':[row]}}]):
            self.assertEqual([x['group'] for x in core.candidates('2024-01-01','12.50','EUR')],['20'])
    def test_image(self):
        b=io.BytesIO(); Image.new('RGB',(100,150),'white').save(b,'PNG')
        self.assertTrue(core.image_bytes(b.getvalue()).startswith(b'\xff\xd8'))
    def test_budget(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'config'; p.write_text(json.dumps({'categories':{'essential':['Groceries']}}))
            with patch.object(core,'CONFIG',p): self.assertEqual(core.budget_for('groceries',CAT),'3')

class Form(dict):
    def getlist(self,k): return self.get(k,[])

class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); p=Path(self.tmp.name)
        self.patches=[patch.object(app,'STATE',p),patch.object(app,'ARCH',p/'archive'),patch.object(app,'DB',p/'db')]
        for a in self.patches: a.start()
        app.init(); b=io.BytesIO(); Image.new('RGB',(100,150),'white').save(b,'PNG'); self.raw=b.getvalue()
        self.rid=app.ingest(self.raw,'receipt.png'); app.update(self.rid,status='review')
    def tearDown(self):
        for a in reversed(self.patches): a.stop()
        self.tmp.cleanup()
    def form(self,**kwargs): return Form({**FORM,'verified':'yes','no_duplicate':'yes','category':'1','budget':'3',**kwargs})
    def test_dedup(self): self.assertEqual(app.ingest(self.raw,'renamed.png'),self.rid)
    def test_requires_confirmation(self):
        with self.assertRaises(core.ReceiptError): app.approve(self.rid,self.form(verified=''))
    def test_blocks_existing(self):
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[{'journal':'10'}]),patch.object(app,'api') as api:
            with self.assertRaises(core.ReceiptError): app.approve(self.rid,self.form())
            api.assert_not_called()
    def test_uncertain_not_retried(self):
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api',side_effect=TimeoutError('network')) as api:
            app.approve(self.rid,self.form()); self.assertEqual(app.get(self.rid)['status'],'uncertain')
            with self.assertRaises(core.ReceiptError): app.approve(self.rid,self.form())
            self.assertEqual(api.call_count,1)
    def test_success_only_once(self):
        response={'data':{'id':'20','attributes':{'transactions':[{'transaction_journal_id':'10'}]}}}
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api',return_value=response) as api:
            app.approve(self.rid,self.form()); self.assertEqual(app.get(self.rid)['status'],'imported')
            with self.assertRaises(core.ReceiptError): app.approve(self.rid,self.form())
            self.assertEqual(api.call_count,1)
    def test_existing_attachment(self):
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[{'journal':'10','group':'20','receipt_marked':False}]),patch.object(app,'finish_attachment') as finish,patch.object(app,'api') as api:
            app.approve(self.rid,self.form(existing='10')); finish.assert_called_once_with(self.rid); api.assert_not_called()
            self.assertEqual(app.get(self.rid)['journal_id'],'10')
    def test_ui(self):
        from fastapi.testclient import TestClient
        client=TestClient(app.app,base_url="http://localhost:3080")
        self.assertEqual(client.get('/').status_code,200)
        self.assertEqual(client.get('/',headers={'host':'evil.example'}).status_code,403)
        self.assertEqual(client.post(f'/receipt/{self.rid}/retry',data={'csrf':'invalid'}).status_code,403)
        with patch.object(app,'catalog',return_value=CAT):
            response=client.get(f'/receipt/{self.rid}')
            self.assertEqual(response.status_code,200)
            self.assertIn('name="description"',response.text)

if __name__=='__main__': unittest.main()
