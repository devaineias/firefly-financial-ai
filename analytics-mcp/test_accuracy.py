import unittest
from datetime import date
from decimal import Decimal as D
from test_advanced import rows,t,S,E
import accuracy as q
import analytics as a

CFG={'target_savings_rate_pct':20,'categories':{'essential':['Groceries'],'discretionary':['Dining Out'],'one_time':['Electronics']}}

def sample():
    return rows(t(1,'deposit','500','Example Support','2024-10-05'),t(2,'withdrawal','200','Groceries','2024-10-06'),t(3,'withdrawal','50','Dining Out','2024-10-07'),t(4,'withdrawal','700','Electronics','2024-10-08'),t(5,'deposit','500','Example Support','2024-11-05'),t(6,'withdrawal','220','Groceries'),t(7,'withdrawal','60','Dining Out'),t(8,'withdrawal','10','Example Support'),t(9,'withdrawal','900','Groceries',currency='USD'))

class AccuracyTests(unittest.TestCase):
    def test_quality_directions_missing_month_currency(self):
        r=q.data_quality(sample(),S,E,CFG)
        self.assertEqual(r['months'][0]['coverage_status'],'no_recorded_activity')
        f=next(c for c in r['category_directions'] if c['category']=='Example Support')
        self.assertEqual((f['recorded_deposits'],f['recorded_withdrawals']),('1000','10'))
        self.assertEqual(r['unclassified_withdrawals']['total'],'10')
        self.assertEqual(r['recorded_totals']['expenses'],'1240')
    def test_provisional_exact_budget_excludes_missing_month(self):
        r=q.budget_recommendation(sample(),S,E,CFG,'500')
        self.assertEqual(r['months_used'],['2024-10','2024-11'])
        self.assertEqual(r['status'],'provisional_plan')
        self.assertEqual(r['historical_monthly_averages']['one_time'],'350.00')
        p=r['plan'];self.assertEqual(p['firefly_monthly_limits'],{'Needs':'210.00','Wants':'55.00','Irregular Purchases':'130.00'})
        self.assertEqual(p['unclassified_hold'],'5.00')
        self.assertEqual(sum((D(p[k]) for k in ('total_firefly_limits','target_savings','unclassified_hold','unallocated_buffer')),D(0)),D(500))
    def test_infeasible_target_no_overspend(self):
        r=q.budget_recommendation(sample(),S,E,CFG,'500','60')
        self.assertEqual(r['status'],'infeasible_at_target');self.assertIsNone(r['plan']);self.assertEqual(r['constraint_details']['shortfall'],'15.00')
    def test_decision_infeasible_at_zero_savings(self):
        r=q.budget_recommendation(rows(t(1,'withdrawal','301.10','Groceries','2024-10-06'),t(2,'withdrawal','301.10','Groceries'),t(3,'withdrawal','292.07','Example Support','2024-10-07'),t(4,'withdrawal','292.07','Example Support'),t(5,'withdrawal','81.13','Dining Out','2024-10-08'),t(6,'withdrawal','81.13','Dining Out')),S,E,CFG,'500','20','90')
        d=r['decision']; self.assertIsNone(r['plan'])
        self.assertFalse(d['feasible_at_zero_savings']); self.assertFalse(d['reducing_savings_alone_can_restore_feasibility'])
        self.assertEqual(d['minimum_allocation_excluding_wants_and_savings'],'685.00')
        self.assertEqual(d['shortfall_at_target'],'285.00'); self.assertEqual(d['shortfall_at_zero_savings'],'185.00')
        self.assertEqual(d['funding_required_for_fixed_target_savings_amount_excluding_wants'],'785.00')
        self.assertEqual(d['funding_required_for_target_savings_rate_excluding_wants'],'856.25')
        self.assertEqual(d['funding_required_for_target_savings_rate_including_baseline_wants'],'958.75')
        self.assertEqual(d['full_baseline_shortfall_at_target'],'367.00'); self.assertIsNone(d['maximum_feasible_savings_rate_pct_before_wants'])
        self.assertIsNone(r['constraint_details']['max_savings_after_minimum_before_wants'])
    def test_decision_lower_savings_can_help_only_if_minimum_affordable(self):
        r=q.budget_recommendation(sample(),S,E,CFG,'500','60')
        d=r['decision']; self.assertTrue(d['feasible_at_zero_savings']); self.assertTrue(d['reducing_savings_alone_can_restore_feasibility'])
        self.assertEqual(d['shortfall_at_zero_savings'],'0.00'); self.assertEqual(d['maximum_feasible_savings_rate_pct_before_wants'],'57.00')
    def test_decision_full_savings_target_no_finite_funding_for_positive_cost(self):
        d=q.budget_recommendation(sample(),S,E,CFG,'500','100')['decision']
        self.assertIsNone(d['funding_required_for_target_savings_rate_excluding_wants'])
        self.assertIsNone(d['funding_required_for_target_savings_rate_including_baseline_wants'])
    def test_decision_funding_rounds_up_to_cent(self):
        d=q.budget_recommendation(sample(),S,E,CFG,'500','30')['decision']
        self.assertEqual(d['funding_required_for_target_savings_rate_excluding_wants'],'307.15')
    def test_decision_feasible_budget_keeps_original_allocation(self):
        r=q.budget_recommendation(sample(),S,E,CFG,'500','20','90')
        self.assertTrue(r['decision']['feasible_at_requested_target'])
        self.assertEqual(r['decision']['shortfall_at_target'],'0.00'); self.assertEqual(r['plan']['target_savings'],'100.00')
    def test_explicit_reserve_and_reduced_wants(self):
        r=q.budget_recommendation(sample(),S,E,CFG,'500','20','170')['plan']
        self.assertEqual(r['firefly_monthly_limits']['Wants'],'15.00');self.assertEqual(r['wants_reduced_vs_baseline'],'40.00')
    def test_explicit_small_reserve_leaves_buffer(self):
        p=q.budget_recommendation(sample(),S,E,CFG,'500','20','90')['plan']
        self.assertEqual(p['unallocated_buffer'],'40.00')
    def test_confirmed_zero_month_and_excluded_month(self):
        cfg={**CFG,'confirmed_complete_months':{'EUR':['2024-09','2024-11']},'known_incomplete_months':{'EUR':['2024-10']}}
        r=q.budget_recommendation(sample(),S,E,cfg,'500')
        self.assertEqual(r['months_used'],['2024-09','2024-11']); self.assertEqual(r['historical_monthly_averages']['essential'],'110.00')
    def test_confirmed_only_no_mixing(self):
        r=q.budget_recommendation(sample(),S,E,{**CFG,'confirmed_complete_months':{'EUR':['2024-11']}},'500')
        self.assertEqual(r['status'],'insufficient_history');self.assertEqual(r['months_used'],['2024-11'])
    def test_missing_funding_no_guess(self):
        r=q.budget_recommendation(sample(),S,E,CFG)
        self.assertEqual(r['status'],'funding_required'); self.assertIsNone(r['plan'])
    def test_explicit_configuration_and_override(self):
        cfg={**CFG,'budget_planning':{'monthly_funding_eur':'500','irregular_reserve_eur':'90'}}
        r=q.budget_recommendation(sample(),S,E,cfg)
        self.assertEqual(r['funding_source'],'local_config');self.assertEqual(r['plan']['firefly_monthly_limits']['Irregular Purchases'],'90.00')
        r=q.budget_recommendation(sample(),S,E,cfg,'600')
        self.assertEqual(r['funding_source'],'explicit_argument');self.assertEqual(r['plan']['total_allocated_including_savings_and_holds'],'600.00')
    def test_invalid_funding_and_conflicting_coverage(self):
        with self.assertRaises(ValueError):q.budget_recommendation(sample(),S,E,CFG,'500.123')
        with self.assertRaises(ValueError):q.coverage(sample(),S,E,{**CFG,'confirmed_complete_months':{'EUR':['2024-10']},'known_incomplete_months':{'EUR':['2024-10']}})
    def test_partial_month_never_eligible(self):
        s=date(2024,10,10)
        r=q.budget_recommendation(sample(),s,E,CFG,'500')
        self.assertEqual(r['months_used'],['2024-11']);self.assertEqual(r['status'],'insufficient_history')
    def test_forecast_missing_month_no_zero(self):
        r=a.forecast(a.monthly(sample(),S,E),3)['by_currency']['EUR']
        self.assertIsNone(r['scenario'])
    def test_category_average_same_denominator(self):
        r=q.budget_recommendation(sample(),S,E,CFG,'500')
        c=next(x for x in r['historical_category_monthly_averages'] if x['category']=='Groceries')
        self.assertEqual(c['gross_monthly_average'],'210.00')
    def test_known_incomplete_forecast(self):
        r=q.forecast_coverage({'by_currency':{'EUR':{'scenario':'example'}}},sample(),S,E,{**CFG,'known_incomplete_months':{'EUR':['2024-10']}})
        self.assertIsNone(r['by_currency']['EUR']['scenario'])
    def test_funding_cents_and_savings_round_up(self):
        p=q.budget_recommendation(sample(),S,E,CFG,'500.01','20')['plan']
        self.assertEqual(p['target_savings'],'100.01');self.assertEqual(p['total_allocated_including_savings_and_holds'],'500.01')

if __name__=='__main__':unittest.main()
