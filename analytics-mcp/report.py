"""Local static HTML report, stdout only. No LLM, browser scripts, or network assets."""
from datetime import timedelta
from html import escape
import json
import analytics as a
import advanced as v

def chart(points):
    currencies=sorted({c for p in points for c in p['by_currency']}); result=[]
    for c in currencies:
        vals=[a.amount(p['by_currency'][c]) if c in p['by_currency'] else None for p in points]; valid=[x for x in vals if x is not None]
        if not valid: continue
        lo=min(valid); hi=max(valid); span=hi-lo or a.amount(1)
        coordinates=[None if x is None else (42+i*540/max(1,len(vals)-1), 165-float((x-lo)/span)*120) for i,x in enumerate(vals)]
        parts=[f'<svg viewBox="0 0 640 215" role="img" aria-label="Asset balances in {escape(c)}">','<path d="M42 25 V165 H590" fill="none" stroke="#94a3b8"/>']
        for i,p in enumerate(coordinates):
            if p is None: continue
            x,y=p
            if i and coordinates[i-1] is not None:
                x0,y0=coordinates[i-1];parts.append(f'<path d="M{x0:.1f} {y0:.1f} L{x:.1f} {y:.1f}" stroke="#0f766e" stroke-width="2" fill="none"/>')
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#0f766e"><title>{escape(str(vals[i]))}</title></circle>')
            parts.append(f'<text x="{x:.1f}" y="185" text-anchor="middle" font-size="10">{escape(points[i]["as_of"][5:7])}</text>')
        parts.append('</svg>'); result.append(f'<h3>{escape(c)} · range {escape(str(lo))} to {escape(str(hi))}</h3>'+''.join(parts))
    return ''.join(result) or '<p>No recorded balance series.</p>'

def section(name, fn):
    try:
        data=fn(); return f'<section><h2>{escape(name)}</h2><pre>{escape(json.dumps(data,ensure_ascii=False,indent=2))}</pre></section>'
    except Exception as exc:
        # Never echo exception strings: they may contain private URLs or data.
        return f'<section><h2>{escape(name)}</h2><p class="warning">Unavailable ({escape(type(exc).__name__)}). Check this tool locally.</p></section>'

def main():
    today=a.today(); s=a.month_shift(today,-1); e=today.replace(day=1)-timedelta(days=1); rows=a.transactions(s,e); cfg=v.config()
    # Core API must succeed before any report is emitted; other sections can fail visibly.
    html=['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Local monthly financial report</title><style>body{font:16px system-ui;color:#17283a;background:#eef2f6;max-width:950px;margin:40px auto;padding:0 20px}section{background:white;border:1px solid #dce3eb;border-radius:12px;padding:20px;margin:16px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}h1,h2,h3{line-height:1.2}.warning{color:#9a3412}svg{width:100%;max-width:640px}</style>',f'<h1>Monthly financial report · {s:%Y-%m}</h1><p>{s} to {e}, inclusive · generated {today} · local ledger only. Gross totals and separate confirmed refunds; currencies not combined.</p>']
    for name,fn in [('Cash flow',lambda:a.summarize(rows)),('Refund-adjusted cash flow',lambda:v.reconcile(rows,cfg)),('Expense categories',lambda:a.categories(rows)),('Spending classification',lambda:v.spending(rows,cfg)),('Merchant spending',lambda:v.merchants(rows)),('Budget limits',lambda:v.budget_report(s,e)),('Current net worth (report generation date)',lambda:v.net_worth(today))]:html.append(section(name,fn))
    try:
        points=v.history(6)['points'];html.append('<section><h2>Six complete month-end asset balances</h2>'+chart(points)+'<p>Not net worth; currency series separate. Hover over points for exact balances.</p><pre>'+escape(json.dumps(points,indent=2))+'</pre></section>')
    except Exception: html.append('<section><h2>Asset history</h2><p class="warning">Unavailable; check balance-history tool.</p></section>')
    html.append('</html>');print('\n'.join(html))
if __name__=='__main__':main()
