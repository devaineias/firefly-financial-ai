import os, sqlite3, tempfile, threading, unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import purchases as p
import purchase_gateway as g
import httpx


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        db=Path(self.tmp.name)/'sample.sqlite3'
        with closing(sqlite3.connect(db)) as c, c:
            c.execute('CREATE TABLE purchase_history(receipt_id,row_index,group_id,purchase_date,merchant,product_name,category_name,currency,net_cents,discount_cents,barcode,quantity,quantity_unit,unit_price,vat_rate)')
            c.execute('CREATE TABLE private_data(secret TEXT)');c.execute("INSERT INTO private_data VALUES ('do not expose')")
            c.execute('INSERT INTO purchase_history VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(1,0,'10','2025-01-02','Example Market','Bread','Groceries','EUR',150,25,'','1','pcs','1.75','13'))
        env=patch.dict(os.environ,{'PURCHASE_DB':str(db),'PURCHASE_HISTORY_URL':''});env.start();self.addCleanup(env.stop)
        self.server=g.Server(('127.0.0.1',0),g.Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.url=f'http://127.0.0.1:{self.server.server_port}'
    def test_api_roundtrip(self):
        with patch.dict(os.environ,{'PURCHASE_HISTORY_URL':self.url}):
            x=p.history('2025-01-01','2025-01-03');self.assertEqual(x['count'],1);self.assertEqual(x['summary'][0]['known_discount_total'],'0.25')
            self.assertEqual(p.history('2025-01-01','2025-01-03',merchant='Other')['count'],0)
    def test_no_arbitrary_query_or_write(self):
        self.assertEqual(httpx.get(self.url+'/private_data',trust_env=False).status_code,404)
        self.assertEqual(httpx.get(self.url+'/history?start=2025-01-01&end=2025-01-03&sql=SELECT',trust_env=False).status_code,400)
        self.assertEqual(httpx.post(self.url+'/history',trust_env=False).status_code,405)
        self.assertEqual(httpx.get(self.url+'/history?start=2025-01-01&start=2025-01-02&end=2025-01-03',trust_env=False).status_code,400)
    def test_failure_is_not_empty(self):
        with patch.dict(os.environ,{'PURCHASE_HISTORY_URL':'http://127.0.0.1:1'}):
            self.assertEqual(p.history('2025-01-01','2025-01-03')['status'],'unavailable')
    def test_bounds(self):
        with self.assertRaises(ValueError): p.history('2025-01-01','2025-01-03',limit=51)
        with self.assertRaises(ValueError): p.prices('2025-01-01','2025-01-03','bad')
