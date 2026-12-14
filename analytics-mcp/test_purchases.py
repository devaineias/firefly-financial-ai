import unittest,tempfile,sqlite3,os
from unittest.mock import patch
from pathlib import Path
from datetime import date
from decimal import Decimal
import purchases as p
class Tests(unittest.TestCase):
 def test_history(self):
  with tempfile.TemporaryDirectory() as d:
   path=Path(d)/'db'; c=sqlite3.connect(path)
   c.execute('CREATE TABLE purchase_history(receipt_id,row_index,group_id,purchase_date,merchant,product_name,category_name,currency,net_cents,discount_cents,barcode,quantity,quantity_unit,unit_price,vat_rate)')
   c.executemany('INSERT INTO purchase_history VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',[(1,i,'1','2024-01-01','Shop','Product','Groceries','EUR',650,250 if i==1 else None,'5200000000023','1','pcs','9','24') for i in range(2)]); c.commit(); c.close()
   with patch.dict(os.environ,{'PURCHASE_DB':str(path),'PURCHASE_HISTORY_URL':''}):
    r=p.history('2024-01-01','2024-01-02',limit=1); self.assertEqual(r['count'],2); self.assertEqual(r['summary'][0]['net_total'],'13.00'); self.assertEqual(r['summary'][0]['known_discount_total'],'2.50'); self.assertTrue(r['has_more']); self.assertIsNone(r['rows'][0]['linked_discount'])
    self.assertEqual(p.prices('2024-01-01','2024-01-02','5200000000023')['groups'][0]['observations'],2)
    con=p.connect(); self.assertRaises(sqlite3.OperationalError,con.execute,'DELETE FROM purchase_history'); con.close()
    self.assertEqual(p.history('2024-01-01','2024-01-02',merchant="' OR 1=1")['count'],0)
 def test_unavailable(self):
  with patch.dict(os.environ,{'PURCHASE_DB':'/nonexistent/db','PURCHASE_HISTORY_URL':''}): self.assertEqual(p.history('2024-01-01','2024-01-02')['status'],'unavailable')
 def test_direction(self):
  rows=[dict(id=str(i),date=date(2024,1,1),type=t,currency='EUR',amount=Decimal('5'),category='Example Support',notes='x'*3000) for i,t in enumerate(['deposit','withdrawal'])]
  with patch.object(p.a,'transactions',return_value=rows):
   r=p.ledger('2024-01-01','2024-01-02','withdrawal','Example Support',include_notes=True); self.assertEqual(r['count'],1); self.assertEqual(r['rows'][0]['type'],'withdrawal'); self.assertTrue(r['rows'][0]['notes_truncated'])
