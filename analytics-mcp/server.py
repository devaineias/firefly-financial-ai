from datetime import timedelta
import logging
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from mcp.server.transport_security import TransportSecuritySettings
import analytics as a
import advanced as v
import accuracy as q
import purchases as p

mcp = FastMCP('Financial Analytics', host='0.0.0.0', port=8000,
              stateless_http=True, json_response=True,
              transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
                  allowed_hosts=['finance-analytics:8000','localhost:8000','127.0.0.1:8000'],allowed_origins=[]))

# MCP enables INFO logging; prevent HTTP client URLs from exposing private filters.
logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('httpcore').setLevel(logging.WARNING)

# All handlers query a changing Firefly ledger or receipt gateway; none writes.
# Idempotent means repeated calls have no additional side effects, not identical results.
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                            idempotentHint=True, openWorldHint=True)

NOTE='Ledger deposits and withdrawals only; transfers/opening/reconciliation excluded. Refunds classified as deposits count as income. Currencies separate; full calendar month is not proof of complete records; coverage limited to recorded data. Monetary values are decimal strings.'

@mcp.tool(annotations=READ_ONLY)
def get_financial_overview() -> dict:
    """FIRST tool for general financial health. Current date, asset balances, current month-to-date and prior 3 complete months, top expense categories. No raw ledger."""
    e=a.today(); s=a.month_shift(e,-3); rows=a.transactions(s,e); first=e.replace(day=1)
    current=[t for t in rows if t['date']>=first]; prior=[t for t in rows if t['date']<first]
    return {'today':e.isoformat(),'timezone':str(a.TZ),'balances':a.balances(),
            'current_month_to_date':{'start':first.isoformat(),'end':e.isoformat(),'by_currency':a.summarize(current),'categories':a.categories(current)},
            'previous_3_complete_months':a.monthly(prior,s,first-timedelta(days=1)),
            'previous_3_month_categories':a.categories(prior),
            'prior_month_coverage_eur':q.coverage(prior,s,first-timedelta(days=1),v.config(),'EUR'),
            'spending_classes_current':v.spending(current,v.config()),
            'spending_classes_prior':v.spending(prior,v.config()),
            'cashflow_score':v.health(a.monthly(prior,s,first-timedelta(days=1)),v.config()),
            'refund_adjusted_current':v.reconcile(current,v.config()),
            'method':NOTE}

@mcp.tool(annotations=READ_ONLY)
def get_monthly_summary(start: str, end: str) -> dict:
    """Income, expense, net cash flow and savings rate by month and currency. Dates YYYY-MM-DD inclusive, max 731 days."""
    s,e=a.period(start,end)
    return {'months':a.monthly(a.transactions(s,e),s,e),'method':NOTE}

@mcp.tool(annotations=READ_ONLY)
def get_category_breakdown(start: str, end: str) -> dict:
    """Top 12 spending categories (including uncategorized) and remainder per currency for inclusive YYYY-MM-DD dates."""
    s,e=a.period(start,end)
    return {'start':start,'end':end,'by_currency':a.categories(a.transactions(s,e)),'method':NOTE}

@mcp.tool(annotations=READ_ONLY)
def compare_periods(start_a: str, end_a: str, start_b: str, end_b: str) -> dict:
    """Compare two inclusive date ranges YYYY-MM-DD; returns totals, net cash flow, exact differences and day counts. B minus A."""
    s,e=a.period(start_a,end_a); u,v=a.period(start_b,end_b)
    x=a.summarize(a.transactions(s,e)); y=a.summarize(a.transactions(u,v)); change={}
    for c in sorted(x.keys()|y.keys()):
        change[c]={k:a.money(a.amount(y.get(c,{}).get(k,'0'))-a.amount(x.get(c,{}).get(k,'0'))) for k in ('income','expenses','net_cashflow')}
    return {'a':{'start':start_a,'end':end_a,'days':(e-s).days+1,'totals':x},'b':{'start':start_b,'end':end_b,'days':(v-u).days+1,'totals':y},'difference_b_minus_a':change,'method':NOTE}

@mcp.tool(annotations=READ_ONLY)
def detect_subscriptions(start: str, end: str) -> dict:
    """Find possible monthly recurring payments using merchant/bill identity and payment patterns. Dates YYYY-MM-DD inclusive; use at least 3 months."""
    s,e=a.period(start,end)
    return {'start':start,'end':end,**a.recurring(a.transactions(s,e))}

@mcp.tool(annotations=READ_ONLY)
def detect_unusual_spending(start: str, end: str) -> dict:
    """Flag unusually large withdrawals relative to their category median. Dates YYYY-MM-DD inclusive. Not fraud detection."""
    s,e=a.period(start,end)
    return {'start':start,'end':end,**a.anomalies(a.transactions(s,e))}

@mcp.tool(annotations=READ_ONLY)
def get_cashflow_forecast(history_months: int=3, horizon_months: int=3) -> dict:
    """Compute a simple future net cash-flow scenario from 3–12 complete historical months, with horizon 1–6 months. Not a balance prediction."""
    if not 3<=history_months<=12 or not 1<=horizon_months<=6: raise ValueError('history_months 3–12; horizon_months 1–6.')
    e=a.today().replace(day=1)-timedelta(days=1); s=a.month_shift(a.today(),-history_months)
    rows=a.transactions(s,e)
    result=q.forecast_coverage(a.forecast(a.monthly(rows,s,e),horizon_months),rows,s,e,v.config())
    return {'history_start':s.isoformat(),'history_end':e.isoformat(),**result,'method':NOTE}

