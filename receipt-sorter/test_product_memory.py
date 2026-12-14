import json, sqlite3, unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import app, core, product_memory as memory
from test_receipts import CAT, FORM, Form
import test_receipts

RAW='ΣΑΠ. ΕΛ. 1TEM'
NAME='Σαπούνι ελιάς'
ITEM={'raw_description':RAW,'description':'Σαπούνι λεβάντας','name_status':'expanded','amount':'12.50','category':'Household Supplies'}
EXTRACTED={'merchant':'Example Market','category':'Household Supplies','items':[ITEM],'uncertainties':[]}
RESPONSE={'data':{'id':'20','attributes':{'transactions':[{'transaction_journal_id':'10'}]}}}

class ProductMemoryTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(':memory:'); memory.init(self.con)
        self.add()
    def tearDown(self): self.con.close()
    def add(self,merchant='Example Market',raw=RAW,name=NAME,category='1'):
        memory.save(self.con,[memory.entry(merchant,raw,name,category,CAT)])
    def extract(self,merchant='Example Market',raw=RAW,amount='12.50',cat=CAT):
        x={**EXTRACTED,'merchant':merchant,'items':[{**ITEM,'raw_description':raw,'amount':amount}]}
        return memory.lookup(self.con,x,cat)
    def test_exact_lookup_and_amount_untouched(self):
        x=self.extract(raw='  '+RAW.lower()+'  ',amount='2.79'); i=x['items'][0]
        self.assertEqual((i['description'],i['category'],i['amount'],i['raw_description']), (NAME,'Groceries','2.79','  '+RAW.lower()+'  '))
        self.assertEqual(x['category'],'Groceries'); self.assertTrue(i['remembered'])
    def test_merchant_and_pack_size_isolation(self):
        for merchant,raw in [('Other shop',RAW),('Example Market',RAW.replace('1TEM','2TEM')),('Example Market',RAW.replace('.',''))]:
            self.assertNotIn('remembered',self.extract(merchant,raw)['items'][0])
    def test_no_negative_or_blank_lookup(self):
        for raw,amt in [(RAW,'-1.00'),('', '1.00'),(RAW,'bad')]:
            self.assertNotIn('remembered',self.extract(raw=raw,amount=amt)['items'][0])
    def test_replace_mapping(self):
        self.add(name='Corrected',category='2'); self.assertEqual(self.extract()['items'][0]['description'],'Corrected')
        self.assertEqual(self.extract()['items'][0]['category'],'Household Supplies')
        self.assertEqual(self.con.execute('SELECT count(*) FROM product_memory').fetchone()[0],1)
    def test_removed_category(self):
        x=self.extract(cat={**CAT,'categories':CAT['categories'][1:]})
        self.assertEqual(x['items'][0]['description'],NAME); self.assertEqual(x['items'][0]['category'],'')
        self.assertTrue(x['items'][0]['remembered_category_missing']); self.assertEqual(x['category'],'')
    def test_rename_category(self):
        x=self.extract(cat={**CAT,'categories':[{'id':'1','name':'Food'}]})
        self.assertEqual(x['items'][0]['category'],'Food')
    def test_mixed_receipt(self):
        x={**EXTRACTED,'items':[dict(ITEM),{'description':'Soap','category':'Household Supplies','amount':'1'}]}
        memory.lookup(self.con,x,CAT); self.assertEqual(x['category'],'')
    def test_invalid_manual_entry(self):
        for args in [('',RAW,NAME,'1'),('Example Market','',NAME,'1'),('Example Market',RAW,'','1'),('Example Market',RAW,NAME,'99')]:
            with self.assertRaises(core.ReceiptError): memory.entry(*args,CAT)
    def test_conflicting_rows(self):
        x={**EXTRACTED,'items':[dict(ITEM),dict(ITEM)]}
        f=Form({'merchant':'Example Market','remember_row':['0','1']})
        rows=[{'description':NAME,'category':'1','amount':'1.00'},{'description':'Other','category':'2','amount':'2.00'}]
        with self.assertRaises(core.ReceiptError): memory.approved_entries(f,x,CAT,rows)

