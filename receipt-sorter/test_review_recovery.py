"""Regression tests for the beta.3 review/import failure cases."""
import asyncio
import json
import sqlite3
import threading
import time
import unittest
from unittest.mock import patch

import httpx
import requests
from fastapi.testclient import TestClient

import app
import core
import product_memory as memory
import product_history as history
import test_receipts as fixtures

CAT = fixtures.CAT
RESPONSE = {'data': {'id': '20', 'attributes': {'transactions': [
    {'transaction_journal_id': '10'}]}}}


class ReviewRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.StateTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.rid = self.fixture.rid
        self.client = TestClient(app.app, base_url='http://localhost:3080')
        self.url = f'/receipt/{self.rid}'
        for mock in (patch.object(app, 'catalog', return_value=CAT),
                     patch.object(app, 'candidates', return_value=[])):
            mock.start()
            self.addCleanup(mock.stop)

    def form(self, **kw):
        return dict(self.fixture.form(**kw), csrf=app.CSRF)

    def test_health_checks_local_schema_only(self):
        with patch.object(app,'catalog',side_effect=AssertionError('unexpected Firefly call')):
            response=self.client.get('/health')
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json(),{'status':'ok'})
        with patch.object(app,'DB',app.STATE/'empty.sqlite'):
            self.assertEqual(self.client.get('/health').status_code,503)

    def test_explicit_rejections_return_to_review(self):
        for status in (400, 401, 403, 404, 405, 413, 415, 422):
            with self.subTest(status=status):
                with patch.object(app, 'api', side_effect=core.FireflyHTTPError('POST','transactions',status)) as api:
                    res=self.client.post(self.url+'/approve',data=self.form(merchant='Corrected shop'))
                self.assertEqual(res.status_code,200)
                row=app.get(self.rid)
                self.assertEqual(row['status'],'review')
                self.assertIsNone(row['group_id'])
                self.assertEqual(json.loads(row['draft'])['merchant'],'Corrected shop')
                self.assertEqual(api.call_count,1)
        with patch.object(app,'api',return_value=RESPONSE):
            self.client.post(self.url+'/approve',data=self.form())
        self.assertEqual(app.get(self.rid)['status'],'imported')

    def test_api_classifies_http_status_without_body(self):
        response=requests.Response()
        response.status_code=422
        response._content=b'private response'
        with patch.dict(core.os.environ,{'FIREFLY_PAT':'synthetic'}),patch.object(core.requests,'request',return_value=response):
            with self.assertRaises(core.FireflyHTTPError) as err:
                core.api('POST','transactions')
        self.assertTrue(err.exception.rejected)
        self.assertNotIn('private response',str(err.exception))

    def test_uncertain_errors_stay_blocked_and_require_manual_recovery(self):
        for error in (TimeoutError(),core.FireflyHTTPError('POST','transactions',500),
                      core.FireflyHTTPError('POST','transactions',409),
                      core.FireflyHTTPError('POST','transactions',429),ValueError()):
            with self.subTest(error=type(error).__name__):
                with patch.object(app,'api',side_effect=error) as api:
                    self.client.post(self.url+'/approve',data=self.form(merchant='Saved shop'))
                    self.assertEqual(app.get(self.rid)['status'],'uncertain')
                    self.assertEqual(self.client.post(self.url+'/approve',data=self.form()).status_code,409)
                    self.assertEqual(api.call_count,1)
                self.assertEqual(self.client.post(self.url+'/recover',data={'csrf':app.CSRF}).status_code,400)
                self.assertEqual(self.client.post(self.url+'/recover',data={'csrf':'invalid','confirmed_absent':'yes'}).status_code,403)
                res=self.client.post(self.url+'/recover',data={'csrf':app.CSRF,'confirmed_absent':'yes'})
                self.assertEqual(res.status_code,200)
                self.assertEqual(app.get(self.rid)['status'],'review')
                self.assertIn('Saved shop',res.text)

    def test_invalid_success_response_is_uncertain(self):
        with patch.object(app,'api',return_value={'data':{'id':None,'attributes':{'transactions':[{'transaction_journal_id':'10'}]}}}):
            self.client.post(self.url+'/approve',data=self.form())
        self.assertEqual(app.get(self.rid)['status'],'uncertain')

    def test_confirmed_group_cannot_be_reopened(self):
        app.update(self.rid,status='uncertain',group_id='20')
        self.assertEqual(self.client.post(self.url+'/recover',data={'csrf':app.CSRF,'confirmed_absent':'yes'}).status_code,409)

    def test_draft_survives_validation_failure_restart_and_catalog_failure(self):
        # Stored extraction has one row plus three editable empty rows.
        x={'items':[{'description':'Original','raw_description':'PRINTED','amount':'10.00','category':'Groceries'}],
           'date':'2024-01-01','total':'10.00','merchant':'Original shop','currency':'EUR'}
        app.update(self.rid,extracted=json.dumps(x))
        values=self.form(verified='',merchant='Corrected <shop>',description='Corrected title',note='My corrected note',
            split='yes',line_desc=['Corrected product','Extra product','',''],line_amount=['7.00','3.00','',''],
            line_discount=['2.00','','',''],line_category=['1','2','',''],line_budget=['3','3','',''],
            line_barcode=['5200000000016','','',''],line_quantity=['2','','',''],line_quantity_unit=['pcs','','',''],
            line_unit_price=['4.50','','',''],line_vat_rate=['13','','',''],remember_row=['0'],
            no_duplicate='yes',override_duplicate='yes',attach='')
        with patch.object(app,'api') as api:
            response=self.client.post(self.url+'/approve',data=values)
            api.assert_not_called()
        self.assertEqual(response.status_code,200)
        draft=json.loads(app.get(self.rid)['draft'])
        self.assertNotIn('csrf',draft)
        self.assertNotIn('verified',draft)
        self.assertNotIn('no_duplicate',draft)
        self.assertEqual(json.loads(app.get(self.rid)['extracted']),x)
        app.init()
        with patch.object(app,'catalog',side_effect=core.ReceiptError('Offline')):
            html=self.client.get(self.url).text
        for expected in ('Corrected &lt;shop&gt;','Corrected title','My corrected note','Corrected product',
                         'Extra product','5200000000016','value="4.50"','Previously selected ID 1'):
            self.assertIn(expected,html)
        self.assertEqual(html.count('name="line_desc"'),4)
        self.assertIn('name="remember_row" value="0" checked',html)
        self.assertNotIn('name="attach" value="yes" checked',html)

    def test_skip_requires_confirmation_and_restore_preserves_state(self):
        app.update(self.rid,status='failed',error='Extraction failed')
        self.assertEqual(self.client.post(self.url+'/skip',data={'csrf':app.CSRF}).status_code,400)
        self.assertEqual(self.client.post(self.url+'/skip',data={'csrf':app.CSRF,'confirm_skip':'yes'}).status_code,200)
        self.assertEqual(app.ingest(self.fixture.raw,'same.png'),self.rid)
        self.assertEqual(app.get(self.rid)['status'],'skipped')
        self.assertEqual(self.client.post(self.url+'/restore',data={'csrf':app.CSRF}).status_code,200)
        self.assertEqual(app.get(self.rid)['status'],'failed')
        self.assertEqual(app.get(self.rid)['error'],'Extraction failed')
        self.assertEqual(self.client.post(self.url+'/restore',data={'csrf':app.CSRF}).status_code,409)

    def test_old_schema_migrates_without_touching_existing_extraction(self):
        with app.db() as c:
            c.execute('ALTER TABLE receipts DROP COLUMN draft')
            c.execute('ALTER TABLE receipts DROP COLUMN skipped_from')
        old=app.get(self.rid)
        app.init()
        row=app.get(self.rid)
        self.assertEqual({k:row[k] for k in old},old)
        self.assertEqual(row['draft'],'')

    def test_confirmed_attachment_rejection_cannot_reimport(self):
        with patch.object(app,'api',return_value=RESPONSE),patch.object(app,'attach',side_effect=core.FireflyHTTPError('POST','attachments',422)):
            self.client.post(self.url+'/approve',data=self.form(attach='yes'))
        self.assertEqual(app.get(self.rid)['status'],'attachment_pending')
        self.assertEqual(app.get(self.rid)['group_id'],'20')
        self.assertEqual(self.client.post(self.url+'/approve',data=self.form()).status_code,409)

    def test_lock_wait_does_not_block_event_loop(self):
        # A long-lived lock simulates an approval waiting for Firefly.
        locked=threading.Event()
        release=threading.Event()
        def hold():
            with app.LOCK:
                locked.set()
                release.wait(2)
        thread=threading.Thread(target=hold)
        thread.start()
        self.assertTrue(locked.wait(1))
        async def run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='http://localhost:3080') as client:
                task=asyncio.create_task(client.post(self.url+'/skip',data={'csrf':app.CSRF,'confirm_skip':'yes'}))
                try:
                    start=time.monotonic()
                    await asyncio.sleep(.05)
                    res=await client.get('/')
                    self.assertEqual(res.status_code,200)
                    self.assertLess(time.monotonic()-start,1)
                    self.assertFalse(task.done())
                finally:
                    release.set()
                    await task
        try: asyncio.run(run())
        finally:
            release.set()
            thread.join()


class GreekMatchingTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(':memory:')
        self.con.row_factory=sqlite3.Row
        self.addCleanup(self.con.close)
        memory.init(self.con)
        history.init(self.con)

    def test_legacy_keys_preserved_and_variants_match(self):
        # Existing beta.3 keys contain casefolded accents, not accent-free keys.
        memory.save(self.con,[memory.entry('Σκλαβενίτης','ΓΆΛΑ 1L','Γάλα 1L','1',CAT)])
        x={'merchant':'ΣΚΛΑΒΕΝΙΤΗΣ','items':[{'raw_description':'ΓΑΛΑ 1L','description':'Original','amount':'1.00'}]}
        memory.lookup(self.con,x,CAT)
        self.assertEqual(x['items'][0]['description'],'Γάλα 1L')
        self.assertEqual(self.con.execute('SELECT merchant FROM product_memory').fetchone()[0],'Σκλαβενίτης')
        self.assertNotEqual(core.normalize('ΓΑΛΑ 1L'),core.normalize('ΓΑΛΑ 2L'))
        self.assertEqual(core.normalize('Σκλαβενίτης'),core.normalize('ΣΚΛΑΒΕΝΙΤΗΣ'))

    def test_conflicting_accent_variants_not_silently_merged(self):
        memory.save(self.con,[memory.entry('Σκλαβενίτης','ΓΑΛΑ','Name A','1',CAT),
                              memory.entry('ΣΚΛΑΒΕΝΙΤΗΣ','ΓΑΛΑ','Name B','2',CAT)])
        x={'merchant':'ΣΚΛΑΒΕΝΙΤΗΣ','items':[{'raw_description':'ΓΑΛΑ','description':'Original','category':'Groceries','amount':'1.00'}]}
        memory.lookup(self.con,x,CAT)
        self.assertEqual(x['items'][0]['description'],'Original')
        self.assertEqual(x['items'][0]['category'],'')
        self.assertIn('Conflicting',x['items'][0]['memory_warning'])
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM product_memory').fetchone()[0],2)

    def test_barcode_and_catalog_matching(self):
        code='5200000000016'
        history.save_mapping(self.con,history.mapping('Σκλαβενίτης',code,'Milk','1',CAT))
        x={'merchant':'ΣΚΛΑΒΕΝΙΤΗΣ','items':[{'barcode':code,'barcode_evidence':'ocr','description':'Original','amount':'1.00'}]}
        history.lookup(self.con,x,CAT)
        self.assertEqual(x['items'][0]['description'],'Milk')
        shops=[{'name':'Σκλαβενίτης','id':'12'}]
        self.assertEqual(core.unique_named(shops,'ΣΚΛΑΒΕΝΙΤΗΣ')['id'],'12')
        self.assertIsNone(core.unique_named(shops+[{'name':'ΣΚΛΑΒΕΝΙΤΗΣ','id':'13'}],'ΣΚΛΑΒΕΝΙΤΗΣ'))

    def test_history_merchant_filter_and_price_group(self):
        for rid,shop in enumerate(('ΣΚΛΑΒΕΝΙΤΗΣ','Σκλαβενίτης'),1):
            history.save_history(self.con,rid,str(rid),{'date':'2024-01-01','merchant':shop},[
                {'row_index':0,'amount':'1.00','description':'Milk 1L','category_name':'Groceries',
                 'barcode':'5200000000016','quantity_unit':'pcs','unit_price':'1.00'}])
        result=history.query(self.con,barcode='5200000000016',merchant='Σκλαβενιτης')
        self.assertEqual(result['count'],2)
        self.assertEqual(len(result['unit_price_comparison']),1)