@mcp.tool(annotations=READ_ONLY)
def get_budget_performance(start: str, end: str) -> dict:
    """Budget limits overlapping inclusive dates, gross spending to report end, remaining and over-budget status. No FX or proration."""
    s,e=a.period(start,end)
    return v.budget_report(s,e)

@mcp.tool(annotations=READ_ONLY)
def get_spending_classification(start: str, end: str) -> dict:
    """Essential, discretionary, one-time and unclassified gross spending using locally configured category names."""
    s,e=a.period(start,end)
    return v.spending(a.transactions(s,e),v.config())

@mcp.tool(annotations=READ_ONLY)
def get_refund_adjusted_summary(start: str, end: str) -> dict:
    """Separate explicitly confirmed refunds (manual or configured Firefly links) from income and expense; receipt-date basis. No guessed matches."""
    s,e=a.period(start,end)
    return v.reconcile(a.transactions(s,e),v.config())

@mcp.tool(annotations=READ_ONLY)
def get_merchant_breakdown(start: str, end: str, top: int=15) -> dict:
    """Gross withdrawals grouped by destination account, separate currencies, top 1–30 and remainder."""
    s,e=a.period(start,end)
    return {'start':start,'end':end,'by_currency':v.merchants(a.transactions(s,e),top)}

@mcp.tool(annotations=READ_ONLY)
def get_net_worth() -> dict:
    """Current Firefly dashboard net worth, including Firefly's liability and account inclusion settings. Not independently appraised wealth."""
    return v.net_worth(a.today())

@mcp.tool(annotations=READ_ONLY)
def get_balance_history(months: int=6) -> dict:
    """Month-end asset balance series for charting; last 1–12 complete months, separate currencies. Not net worth."""
    return v.history(months)

@mcp.tool(annotations=READ_ONLY)
def get_financial_health_score(months: int=3) -> dict:
    """Transparent cashflow-only score out of 100 using 3–12 complete months, not creditworthiness."""
    if not 3<=months<=12: raise ValueError('months must be 3–12')
    s=a.month_shift(a.today(),-months); e=a.today().replace(day=1)-timedelta(days=1)
    return v.health(a.monthly(a.transactions(s,e),s,e),v.config())

@mcp.tool(annotations=READ_ONLY)
def get_recurring_cashflow_forecast(history_months: int=3, horizon_months: int=3) -> dict:
    """Future cashflow scenario with detected recurring expenses separated from historical nonrecurring spending. Not a balance forecast."""
    if not 3<=history_months<=12 or not 1<=horizon_months<=6: raise ValueError('history_months 3–12; horizon_months 1–6')
    s=a.month_shift(a.today(),-history_months); e=a.today().replace(day=1)-timedelta(days=1); rows=a.transactions(s,e)
    cfg=v.config()
    return q.forecast_coverage(v.recurring_scenario(rows,a.monthly(rows,s,e),horizon_months,cfg),rows,s,e,cfg)

@mcp.tool(annotations=READ_ONLY)
def get_data_quality(start: str, end: str, currency: str='EUR') -> dict:
    """Check monthly ledger coverage, unclassified withdrawals and category income/expense directions. Inclusive YYYY-MM-DD. Recorded activity does not prove completeness."""
    s,e=a.period(start,end)
    return q.data_quality(a.transactions(s,e),s,e,v.config(),currency)

@mcp.tool(annotations=READ_ONLY)
def recommend_budget(monthly_funding: str | None=None, savings_target_pct: str | None=None, irregular_reserve: str | None=None, history_months: int=3) -> dict:
    """Deterministic EUR monthly Needs/Wants/Irregular Purchases plan. Use first for budget recommendations. Supply confirmed monthly funding, savings percent and optional irregular reserve as decimal strings, or use explicit local config. No guessed funding, no missing-month zero imputation. Read decision first: it gives exact shortfalls at the requested and zero savings targets, and distinguishes fixed savings amount from a constant percentage. If plan is null, report infeasibility and do not invent an allocation. Funding thresholds explicitly indicate whether wants are included."""
    if not 2<=history_months<=12: raise ValueError('history_months must be 2–12')
    s=a.month_shift(a.today(),-history_months); e=a.today().replace(day=1)-timedelta(days=1)
    return q.budget_recommendation(a.transactions(s,e),s,e,v.config(),monthly_funding,savings_target_pct,irregular_reserve)

@mcp.tool(annotations=READ_ONLY)
def get_transactions(start: str,end: str,direction: str='all',category: str='',page: int=1,limit: int=20,include_notes: bool=False) -> dict:
    """Paginated individual ledger deposits/withdrawals, exact category filter, totals across all matches. Optional bounded notes. Dates inclusive, at most 731 days; limit 1–50; use empty string for unused category. Never infer direction from category."""
    return p.ledger(start,end,direction,category,page,limit,include_notes)

@mcp.tool(annotations=READ_ONLY)
def get_purchase_history(start: str,end: str,merchant: str='',barcode: str='',product: str='',page: int=1,limit: int=20) -> dict:
    """Approved receipt snapshot rows and exact net and known discount totals across all matches. Optional filters: exact merchant (ignoring accents/case), exact barcode, literal partial product name (ignoring accents/case); empty string means unused, date range at most 731 days, limit 1–50. Totals cover all matching rows. A successful count=0 is empty; do not retry narrower filters. Not live ledger or complete spending."""
    return p.history(start,end,merchant,barcode,product,page,limit)

@mcp.tool(annotations=READ_ONLY)
def compare_product_prices(start: str,end: str,barcode: str) -> dict:
    """Verified printed pre-discount unit price statistics by merchant, currency and billed unit for a global EAN-13."""
    return p.prices(start,end,barcode)

if __name__=='__main__':
    mcp.run(transport='streamable-http')
