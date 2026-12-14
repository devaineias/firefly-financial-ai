import unittest
from datetime import date
from decimal import Decimal as D
from unittest.mock import patch
import analytics as a
import advanced as v
import report
from test_analytics import txn,group

S=date(2024,9,1); E=date(2024,11,30)
def rows(*ts): return a.flatten([group(i,t) for i,t in enumerate(ts)],S,E)
def t(i,kind,amount,cat='Food',d='2024-11-10',currency='EUR',**fields):
    x=txn(i,kind,amount,cat,currency,d);x.update(fields);return x

class AdvancedTests(unittest.TestCase):
    def test_classification_exact_and_unknown(self):
        x=rows(t(1,'withdrawal','30','Food'),t(2,'withdrawal','10','Entertainment'),t(3,'withdrawal','5','Other'))
        r=v.spending(x,{'categories':{'essential':['food'],'discretionary':['Entertainment']}})['by_currency']['EUR']
        self.assertEqual(r['groups']['essential']['amount'],'30'); self.assertEqual(r['groups']['unclassified']['amount'],'5');self.assertEqual(r['gross_expenses'],'45')
    def test_classification_overlap(self):
        with self.assertRaises(ValueError): v.spending(rows(t(1,'withdrawal','1')),{'categories':{'essential':['Food'],'one_time':['food']}})
    def test_merchants_by_id_and_currency(self):
        x=rows(t(1,'withdrawal','20',destination_id='5',destination_name='Old name'),t(2,'withdrawal','30',destination_id='5',destination_name='New name'),t(3,'withdrawal','5',destination_id='6',destination_name='Other'),t(4,'withdrawal','7',currency='USD',destination_id='5',destination_name='New name'))
        r=v.merchants(x,1);self.assertEqual(r['EUR']['merchants'][0]['expenses'],'50');self.assertEqual(r['EUR']['remaining_expenses'],'5');self.assertEqual(r['USD']['total_expenses'],'7')
    def test_refund_cross_period_and_cashflow_invariance(self):
        p=rows(t(1,'withdrawal','60',d='2024-09-10'))[0]
        x=rows(t(2,'deposit','20',d='2024-11-10'),t(3,'deposit','100'),t(4,'withdrawal','30'))
        cfg={'refunds':[{'refund_id':'2','refund_date':'2024-11-10','purchase_id':'1','purchase_date':'2024-09-10'}]}
        r=v.adjusted_refunds(x,cfg,lambda s,e:[p])['by_currency']['EUR']
        self.assertEqual(r['income_excluding_confirmed_refunds'],'100');self.assertEqual(r['net_expenses'],'10');self.assertEqual(r['net_cashflow'],a.summarize(x)['EUR']['net_cashflow']);self.assertEqual(r['net_category_expenses']['Food'],'10')
    def test_unmatched_and_overrefund(self):
        x=rows(t(1,'withdrawal','10'),t(2,'deposit','11'))
        self.assertEqual(v.adjusted_refunds(x,{})['by_currency']['EUR']['income_excluding_confirmed_refunds'],'11')
        with self.assertRaises(ValueError): v.adjusted_refunds(x,{'refunds':[{'refund_id':'2','refund_date':'2024-11-10','purchase_id':'1','purchase_date':'2024-11-10'}]})
    def test_multiple_partial_refunds(self):
        x=rows(t(1,'withdrawal','30'),t(2,'deposit','10'),t(3,'deposit','20'))
        cfg={'refunds':[{'refund_id':str(i),'refund_date':'2024-11-10','purchase_id':'1','purchase_date':'2024-11-10'} for i in (2,3)]}
        self.assertEqual(v.adjusted_refunds(x,cfg)['by_currency']['EUR']['net_expenses'],'0')
    def test_budget_full_limit_no_fx(self):
        x=rows(t(1,'withdrawal','80',d='2024-11-02',budget_id='7'),t(2,'withdrawal','30',budget_id='7'),t(3,'withdrawal','8',currency='USD',budget_id='7'),t(4,'withdrawal','50',budget_id='8'))
        def pages(resource,params):
            if resource=='budgets': return [{'id':'7','attributes':{'name':'Food'}}]
            return [{'id':'2','attributes':{'start':'2024-11-01','end':'2024-11-30','budget_id':'7','currency_code':'EUR','amount':'100'}}]
        def fetch(s,e):
            self.assertEqual(s,date(2024,11,1)); self.assertEqual(e,date(2024,11,15));return x
        with patch.object(a,'today',return_value=date(2024,12,13)):
            r=v.budget_report(date(2024,11,10),date(2024,11,15),fetch,pages)['limits'][0]
        self.assertEqual(r['gross_spent'],'110');self.assertEqual(r['remaining'],'-10');self.assertEqual(r['status'],'over');self.assertEqual(r['other_currency_spending'],{'USD':'8'})
    def test_net_worth_map_and_array(self):
        for payload in ({'net-worth-in-EUR':{'monetary_value':'-12.40'}},[{'key':'net-worth-in-EUR','monetary_value':'-12.40'}]):
            self.assertEqual(v.net_worth(E,lambda d:payload)['by_currency'],{'EUR':'-12.40'})
        with self.assertRaises(RuntimeError):v.net_worth(E,lambda d:{})
    def test_history_month_ends(self):
        with patch.object(a,'today',return_value=date(2024,12,13)):
            r=v.history(3,lambda d:{'as_of':d.isoformat(),'by_currency':{'EUR':'123'}})
        self.assertEqual([x['as_of'] for x in r['points']],['2024-09-30','2024-10-31','2024-11-30'])
    def test_score_transparent(self):
        x=rows(*[t(i,'deposit','100',d=f'2024-{m:02}-10') for i,m in enumerate([9,10,11])],*[t(i+5,'withdrawal','80',d=f'2024-{m:02}-10') for i,m in enumerate([9,10,11])])
        r=v.health(a.monthly(x,S,E),{'target_savings_rate_pct':20})['by_currency']['EUR'];self.assertEqual(r['score'],'100.00')
        self.assertIsNone(v.health(a.monthly(x[:1],S,E),{})['by_currency']['EUR']['score'])
    def test_recurring_no_double_count(self):
        x=rows(*[t(i,'deposit','100',d=f'2024-{m:02}-10') for i,m in enumerate([9,10,11])],*[t(i+5,'withdrawal','20',d=f'2024-{m:02}-10',destination_id='5',destination_name='Bill') for i,m in enumerate([9,10,11])],*[t(i+10,'withdrawal','30',d=f'2024-{m:02}-10') for i,m in enumerate([9,10,11])])
        r=v.recurring_scenario(x,a.monthly(x,S,E),3,{})['by_currency']['EUR'];self.assertEqual(r['monthly_net_scenario'],'50.00');self.assertEqual(r['estimated_recurring_monthly_expenses'],'20.00');self.assertEqual(r['cumulative_net_scenario'],'150.00')
    def test_firefly_confirmed_links(self):
        x=rows(t(1,'withdrawal','30'),t(2,'deposit','10'),t(3,'deposit','20'))
        def pages(resource,params):
            return [{'attributes':{'link_type_name':'Refund','inward_id':'1','outward_id':str(i)}} for i in (2,3)]+[{'attributes':{'link_type_name':'Related','inward_id':'1','outward_id':'999'}}]
        cfg=v.linked_refund_config(x,{'use_firefly_refund_links':True},pages)
        self.assertEqual(len(cfg['refunds']),2);self.assertEqual(v.adjusted_refunds(x,cfg)['by_currency']['EUR']['net_expenses'],'0')
    def test_chart_escapes_text(self):
        x=report.chart([{'as_of':'2024-11-30','by_currency':{'<script>':'5'}}]);self.assertNotIn('<script>',x);self.assertIn('&lt;script&gt;',x)

if __name__=='__main__':unittest.main()