class MemoryIntegrationTests(unittest.TestCase):
    setUp=test_receipts.StateTests.setUp
    tearDown=test_receipts.StateTests.tearDown
    def form(self,remember=True,**kw):
        return Form({**FORM,'verified':'yes','no_duplicate':'yes','category':'1','budget':'3',
            'line_desc':[NAME,'','',''],'line_amount':['12.50','','',''],
            'line_category':['1','','',''],'line_budget':['3','','',''],
            'remember_row':['0'] if remember else [],**kw})
    def prepare(self): app.update(self.rid,extracted=json.dumps(EXTRACTED,ensure_ascii=False))
    def saved(self):
        with app.db() as c: return [dict(r) for r in c.execute('SELECT * FROM product_memory')]
    def test_success_and_persistence_and_corrected_notes(self):
        self.prepare()
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api',return_value=RESPONSE) as api:
            app.approve(self.rid,self.form(note='My note'))
            note=api.call_args.kwargs['json']['transactions'][0]['notes']
        self.assertIn(NAME,note); self.assertIn(RAW,note); self.assertIn('My note',note); self.assertNotIn(ITEM['description'],note)
        app.init(); self.assertEqual(self.saved()[0]['product_name'],NAME)
        self.assertEqual(app.get(self.rid)['status'],'imported')
    def test_split_learning(self):
        self.prepare()
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api',return_value=RESPONSE) as api:
            app.approve(self.rid,self.form(split='yes'))
            self.assertEqual(api.call_args.kwargs['json']['transactions'][0]['description'],NAME)
        self.assertEqual(len(self.saved()),1)
    def test_no_opt_in_no_learning(self):
        self.prepare()
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api',return_value=RESPONSE): app.approve(self.rid,self.form(remember=False))
        self.assertEqual(self.saved(),[])
    def test_no_learning_on_uncertain_write(self):
        self.prepare()
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api',side_effect=TimeoutError): app.approve(self.rid,self.form())
        self.assertEqual(self.saved(),[]); self.assertEqual(app.get(self.rid)['status'],'uncertain')
    def test_no_learning_from_manual_or_discount_rows(self):
        self.prepare()
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api') as api:
            for f in [self.form(remember_row=['1']),self.form(line_amount=['-1','','','']),self.form(line_category=['99','','',''])]:
                with self.assertRaises(core.ReceiptError): app.approve(self.rid,f)
            api.assert_not_called()
        self.assertEqual(self.saved(),[])
    def test_attach_only_does_not_learn(self):
        self.prepare()
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[{'journal':'10','group':'20','receipt_marked':False}]),patch.object(app,'finish_attachment') as finish:
            with self.assertRaises(core.ReceiptError): app.approve(self.rid,self.form(existing='10'))
            finish.assert_not_called()
        self.assertEqual(self.saved(),[])
    def test_dictionary_failure_does_not_retry_write(self):
        self.prepare()
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]),patch.object(app,'api',return_value=RESPONSE) as api,patch.object(memory,'save',side_effect=sqlite3.Error('failure')):
            app.approve(self.rid,self.form())
            with self.assertRaises(core.ReceiptError): app.approve(self.rid,self.form())
            self.assertEqual(api.call_count,1)
        self.assertEqual(app.get(self.rid)['status'],'imported'); self.assertIn('dictionary save failed',app.get(self.rid)['error'])
    def test_ui_manual_save_lookup_and_delete(self):
        self.prepare(); client=TestClient(app.app,base_url='http://localhost:3080')
        f={'csrf':app.CSRF,'merchant':'Example Market','raw_label':RAW,'product_name':NAME,'category_id':'1'}
        with patch.object(app,'catalog',return_value=CAT),patch.object(app,'candidates',return_value=[]):
            self.assertEqual(client.post('/products/save',data={**f,'csrf':'bad'}).status_code,403)
            self.assertEqual(client.post('/products/save',data=f).status_code,200)
            self.assertIn(NAME,client.get('/products').text)
            review=client.get(f'/receipt/{self.rid}').text
            self.assertIn(NAME,review); self.assertIn('Remembered product',review); self.assertIn('name="remember_row"',review)
            self.assertNotIn(NAME,app.get(self.rid)['extracted']) # original evidence stays intact
            self.assertEqual(client.post('/products/delete',data=f).status_code,200)
        self.assertEqual(self.saved(),[])

if __name__=='__main__': unittest.main()
