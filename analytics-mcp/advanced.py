"""Deterministic, read-only extensions. No arbitrary URLs or code execution."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path
from statistics import median
import json, os
import httpx
import analytics as a

Z=a.ZERO

def config():
    p=Path(os.environ.get('ANALYTICS_CONFIG','/app/financial-config.json'))
    return json.loads(p.read_text()) if p.exists() else {}

def pct(n,d): return a.ratio(n,d)
def fmt(n): return a.money(n.quantize(D('0.01')))

def classify(t,cfg):
    # Exact, case-insensitive matches. No inference from merchant names.
    key=t['category'].strip().casefold()
    hits=[k for k in ('essential','discretionary','one_time') if key in {str(x).strip().casefold() for x in cfg.get('categories',{}).get(k,[])}]
    if len(hits)>1: raise ValueError('Category appears in multiple classification groups.')
    return hits[0] if hits else 'unclassified'

def spending(rows,cfg):
    out=defaultdict(lambda:defaultdict(lambda:Z))
    for t in rows:
        if t['type']=='withdrawal': out[t['currency']][classify(t,cfg)]+=t['amount']
    result={}
    for c,groups in sorted(out.items()):
        total=sum(groups.values(),Z)
        result[c]={'gross_expenses':a.money(total),'groups':{k:{'amount':a.money(groups[k]),'share_pct':pct(groups[k],total)} for k in ('essential','discretionary','one_time','unclassified')},'classified_share_pct':pct(total-groups['unclassified'],total)}
    return {'by_currency':result,'note':'Classification follows local configuration only. One-time is a separate class, not necessarily discretionary. Unclassified is not zero or optional spending.'}

def merchants(rows,top=15):
    if not 1<=top<=30: raise ValueError('top must be 1–30')
    out=defaultdict(lambda:defaultdict(lambda:[Z,0]))
    labels={}
    for t in rows:
        if t['type']!='withdrawal': continue
        key=(t['currency'],t['merchant_id'] or 'name:'+t['merchant'])
        labels[key]=t['merchant']; v=out[key[0]][key[1]];v[0]+=t['amount'];v[1]+=1
    result={}
    for c,items in sorted(out.items()):
        ordered=sorted(items.items(),key=lambda x:(-x[1][0],x[0])); total=sum((v[0] for _,v in ordered),Z)
        result[c]={'total_expenses':a.money(total),'merchants':[{'merchant':labels[c,k],'expenses':a.money(v[0]),'journal_count':v[1],'share_pct':pct(v[0],total)} for k,v in ordered[:top]],'remaining_expenses':a.money(sum((v[0] for _,v in ordered[top:]),Z))}
    return result

def adjusted_refunds(rows,cfg,fetch=a.transactions):
    """Only explicitly confirmed links; validate both journals and total refund amount.
    Refunds reduce expenses on receipt date, not original date. Never guess a link.
    """
    links=cfg.get('refunds',[])
    if len(links)>100: raise ValueError('Maximum 100 configured refund links.')
    index={t['id']:t for t in rows}; active=[l for l in links if str(l['refund_id']) in index]
    originals={str(l['purchase_id']) for l in active}
    related=[l for l in links if str(l['purchase_id']) in originals]
    ids=[str(l['refund_id']) for l in links]
    if len(ids)!=len(set(ids)): raise ValueError('Duplicate configured refund journal ID.')
    cache={}
    def lookup(j,d):
        day=date.fromisoformat(d)
        if j in index:
            if index[j]['date']!=day: raise ValueError('Configured refund date mismatch.')
            return index[j]
        if day not in cache:
            if len(cache)>=20: raise ValueError('Too many external refund dates; narrow report.')
            cache[day]={t['id']:t for t in fetch(day,day)}
        if j not in cache[day]: raise ValueError('Configured refund journal not found.')
        return cache[day][j]
    matched={}; sums=defaultdict(lambda:Z)
    for l in related:
        r=lookup(str(l['refund_id']),l['refund_date']); p=lookup(str(l['purchase_id']),l['purchase_date'])
        if r['type']!='deposit' or p['type']!='withdrawal' or r['currency']!=p['currency'] or r['date']<p['date'] or r['amount']<=0: raise ValueError('Invalid confirmed refund link.')
        sums[p['id']]+=r['amount']
        if sums[p['id']]>p['amount']: raise ValueError('Confirmed refunds exceed original purchase.')
        if r['id'] in index: matched[r['id']]=(r,p)
    totals=defaultdict(lambda:[Z,Z,Z]); cat=defaultdict(lambda:defaultdict(lambda:Z))
    for t in rows:
        c=t['currency']; v=totals[c]
        if t['type']=='withdrawal': v[1]+=t['amount']; cat[c][t['category']]+=t['amount']
        elif t['id'] in matched:
            v[2]+=t['amount']; cat[c][matched[t['id']][1]['category']]-=t['amount']
        else: v[0]+=t['amount']
    return {'by_currency':{c:{'income_excluding_confirmed_refunds':a.money(i),'gross_expenses':a.money(x),'confirmed_refunds':a.money(r),'net_expenses':a.money(x-r),'net_cashflow':a.money(i-x+r),'net_savings_rate_pct':pct(i-x+r,i),'net_category_expenses':{k:a.money(v) for k,v in sorted(cat[c].items())}} for c,(i,x,r) in sorted(totals.items())},'matched_refunds':len(matched),'note':'Only manually confirmed same-currency links are adjusted; unlinked deposits remain income. Refunds reduce expense on receipt date, possibly yielding negative category expense. No ledger writes.'}

def budget_report(s,e,fetch=a.transactions,pages=a.get_pages):
    query_s=s-timedelta(days=1) if s==e else s
    limits=pages('budget-limits',{'start':query_s.isoformat(),'end':e.isoformat()})
    names={str(b['id']):b['attributes']['name'] for b in pages('budgets',{})}
    specs=[]
    for row in limits:
        x=row['attributes']; start=date.fromisoformat(x['start'][:10]); end=date.fromisoformat(x['end'][:10]); bid=str(x['budget_id']); c=x['currency_code']; lim=a.amount(x['amount'])
        if start>end or lim<0 or not c: raise ValueError('Invalid budget limit.')
        if start<=e and end>=s: specs.append((str(row['id']),bid,c,lim,start,end))
    if len(specs)>60: raise ValueError('Too many overlapping budget limits; narrow the period.')
    if not specs: return {'limits':[],'note':'No budget limits returned for the requested period.'}
    low=min(x[4] for x in specs); high=min(e,a.today(),max(x[5] for x in specs))
    if (high-low).days>730: raise ValueError('Budget limit coverage exceeds 731 days.')
    rows=fetch(low,high); out=[]
    for lid,bid,c,lim,start,end in specs:
        cutoff=min(e,a.today(),end)
        included=[t for t in rows if t['type']=='withdrawal' and t['budget_id']==bid and start<=t['date']<=cutoff]
        spent=sum((t['amount'] for t in included if t['currency']==c),Z)
        other=defaultdict(lambda:Z)
        for t in included:
            if t['currency']!=c: other[t['currency']]+=t['amount']
        out.append({'budget':names.get(bid,'Budget '+bid),'limit_id':lid,'currency':c,'start':start.isoformat(),'end':end.isoformat(),'spent_through':cutoff.isoformat(),'limit':a.money(lim),'gross_spent':a.money(spent),'remaining':a.money(lim-spent),'used_pct':pct(spent,lim),'status':'over' if spent>lim else 'at_limit' if spent==lim else 'within','other_currency_spending':{k:a.money(v) for k,v in sorted(other.items())}})
    return {'limits':out,'note':'Gross ledger withdrawals assigned to each budget, from limit start through report end/today. No proration, refunds or FX conversion; other-currency spending is excluded and disclosed. Overlapping limits must not be summed; compare against Firefly UI.'}

def read_json(resource,params,client=None):
    if resource!='summary/basic' and not (resource.startswith('transaction-journals/') and resource.removeprefix('transaction-journals/').isascii() and resource.removeprefix('transaction-journals/').isdigit()):
        raise ValueError('Unsupported read-only API resource.')
    own=client is None
    if own:
        token=os.environ.get('FIREFLY_PAT','').strip()
        if not token: raise RuntimeError('FIREFLY_PAT is not configured.')
        client=httpx.Client(base_url=os.environ.get('FIREFLY_URL','http://firefly-proxy:8080/api/v1').rstrip('/')+'/',headers={'Authorization':'Bearer '+token,'Accept':'application/json'},timeout=15,follow_redirects=False,trust_env=False)
    try:
        r=client.get(resource,params=params)
        if r.status_code!=200: raise RuntimeError(f'Firefly read endpoint returned HTTP {r.status_code}.')
        return json.loads(r.text, parse_float=D)
    finally:
        if own: client.close()

def summary_payload(day,client=None):
    return read_json('summary/basic',{'start':(day-timedelta(days=1)).isoformat(),'end':day.isoformat()},client)

def get_journal(j):
    payload=read_json('transaction-journals/'+str(j),{})
    rows=a.flatten([payload['data']],date.min,a.today())
    for t in rows:
        if t['id']==str(j): return t
    raise ValueError('Linked journal is missing or not a deposit/withdrawal.')

def linked_refund_config(rows,cfg,pages=a.get_pages,journal=get_journal):
    """Use explicit Firefly refund links only, with no heuristic matching."""
    if not cfg.get('use_firefly_refund_links',False): return cfg
    wanted={str(x).casefold().strip() for x in cfg.get('refund_link_types',['Refund'])}
    active={t['id'] for t in rows if t['type']=='deposit'}
    if not active: return cfg
    pairs=set()
    for row in pages('transaction-links',{}):
        x=row['attributes']
        if str(x.get('link_type_name','')).casefold().strip() not in wanted: continue
        j,k=str(x['inward_id']),str(x['outward_id'])
        if j==k: raise ValueError('Self-linked refund journal.')
        pairs.add(tuple(sorted((j,k))))
    idx={t['id']:t for t in rows}; extra={}
    def lookup(j):
        if j in idx:return idx[j]
        if j not in extra:
            if len(extra)>=40: raise ValueError('Too many linked journals; narrow report.')
            extra[j]=journal(j)
        return extra[j]
    originals=set()
    for j,k in pairs:
        if j in active: originals.add(k)
        if k in active: originals.add(j)
    merged={str(x['refund_id']):x for x in cfg.get('refunds',[])}
    if len(merged)!=len(cfg.get('refunds',[])): raise ValueError('Duplicate manual refund ID.')
    for j,k in sorted(pairs):
        if j not in originals and k not in originals: continue
        x,y=lookup(j),lookup(k)
        if {x['type'],y['type']}!={'deposit','withdrawal'}: raise ValueError('Refund link does not connect a purchase and deposit.')
        r,p=(x,y) if x['type']=='deposit' else (y,x)
        entry={'refund_id':r['id'],'refund_date':r['date'].isoformat(),'purchase_id':p['id'],'purchase_date':p['date'].isoformat()}
        if r['id'] in merged and merged[r['id']]!=entry: raise ValueError('Conflicting refund links; review Firefly or configuration.')
        merged[r['id']]=entry
    return {**cfg,'refunds':list(merged.values())}

def reconcile(rows,cfg):
    resolved=linked_refund_config(rows,cfg)
    result=adjusted_refunds(rows,resolved)
    result['firefly_refund_links_enabled']=bool(cfg.get('use_firefly_refund_links',False))
    result['note']=result['note'].replace('manually confirmed','explicitly confirmed')
    return result

def net_worth(day,fetch=summary_payload):
    payload=fetch(day); result={}
    entries=payload.items() if isinstance(payload,dict) else ((v.get('key',''),v) for v in payload)
    for key,v in entries:
        if not isinstance(v,dict): continue
        k=v.get('key') or key
        if not str(k).startswith('net-worth-in-'): continue
        c=str(k).removeprefix('net-worth-in-'); val=v.get('monetary_value')
        if not c or val is None or c in result: raise ValueError('Unexpected Firefly net-worth entry.')
        result[c]=a.money(a.amount(val))
    if not result: raise RuntimeError('Firefly returned no net-worth entries; cannot infer zero.')
    return {'as_of':day.isoformat(),'by_currency':result,'note':'Firefly dashboard net worth, using its account inclusion, liability and currency settings. Not independently appraised wealth; do not sum currencies.'}

def asset_snapshot(day):
    rows=a.get_pages('accounts',{'type':'asset','date':day.isoformat()})
    totals=defaultdict(lambda:Z)
    for r in rows:
        x=r['attributes']; c=x['currency_code']; stamp=x.get('current_balance_date')
        if not c: raise ValueError('Missing asset currency.')
        if stamp and stamp[:10]!=day.isoformat(): raise ValueError('API returned balance for an unexpected date.')
        totals[c]+=a.amount(x['current_balance'])
    return {'as_of':day.isoformat(),'by_currency':{c:a.money(v) for c,v in sorted(totals.items())}}

def history(months=6,fetch=asset_snapshot):
    if not 1<=months<=12: raise ValueError('months must be 1–12')
    today=a.today(); points=[]
    for n in range(months,0,-1):
        day=a.month_shift(today,1-n)-timedelta(days=1)
        points.append(fetch(day))
    return {'points':points,'note':'Month-end Firefly asset balance snapshots, excluding current partial month. Not net worth. Historical values reflect currently recorded ledger and account settings.'}

def health(months,cfg):
    """Transparent cash-flow score, not a credit or comprehensive financial score."""
    target=a.amount(cfg.get('target_savings_rate_pct',20))
    if not 0<target<=100: raise ValueError('target_savings_rate_pct must be >0 and <=100.')
    currencies=sorted({c for m in months for c in m['by_currency']}); result={}
    for c in currencies:
        data=[m['by_currency'][c] for m in months if c in m['by_currency'] and m['by_currency'][c]['journal_count']>0]
        if len(data)<3 or len(data)!=len(months) or not all(m['complete_calendar_month'] for m in months):
            result[c]={'score':None,'reason':'At least 3 complete months with records in every requested month required.'}; continue
        i=sum((a.amount(x['income']) for x in data),Z); n=sum((a.amount(x['net_cashflow']) for x in data),Z)
        if i<=0: result[c]={'score':None,'reason':'No positive recorded income.'};continue
        rate=100*n/i; savings=50*min(D(1),max(Z,rate/target)); positive=50*D(sum(a.amount(x['net_cashflow'])>=0 for x in data))/len(data)
        result[c]={'score':fmt(savings+positive),'savings_component_out_of_50':fmt(savings),'nonnegative_months_component_out_of_50':fmt(positive),'savings_rate_pct':fmt(rate),'target_savings_rate_pct':a.money(target),'months_with_records':len(data),'requested_months':len(months)}
    return {'by_currency':result,'note':'Illustrative cash-flow score only: 50 points for savings rate vs target, 50 for fraction of recorded months with nonnegative net flow. Gross ledger totals; refunds/loans may distort income. Not a credit score or complete financial health assessment.'}

def recurring_scenario(rows,months,horizon,cfg):
    if not months or not 1<=horizon<=6: raise ValueError('Invalid forecast horizon.')
    # Use same conservative detector as v1; separate candidates by identity rather than label.
    groups=defaultdict(list)
    for t in rows:
        if t['type']!='withdrawal': continue
        identity=('bill',t['bill_id']) if t['bill_id'] else ('merchant',t['merchant_id']) if t['merchant_id'] else None
        if identity: groups[(t['currency'],identity)].append(t)
    recurring=defaultdict(lambda:Z); observed=defaultdict(lambda:Z); labels=defaultdict(list)
    for (c,_),ts in groups.items():
        cand=a.recurring(ts)['candidates']
        if not cand: continue
        if (date.fromisoformat(months[-1]['end'])-max(t['date'] for t in ts)).days>35: continue
        typical=a.amount(cand[0]['typical_amount']); recurring[c]+=typical; observed[c]+=sum((t['amount'] for t in ts),Z); labels[c].append(cand[0]['label'])
    result={}; currencies=sorted({c for m in months for c in m['by_currency']})
    for c in currencies:
        valid=[m['by_currency'][c] for m in months if c in m['by_currency']]
        if len(valid)!=len(months): result[c]={'scenario':None,'reason':'Missing recorded months; no zero-imputation.'};continue
        inc=sum((a.amount(x['income']) for x in valid),Z)/len(valid); gross=sum((a.amount(x['expenses']) for x in valid),Z); nonrec=(gross-observed[c])/len(valid)
        expected=inc-nonrec-recurring[c]
        result[c]={'average_monthly_income':fmt(inc),'average_nonrecurring_expenses':fmt(nonrec),'estimated_recurring_monthly_expenses':fmt(recurring[c]),'recurring_candidates':labels[c][:20],'monthly_net_scenario':fmt(expected),'cumulative_net_scenario':fmt(expected*horizon)}
    return {'by_currency':result,'horizon_months':horizon,'note':'Scenario assumes historical income/nonrecurring expense averages and currently detected near-monthly payments continue. Recurring history is removed before adding expected recurring cost (no double count). Not a balance prediction; gross ledger totals, no future events assumed.'}
