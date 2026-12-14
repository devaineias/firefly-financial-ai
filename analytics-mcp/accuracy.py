"""Read-only ledger coverage and deterministic EUR budget planning."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
import analytics as a
import advanced as v

Z = D(0)
CENT = D('0.01')
CLASSES = ('essential', 'discretionary', 'one_time', 'unclassified')


def cash(n):
    return a.money(n.quantize(CENT, rounding=ROUND_HALF_UP))


def month_set(cfg, key, currency):
    mapping = cfg.get(key, {})
    if not isinstance(mapping, dict):
        raise ValueError(f'{key} must map currency codes to lists of YYYY-MM months.')
    vals = mapping.get(currency, [])
    if not isinstance(vals, list):
        raise ValueError(f'{key}.{currency} must be a list.')
    for value in vals:
        if not isinstance(value, str) or date.fromisoformat(value + '-01').strftime('%Y-%m') != value:
            raise ValueError(f'{key} requires YYYY-MM dates.')
    return set(vals)


def coverage(rows, s, e, cfg, currency='EUR'):
    confirmed = month_set(cfg, 'confirmed_complete_months', currency)
    excluded = month_set(cfg, 'known_incomplete_months', currency)
    if confirmed & excluded:
        raise ValueError('A month cannot be both confirmed complete and known incomplete.')
    grouped = defaultdict(list)
    for t in rows:
        if t['currency'] == currency and s <= t['date'] <= e:
            grouped[t['date'].strftime('%Y-%m')].append(t)
    result = []
    for m in a.monthly([], s, e):
        name = m['month']; subset = grouped[name]
        dep = [t for t in subset if t['type'] == 'deposit']
        wd = [t for t in subset if t['type'] == 'withdrawal']
        calendar = m['complete_calendar_month']
        if not calendar:
            status = 'partial_calendar_month'
        elif name in excluded:
            status = 'known_incomplete'
        elif name in confirmed:
            status = 'user_confirmed_complete'
        elif not subset:
            status = 'no_recorded_activity'
        elif not wd:
            status = 'deposits_only_unverified'
        else:
            status = 'recorded_but_unverified'
        groups = {k: Z for k in CLASSES}
        for t in wd:
            groups[v.classify(t, cfg)] += t['amount']
        inc = sum((t['amount'] for t in dep), Z)
        spent = sum((t['amount'] for t in wd), Z)
        result.append({**{k:m[k] for k in ('month','start','end','complete_calendar_month')},
                       'coverage_status':status, 'deposit_journals':len(dep), 'withdrawal_journals':len(wd),
                       'recorded_deposits':a.money(inc), 'recorded_withdrawals':a.money(spent),
                       'recorded_net_cashflow':a.money(inc-spent),
                       'gross_spending_by_class':{k:a.money(n) for k,n in groups.items()}})
    return result


def data_quality(rows, s, e, cfg, currency='EUR'):
    currency = currency.strip().upper()
    months = coverage(rows, s, e, cfg, currency)
    selected = [t for t in rows if t['currency']==currency and s<=t['date']<=e]
    directions = defaultdict(lambda: [Z, Z, 0, 0])
    for t in selected:
        item = directions[t['category']]
        i = 0 if t['type']=='deposit' else 1
        item[i] += t['amount']; item[i+2] += 1
    categories = sorted(directions.items(), key=lambda item:(-sum(item[1][:2]), item[0]))
    unc = defaultdict(lambda: Z)
    for t in selected:
        if t['type']=='withdrawal' and v.classify(t,cfg)=='unclassified':
            unc[t['category']] += t['amount']
    return {'start':s.isoformat(),'end':e.isoformat(),'currency':currency,'months':months,
            'recorded_totals':a.summarize(selected).get(currency),
            'category_directions':[{'category':k,'recorded_deposits':a.money(x[0]),'recorded_withdrawals':a.money(x[1]),'deposit_journals':x[2],'withdrawal_journals':x[3]} for k,x in categories[:40]],
            'category_directions_omitted':max(0,len(categories)-40),
            'omitted_category_deposits':a.money(sum((x[0] for _,x in categories[40:]),Z)),
            'omitted_category_withdrawals':a.money(sum((x[1] for _,x in categories[40:]),Z)),
            'unclassified_withdrawals':{'total':a.money(sum(unc.values(),Z)),
                'categories':[{'category':k,'amount':a.money(n)} for k,n in sorted(unc.items(),key=lambda x:(-x[1],x[0]))[:40]],
                'categories_omitted':max(0,len(unc)-40)},
            'warnings':['Full calendar date coverage does not prove complete bookkeeping.',
                        'Zeros are recorded totals only, not evidence that no money was spent or received.',
                        'Deposits and withdrawals are ledger directions, not proof of economic purpose. Transfers and reconciliations excluded.',
                        'Confirmed refunds are not adjusted here; use the refund-adjusted report separately.']}


def money_input(value, label):
    n = a.amount(value)
    if n < Z or n > D('1000000000') or n != n.quantize(CENT):
        raise ValueError(f'{label} must be nonnegative and have at most two decimal places.')
    return n


def budget_recommendation(rows, s, e, cfg, monthly_funding=None, savings_target_pct=None, irregular_reserve=None):
    """Plan against explicit funding, without claiming verified data completeness."""
    settings = cfg.get('budget_planning', {})
    if not isinstance(settings, dict):
        raise ValueError('budget_planning must be an object.')
    funding = monthly_funding if monthly_funding is not None else settings.get('monthly_funding_eur')
    reserve = irregular_reserve if irregular_reserve is not None else settings.get('irregular_reserve_eur')
    target = a.amount(savings_target_pct if savings_target_pct is not None else cfg.get('target_savings_rate_pct',20))
    if not Z <= target <= D(100):
        raise ValueError('Savings target must be 0–100 percent.')
    F = None if funding is None else money_input(funding,'Monthly funding')
    R = None if reserve is None else money_input(reserve,'Irregular reserve')
    if F is not None and F <= Z:
        raise ValueError('Monthly funding must be positive.')
    months = coverage(rows,s,e,cfg,'EUR')
    verified = [m for m in months if m['coverage_status']=='user_confirmed_complete']
    observed = [m for m in months if m['coverage_status']=='recorded_but_unverified']
    eligible = verified or observed
    # Do not silently mix user-confirmed months with unverified months.
    used = {m['month'] for m in eligible}
    basis = 'user_confirmed_complete_months' if verified else 'provisional_months_with_recorded_withdrawals'
    result = {'currency':'EUR','start':s.isoformat(),'end':e.isoformat(),
              'status':'insufficient_history','history_basis':basis,
              'months_used':sorted(used), 'months_excluded':[{'month':m['month'],'reason':('not_selected_confirmed_only' if m in observed and verified else m['coverage_status'])} for m in months if m['month'] not in used],
              'monthly_funding_assumption':None if F is None else cash(F),
              'funding_source':('explicit_argument' if monthly_funding is not None else 'local_config' if F is not None else 'not_provided'),
              'savings_target_pct':a.money(target), 'requested_irregular_reserve':None if R is None else cash(R),
              'plan':None,
              'warnings':['Uses gross recorded withdrawals, before refunds; one-time spending is shown separately and is not projected as monthly recurring spending.',
                          'Unverified months may be incomplete even when they contain transactions.',
                          'Funding is a user-provided planning assumption, not historical earned income.',
                          'One-time reserve is a saving allowance for irregular purchases, not a requirement to spend.']}
    if not eligible:
        return result
    n = D(len(eligible))
    sums = {k:sum((a.amount(m['gross_spending_by_class'][k]) for m in eligible),Z) for k in CLASSES}
    total = sum(sums.values(),Z)
    result['historical_gross_withdrawals'] = a.money(total)
    result['historical_monthly_averages'] = {**{k:cash(val/n) for k,val in sums.items()},'total':cash(total/n)}
    result['historical_recorded_deposits_monthly_average'] = cash(sum((a.amount(m['recorded_deposits']) for m in eligible),Z)/n)
    cats = defaultdict(lambda: Z)
    for t in rows:
        if t['currency']=='EUR' and t['type']=='withdrawal' and s<=t['date']<=e and t['date'].strftime('%Y-%m') in used:
            cats[(t['category'], v.classify(t,cfg))] += t['amount']
    ordered = sorted(cats.items(),key=lambda x:(-x[1],x[0]))
    result['historical_category_monthly_averages'] = [{'category':k,'class':cls,'gross_monthly_average':cash(val/n)} for (k,cls),val in ordered[:40]]
    result['historical_category_averages_omitted'] = max(0,len(ordered)-40)
    result['historical_omitted_categories_monthly_average'] = cash(sum((val for _,val in ordered[40:]),Z)/n)
    result['warnings'].append('Displayed historical averages are rounded independently to cents; allocation totals are exact.')
    result['months_without_recorded_deposits'] = [m['month'] for m in eligible if m['deposit_journals']==0]
    # Round up normal class averages to whole EUR, leaving historical figures unchanged.
    need = (sums['essential']/n).to_integral_value(rounding=ROUND_CEILING)
    want_baseline = (sums['discretionary']/n).to_integral_value(rounding=ROUND_CEILING)
    unknown = (sums['unclassified']/n).to_integral_value(rounding=ROUND_CEILING)
    result['planning_baselines'] = {'needs':cash(need),'wants':cash(want_baseline),'unclassified_hold':cash(unknown),
                                   'note':'Rounded up to whole EUR. Unclassified withdrawals reserved separately, not assumed discretionary.'}
    if len(eligible)<2:
        result['warnings'].append('At least two eligible months are required for an allocation; a single month is not a robust baseline.')
        return result
    if F is None:
        result['status']='funding_required';return result
    if unknown>0:
        result['warnings'].append('Resolve unclassified expenses before treating the plan as final. The separate hold is not a Firefly budget.')
    if not verified:
        result['warnings'].append('This plan is provisional; no months have been explicitly confirmed complete.')
    savings = (F*target/100).quantize(CENT,rounding=ROUND_CEILING)
    spendable = F-savings
    minimum = need+unknown+(R if R is not None else Z)
    feasible = minimum <= spendable
    zero_feasible = minimum <= F
    # These are minimum funding thresholds, not full budgets: wants are excluded.
    def funding_at_rate(cost):
        if target == D(100):
            return None if cost > Z else cash(Z)
        return cash((cost * 100 / (100-target)).quantize(CENT, rounding=ROUND_CEILING))
    shortfall = max(Z, minimum-spendable)
    zero_shortfall = max(Z, minimum-F)
    full_cost = minimum+want_baseline
    maximum_rate = ((F-minimum)*100/F).quantize(CENT, rounding=ROUND_FLOOR) if zero_feasible else None
    # Put the decision before detailed historical evidence to reduce interpretation burden.
    decision = {'feasible_at_requested_target':feasible,
                'feasible_at_zero_savings':zero_feasible,
                'monthly_funding':cash(F), 'target_savings_amount':cash(savings),
                'available_after_target_savings':cash(spendable),
                'minimum_components':{'needs':cash(need),'unclassified_hold':cash(unknown),
                                      'required_irregular_reserve':cash(R if R is not None else Z)},
                'minimum_allocation_excluding_wants_and_savings':cash(minimum),
                'shortfall_at_target':cash(shortfall), 'shortfall_at_zero_savings':cash(zero_shortfall),
                'funding_required_for_fixed_target_savings_amount_excluding_wants':cash(minimum+savings),
                'funding_required_for_target_savings_rate_excluding_wants':funding_at_rate(minimum),
                'funding_required_for_target_savings_rate_including_baseline_wants':funding_at_rate(full_cost),
                'baseline_wants':cash(want_baseline),
                'full_baseline_shortfall_at_target':cash(max(Z,full_cost-spendable)),
                'maximum_feasible_savings_rate_pct_before_wants':None if maximum_rate is None else a.money(maximum_rate),
                'reducing_savings_alone_can_restore_feasibility':not feasible and zero_feasible,
                'reducing_wants_alone_can_restore_minimum_feasibility':False,
                'unclassified_hold_is_unresolved_not_available_cash':unknown>0}
    if not feasible:
        result['status']='infeasible_at_target'
        result['constraint_details']={'available_after_target_savings':cash(spendable),'minimum_needs_hold_and_requested_reserve':cash(minimum),
                                      'shortfall':cash(shortfall), 'funding_needed_including_target_savings_amount':cash(minimum+savings),
                                      'max_savings_after_minimum_before_wants':cash(F-minimum) if zero_feasible else None,
                                      'minimum_exceeds_funding':not zero_feasible}
        decision['conclusion'] = (f'No valid budget at the requested target. The minimum costs exclude wants. '
                                  f'The shortfall after target savings is EUR {cash(shortfall)}. ' +
                                  (f'Even zero savings leaves a EUR {cash(zero_shortfall)} deficit; lowering savings or cutting wants alone cannot fix it.'
                                   if not zero_feasible else 'A lower savings target could restore minimum feasibility; recalculate before proposing an allocation.'))
        result['warnings'].append('No valid allocation: plan is null. Do not invent a budget or treat reclassification as savings. Investigate unresolved costs or recalculate with revised, confirmed assumptions.')
        return {'decision':decision, **result}
    remainder = spendable-minimum
    wants = min(want_baseline,remainder)
    irregular = remainder-wants if R is None else R
    unallocated = Z if R is None else remainder-wants
    allocations = {'Needs':need,'Wants':wants,'Irregular Purchases':irregular}
    budgets = sum(allocations.values(),Z)
    assert budgets+unknown+savings+unallocated==F
    result['status']='provisional_plan' if not verified or unknown>0 else 'plan'
    result['plan']={'firefly_monthly_limits':{k:cash(n) for k,n in allocations.items()},
                    'total_firefly_limits':cash(budgets),'unclassified_hold':cash(unknown),
                    'target_savings':cash(savings),'unallocated_buffer':cash(unallocated),
                    'total_allocated_including_savings_and_holds':cash(F),
                    'savings_rate_pct':a.ratio(savings,F),'wants_reduced_vs_baseline':cash(want_baseline-wants),
                    'irregular_reserve_basis':'remaining_allowance_after_needs_and_wants' if R is None else 'explicit_reserve'}
    decision['conclusion']='A numerical allocation exists under the supplied assumptions; use plan exactly and disclose its provisional status and unresolved costs.'
    return {'decision':decision, **result}



def forecast_coverage(result, rows, s, e, cfg):
    """Withhold scenarios for known incomplete months; expose remaining uncertainty."""
    for currency, data in list(result['by_currency'].items()):
        months=coverage(rows,s,e,cfg,currency)
        known=[m['month'] for m in months if m['coverage_status']=='known_incomplete']
        unverified=[m['month'] for m in months if m['coverage_status']!='user_confirmed_complete']
        if known:
            result['by_currency'][currency]={'scenario':None,'reason':'At least one requested month is marked incomplete.','known_incomplete_months':known}
        else:
            data['unverified_history_months']=unverified
    result['coverage_note']='Recorded months may be incomplete. Known incomplete months prevent a scenario; unverified history must be disclosed.'
    return result
