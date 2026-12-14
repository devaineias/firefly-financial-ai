"""Read-only ledger analytics. No model execution and no database writes."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from statistics import median
from time import monotonic
from zoneinfo import ZoneInfo
import os
import httpx

TZ = ZoneInfo(os.environ.get('TZ','UTC'))
ZERO = Decimal(0)

def today():
    return datetime.now(TZ).date()

def month_shift(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, 1)

def period(start, end):
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    if s > e or e > today() or (e-s).days > 730:
        raise ValueError('Use start <= end <= today and a range of at most 731 days.')
    return s, e

def amount(v):
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        raise ValueError('Missing or invalid monetary amount in Firefly response.') from None
    if not d.is_finite():
        raise ValueError('Non-finite amount in Firefly response.')
    return d

def money(d):
    return format(d, 'f')

def ratio(n, d):
    return None if d <= 0 else str((100*n/d).quantize(Decimal('0.01')))

def get_pages(resource, params, client=None):
    if resource not in ('transactions', 'accounts', 'budgets', 'budget-limits', 'transaction-links'):
        raise ValueError('Unsupported read-only API resource.')
    own = client is None
    if own:
        token = os.environ.get('FIREFLY_PAT', '').strip()
        if not token:
            raise RuntimeError('FIREFLY_PAT is not configured.')
        client = httpx.Client(base_url=os.environ.get('FIREFLY_URL', 'http://firefly-proxy:8080/api/v1').rstrip('/')+'/',
                              headers={'Authorization': 'Bearer '+token, 'Accept':'application/json'},
                              timeout=15, follow_redirects=False, trust_env=False)
    try:
        items, seen_ids = [], set()
        expected = None
        deadline = monotonic() + 75
        for page in range(1, 101):
            if monotonic() > deadline:
                raise RuntimeError('API time limit reached; narrow the reporting period.')
            r = client.get(resource, params={**params, 'page':page, 'limit':100})
            if r.status_code != 200:
                raise RuntimeError(f'Firefly {resource} returned HTTP {r.status_code}. No partial total returned.')
            payload = r.json()
            rows = payload['data']
            p = payload['meta']['pagination']
            pages, total = int(p['total_pages']), int(p['total'])
            if int(p['current_page']) != page or pages > 100:
                raise RuntimeError('Pagination mismatch or too many pages; narrow the period.')
            if expected is None:
                expected = (pages, total)
            elif expected != (pages, total):
                raise RuntimeError('Ledger changed during pagination; retry the report.')
            for row in rows:
                k = str(row['id'])
                if k in seen_ids:
                    raise RuntimeError('Repeated page item; retry the report.')
                seen_ids.add(k)
                items.append(row)
            if page >= pages:
                if len(items) != total:
                    raise RuntimeError('Incomplete pagination; no partial total returned.')
                return items
        raise RuntimeError('Page limit reached; narrow the period.')
    finally:
        if own:
            client.close()

def flatten(groups, s, e):
    result, seen = [], {}
    for group in groups:
        for t in group['attributes']['transactions']:
            key = str(t['transaction_journal_id'])
            if key in seen:
                if seen[key] != t:
                    raise RuntimeError('Conflicting copies of a transaction journal.')
                continue
            seen[key] = t
            # Preserve the ledger date in the API value, not UTC-converted date.
            d = date.fromisoformat(t['date'][:10])
            if not s <= d <= e:
                continue
            kind = t['type'].lower()
            if kind not in ('deposit', 'withdrawal'):
                continue
            c = t['currency_code']
            a = amount(t['amount'])
            if not c or a < 0:
                raise ValueError('Unexpected currency or negative amount; verify Firefly record.')
            result.append({'id':key, 'date':d, 'type':kind, 'amount':a,
                           'group_id':str(group.get('id','')), 'description':t.get('description') or '', 'notes':t.get('notes') or '', 'source_name':t.get('source_name') or '', 'destination_name':t.get('destination_name') or '',
                           'currency':c, 'category':t.get('category_name') or '(uncategorized)',
                           'merchant':t.get('destination_name') or '(unknown)',
                           'budget_id':str(t.get('budget_id') or ''),
                           'source_id':str(t.get('source_id') or ''),
                           'destination_id':str(t.get('destination_id') or ''),
                           'source_type':str(t.get('source_type') or '').lower(),
                           'destination_type':str(t.get('destination_type') or '').lower(),
                           'tags':t.get('tags') or [],
                           'merchant_id':str(t.get('destination_id') or ''),
                           'bill':t.get('bill_name') or '', 'bill_id':str(t.get('bill_id') or '')})
    return result

def transactions(s,e):
    # Some Firefly versions reject same-day ranges. Fetch one extra day and filter locally.
    query_s = s-timedelta(days=1) if s == e else s
    return flatten(get_pages('transactions', {'start':query_s.isoformat(), 'end':e.isoformat(), 'type':'all'}),s,e)

def summarize(rows):
    sums = defaultdict(lambda: [ZERO,ZERO,0])
    for t in rows:
        v = sums[t['currency']]
        v[0 if t['type']=='deposit' else 1] += t['amount']
        v[2] += 1
    return {c:{'income':money(i),'expenses':money(x),'net_cashflow':money(i-x),
               'savings_rate_pct':ratio(i-x,i),'journal_count':n}
            for c,(i,x,n) in sorted(sums.items())}

def categories(rows, top=12):
    totals=defaultdict(lambda: defaultdict(lambda: ZERO))
    for t in rows:
        if t['type']=='withdrawal': totals[t['currency']][t['category']] += t['amount']
    output={}
    for c, cats in sorted(totals.items()):
        pairs=sorted(cats.items(),key=lambda x:(-x[1],x[0]))
        output[c]={'top_categories':[{'category':k,'expenses':money(v)} for k,v in pairs[:top]],
                   'remaining_categories_expenses':money(sum((v for _,v in pairs[top:]),ZERO)),
                   'total_expenses':money(sum(cats.values(),ZERO))}
    return output

def balances():
    rows=get_pages('accounts', {'type':'asset','date':today().isoformat()})
    totals=defaultdict(lambda: ZERO)
    for r in rows:
        a=r['attributes']
        c=a['currency_code']
        if not c: raise ValueError('Missing asset account currency.')
        totals[c]+=amount(a['current_balance'])
    return {'as_of':today().isoformat(),'asset_account_balances':{c:money(v) for c,v in sorted(totals.items())},
            'asset_account_count':len(rows),'note':'Includes inactive asset accounts returned by Firefly; not net worth or liabilities.'}

def monthly(rows,s,e):
    grouped=defaultdict(list)
    for t in rows: grouped[t['date'].strftime('%Y-%m')].append(t)
    out=[]
    d=s.replace(day=1)
    while d<=e:
        k=d.strftime('%Y-%m'); nxt=month_shift(d,1)
        out.append({'month':k,'start':max(d,s).isoformat(),'end':min(nxt-timedelta(days=1),e).isoformat(),
                    'complete_calendar_month':s<=d and e>=nxt-timedelta(days=1),'by_currency':summarize(grouped[k])})
        d=nxt
    return out

def recurring(rows):
    grouped=defaultdict(list)
    for t in rows:
        if t['type']=='withdrawal':
            if t['bill_id']: identity=('bill',t['bill_id'],t['bill'])
            elif t['merchant_id']: identity=('merchant',t['merchant_id'],t['merchant'])
            else: continue
            grouped[(t['currency'],identity)].append(t)
    candidates=[]
    for (c,(kind,_,name)),ts in grouped.items():
        days=sorted({t['date'] for t in ts})
        if len(days)<3 or len(days)!=len(ts): continue
        gaps=[(b-a).days for a,b in zip(days,days[1:])]
        if not all(25<=g<=35 for g in gaps): continue
        values=[t['amount'] for t in ts]; med=median(values)
        if med<=0 or any(abs(v-med)>med*Decimal('0.15') for v in values): continue
        candidates.append({'currency':c,'label':name,'basis':kind,'payments':len(ts),'typical_amount':money(med),'last_date':days[-1].isoformat()})
    candidates.sort(key=lambda t:(t['currency'],-amount(t['typical_amount'])))
    return {'candidates':candidates[:20],'candidate_count':len(candidates),'note':'Heuristic: >=3 near-monthly, similar payments. Not proof of a subscription.'}

def anomalies(rows):
    grouped=defaultdict(list)
    for t in rows:
        if t['type']=='withdrawal': grouped[(t['currency'],t['category'])].append(t)
    out=[]
    for (c,k), ts in grouped.items():
        if len(ts)<6: continue
        med=median([t['amount'] for t in ts])
        if med<=0: continue
        for t in ts:
            if t['amount']>=3*med:
                out.append({'currency':c,'category':k,'date':t['date'].isoformat(),'amount':money(t['amount']),
                            'category_median':money(med),'journal_id':t['id'],'multiple':str((t['amount']/med).quantize(Decimal('0.01')))})
    out.sort(key=lambda t:amount(t['multiple']),reverse=True)
    return {'candidates':out[:20],'candidate_count':len(out),'note':'At least 3x median withdrawal within same category/currency, minimum 6 observations. Not fraud detection.'}

def forecast(months, horizon):
    # A full calendar month does not establish ledger completeness.
    if not 1<=horizon<=6 or not months or not all(m['complete_calendar_month'] for m in months):
        raise ValueError('Use complete historical months and a horizon of 1–6 months.')
    currencies=sorted({c for m in months for c in m['by_currency']})
    result={}
    for c in currencies:
        missing=[m['month'] for m in months if c not in m['by_currency'] or not m['by_currency'][c]['journal_count']]
        if missing:
            result[c]={'scenario':None,'reason':'No recorded deposits or withdrawals in at least one requested month; no zero imputation.','missing_record_months':missing}
            continue
        v=[amount(m['by_currency'][c]['net_cashflow']) for m in months]
        avg=sum(v,ZERO)/len(v)
        result[c]={'historical_average_monthly_net':money(avg.quantize(Decimal('0.01'))),
                   'projected_cumulative_net':money((avg*horizon).quantize(Decimal('0.01'))),
                   'historical_min_monthly_net':money(min(v)), 'historical_max_monthly_net':money(max(v))}
    return {'months_used':len(months),'horizon_months':horizon,'by_currency':result,
            'note':'Simple historical cash-flow scenario, not a balance forecast or prediction; missing-record months prevent projection; recorded activity does not prove complete bookkeeping.'}
