import json, sqlite3, unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import app, core, product_history as h, product_memory as memory
import test_receipts as fixtures
from test_receipts import CAT

CODE='5200000000016'
SAMPLE_CODE='5200000000023'
# Synthetic restricted-circulation EAN with valid check digit.
LOCAL='220123456789'+str((-sum(int(c)*(1 if i%2==0 else 3) for i,c in enumerate('220123456789')))%10)
RESPONSE={'data':{'id':'20','attributes':{'transactions':[{'transaction_journal_id':'10'}]}}}

class BarcodeTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(':memory:');h.init(self.con);memory.init(self.con)
        self.addCleanup(self.con.close)
    def test_examples(self):
        for code in (CODE,SAMPLE_CODE,'5200000000030','5200000000047','5200000000054',LOCAL):
            self.assertTrue(h.valid_ean(code),code)
        for code in ('5200000000017','2220328000000','1234567890123456','0000000000000','5202 736400061',''):
            self.assertFalse(h.valid_ean(code),code)
        self.assertTrue(h.global_eligible(CODE)); self.assertFalse(h.global_eligible(LOCAL))
    def test_ocr_corroboration_without_dedup(self):
        x={'items':[{'barcode':SAMPLE_CODE},{'barcode':SAMPLE_CODE},{'barcode':CODE},{'barcode':'1111111111111'}]}
        h.annotate(x,'PHOTO 1:\n'+SAMPLE_CODE+'\nPHOTO 2:\n'+SAMPLE_CODE+'\n')
        self.assertEqual(len(x['items']),4)
        self.assertEqual(x['items'][0]['barcode_photos'],['1','2'])
        self.assertEqual(x['items'][1]['barcode_evidence'],'ocr')
        self.assertEqual(x['items'][2]['barcode_evidence'],'model')
        self.assertEqual(x['items'][3]['barcode'],'')
        self.assertEqual(h.ocr_codes('9'+CODE+'9'),set())
    def test_local_and_global(self):
        h.save_mapping(self.con,h.mapping('Example Market',CODE,'Kefir','1',CAT))
        def extract(merchant,evidence='ocr'):
            return h.lookup(self.con,{'merchant':merchant,'items':[{'barcode':CODE,'barcode_evidence':evidence,'description':'Original','category':'','amount':'6.00'}]},CAT)['items'][0]
        self.assertEqual(extract('Example Market')['description'],'Kefir')
        self.assertEqual(extract('Other')['description'],'Original')
        self.assertEqual(extract('Example Market','model')['description'],'Original')
        h.save_mapping(self.con,h.mapping('Example Market',CODE,'Kefir','1',CAT,True))
        self.assertEqual(extract('Other')['description'],'Kefir')
        with self.assertRaises(core.ReceiptError):h.mapping('Example Market',LOCAL,'Produce','1',CAT,True)
    def test_conflict_and_no_price_change(self):
        h.save_mapping(self.con,h.mapping('Example Market',CODE,'Kefir','1',CAT))
        with self.assertRaises(core.ReceiptError):h.save_mapping(self.con,h.mapping('Example Market',CODE,'Other','2',CAT))
        h.save_mapping(self.con,h.mapping('Other',CODE,'Other','2',CAT,True))
        x={'merchant':'Example Market','category':'Groceries','items':[{'barcode':CODE,'barcode_evidence':'ocr','description':'Original','category':'Groceries','amount':'6.00'}]}
        h.lookup(self.con,x,CAT)
        self.assertIn('Conflicting',x['items'][0]['barcode_warning']);self.assertEqual(x['items'][0]['amount'],'6.00');self.assertEqual(x['category'],'')
    def test_metadata(self):
        r={'barcode':CODE,'quantity':'5','quantity_unit':'pcs','unit_price':'1,20','vat_rate':'13','amount':'6.00','line_discount':'0'}
        self.assertEqual(h.metadata(r,True)['unit_price'],'1.20')
        self.assertEqual(h.metadata(r,False)['barcode'],'')
        for bad in ({'barcode':'5200000000017'},{'quantity':'4'},{'vat_rate':'101'},{'quantity_unit':'box'}):
            with self.assertRaises(core.ReceiptError):h.metadata(r|bad,True)
        self.assertEqual(h.metadata(r|{'quantity':'0.750','quantity_unit':'kg','unit_price':'3.99','amount':'2.99'},True)['quantity'],'0.750')

class HistoryIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.StateTests();self.fixture.setUp();self.addCleanup(self.fixture.tearDown);self.rid=self.fixture.rid
        self.items=[{'description':'Example detergent','raw_description':'SAMPLE_CODE','amount':'9.00','printed_line_total':'9.00','line_discount':'-2.50','barcode':SAMPLE_CODE}, {'description':'Example detergent','raw_description':'SAMPLE_CODE','amount':'9.00','printed_line_total':'9.00','line_discount':'-2.50','barcode':SAMPLE_CODE}]
        app.update(self.rid,extracted=json.dumps({'items':self.items,'total':'13.00','merchant':'Example Market','date':'2024-01-01','uncertainties':[]}),ocr=SAMPLE_CODE+'\n'+SAMPLE_CODE)
    def form(self,**kw):
        return self.fixture.form(**({'total':'13.00','line_desc':['Example detergent','Example detergent','','',''],'line_amount':['6.50','6.50','','',''],'line_discount':['2.50','2.50','','',''],'line_category':['2','2','','',''],'line_budget':['3','3','','',''],'line_barcode':[SAMPLE_CODE,SAMPLE_CODE,'','',''],'line_quantity':['1','1','','',''],'line_quantity_unit':['pcs','pcs','','',''],'line_unit_price':['9','9','','',''],'line_vat_rate':['24','24','','',''],'verified_product_metadata':'yes','remember_row':['0','1'],'share_barcodes':'yes'}|kw))
    def approve(self,**kw):
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api',return_value=RESPONSE) as api:
            app.approve(self.rid,self.form(**kw));return api.call_args.kwargs['json']
    def result(self):
        with app.db() as c:return h.query(c)
    def test_confirmed_rows_and_discounts(self):
        tx=self.approve()['transactions'][0]
        self.assertEqual(tx['amount'],'13.00');self.assertIn('EAN '+SAMPLE_CODE,tx['notes']);self.assertIn('VAT 24%',tx['notes'])
        self.assertEqual(app.get(self.rid)['status'],'imported');self.assertEqual(app.get(self.rid)['error'],'')
        app.init();result=self.result();self.assertEqual(result['count'],2);self.assertEqual(result['known_linked_discounts'],'5.00');self.assertEqual(result['net_total'],'13.00')
        self.assertEqual(result['rows'][0]['gross_amount'],'9.00');self.assertEqual(result['rows'][0]['barcode'],SAMPLE_CODE)
        self.assertEqual(result['rows'][0]['group_id'],'20');self.assertEqual(result['rows'][0]['category_name'],'Household Supplies')
        with app.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM barcode_memory').fetchone()[0],1)
    def test_unconfirmed_metadata_not_saved(self):
        tx=self.approve(verified_product_metadata='',remember_row=[])['transactions'][0]
        self.assertNotIn('EAN ',tx['notes']);self.assertEqual(self.result()['rows'][0]['barcode'],'')
    def test_uncertain_write_not_saved(self):
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api',side_effect=TimeoutError):app.approve(self.rid,self.form())
        self.assertEqual(self.result()['count'],0);self.assertEqual(app.get(self.rid)['status'],'uncertain')
    def test_bad_optional_fields_before_post(self):
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api') as api:
            for kw in [{'line_barcode':['1','','','','']},{'line_quantity':['1']},{'line_unit_price':['1','9','','','']}]:
                with self.assertRaises(core.ReceiptError):app.approve(self.rid,self.form(**kw))
            api.assert_not_called()
    def test_omitted_unreconciled_history(self):
        self.approve(line_amount=['9','9','','',''],remember_row=[],omit_unreconciled_items='yes')
        self.assertEqual(self.result()['count'],0)
    def test_routes_and_review(self):
        client=TestClient(app.app,base_url='http://localhost:3080')
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]):
            page=client.get(f'/receipt/{self.rid}')
            self.assertEqual(page.status_code,200);self.assertEqual(page.text.count('name="line_barcode"'),5)
            self.assertIn('name="verified_product_metadata"',page.text)
            self.assertIn('Verified barcode mappings',client.get('/products').text)
        self.approve()
        self.assertIn('5.00',client.get('/history').text)
        filtered=client.get('/history',params={'download':'true','barcode':SAMPLE_CODE}).json()
        self.assertEqual(filtered['count'],2)
        self.assertEqual(filtered['unit_price_comparison'],[{'merchant':'Example Market','unit':'pcs','count':2,'min':'9','max':'9','latest':'9','latest_date':'2024-01-01'}])
        self.assertEqual(client.get('/history',params={'download':'true','barcode':CODE}).json()['count'],0)
        self.assertEqual(client.get('/history',params={'barcode':'bad'}).status_code,400)
    def test_attachment_only_no_history(self):
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[{'journal':'10','group':'20','receipt_marked':False}]),patch.object(app,'finish_attachment'),patch.object(app,'api') as api:
            app.approve(self.rid,self.form(existing='10',remember_row=[]));api.assert_not_called()
        self.assertEqual(self.result()['count'],0)
    def test_unknown_discount_not_zero(self):
        self.approve(line_discount=['','','','',''],verified_product_metadata='',remember_row=[])
        self.assertIsNone(self.result()['rows'][0]['linked_discount']);self.assertIsNone(self.result()['rows'][0]['gross_amount'])

if __name__=='__main__':unittest.main()
