import unittest
from datetime import date
import httpx
import analytics as a

def txn(i, kind, value, category='Food', currency='EUR', d='2024-11-10'):
    return {'transaction_journal_id':str(i),'type':kind,'amount':value,'currency_code':currency,'date':d+'T00:00:00+02:00','category_name':category}

def group(i, *items): return {'id':str(i),'attributes':{'transactions':list(items)}}

class Tests(unittest.TestCase):
    def test_splits_transfers_duplicates_currency(self):
        rows=a.flatten([group(1,txn(1,'deposit','100.10'),txn(2,'withdrawal','12.60'),txn(3,'withdrawal','12.60')),
                        group(2,txn(4,'transfer','500')),group(3,txn(2,'withdrawal','12.60')),
                        group(4,txn(5,'withdrawal','2.50',None,'USD'))],date(2024,11,1),date(2024,11,30))
        self.assertEqual(a.summarize(rows)['EUR']['net_cashflow'],'74.90')
        self.assertEqual(a.summarize(rows)['EUR']['expenses'],'25.20')
        self.assertEqual(a.categories(rows)['USD']['top_categories'][0]['category'],'(uncategorized)')
    def test_pagination(self):
        def handler(req):
            p=int(req.url.params['page']); return httpx.Response(200,json={'data':[group(p)],'meta':{'pagination':{'current_page':p,'total_pages':2,'total':2}}})
        with httpx.Client(base_url='http://test/api/v1/',transport=httpx.MockTransport(handler)) as c:
            self.assertEqual(len(a.get_pages('transactions',{},c)),2)
    def test_incomplete(self):
        def handler(req): return httpx.Response(200,json={'data':[group(1)],'meta':{'pagination':{'current_page':1,'total_pages':1,'total':2}}})
        with httpx.Client(base_url='http://test/api/v1/',transport=httpx.MockTransport(handler)) as c:
            with self.assertRaises(RuntimeError): a.get_pages('transactions',{},c)
    def test_forecast_missing_month(self):
        s,e=date(2024,9,1),date(2024,11,30)
        rows=a.flatten([group(1,txn(1,'deposit','300'))],s,e)
        r=a.forecast(a.monthly(rows,s,e),3)['by_currency']['EUR']
        self.assertIsNone(r['scenario'])
        self.assertEqual(r['missing_record_months'],['2024-09','2024-10'])
    def test_recurring(self):
        rows=[]
        for i,d in enumerate(['2024-09-10','2024-10-10','2024-11-10']):
            t=txn(i,'withdrawal','9.99',d=d);t.update(destination_id='20',destination_name='Example')
            rows.append(group(i,t))
        self.assertEqual(a.recurring(a.flatten(rows,date(2024,9,1),date(2024,11,30)))['candidate_count'],1)
    def test_anomalies(self):
        rows=a.flatten([group(i,txn(i,'withdrawal',str(v))) for i,v in enumerate([10,10,10,10,10,45])],date(2024,11,1),date(2024,11,30))
        self.assertEqual(a.anomalies(rows)['candidate_count'],1)

if __name__=='__main__': unittest.main()
