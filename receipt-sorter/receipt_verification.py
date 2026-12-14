"""Conservative OCR evidence for AB-style receipts. No ledger writes.
Only complete, independently balanced OCR candidates can replace item suggestions.
Partial OCR is diagnostic evidence, not a source of invented balancing rows.
"""
import re
from copy import deepcopy
import unicodedata
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

CENT=Decimal('.01')
NUM=r'[0-9]{1,6}[,.]\s*[0-9]{2}'
ROW=re.compile(r'^(.*?)\s+([-−]?\s*'+NUM+r')\s+([0-9]{1,2})[,.]\s*([0-9]{2})\s*%\s*$')
QTY=re.compile(r'^\s*([0-9]+(?:[,.][0-9]{1,3})?)\s*(KG|ΚG|ΚΓ|ΚΙΛΑ)?\s*[xX×Χκ]\s*('+NUM+r')\s*$',re.I)
# Normalize only label comparisons, never monetary characters.
LOOKALIKE=str.maketrans('ABEHIKMNOPSTYXZ','ΑΒΕΗΙΚΜΝΟΡΣΤΥΧΖ')

def label(s):
    s=''.join(c for c in unicodedata.normalize('NFKD',str(s).upper()) if not unicodedata.combining(c))
    return ' '.join(s.translate(LOOKALIKE).split())

def dec(s):
    return Decimal(re.sub(r'\s','',s).replace(',','.').replace('−','-'))

def fmt(d): return f'{d:.2f}'

def cash_evidence(text,total):
    """Require cash tender and change in the same photo and exact arithmetic.
    Card mentions are not treated as payment unless tied to a printed amount.
    """
    try: target=dec(str(total))
    except Exception: return {'status':'unknown'}
    if not target.is_finite() or target<=0: return {'status':'unknown'}
    pairs=set(); card=False; all_tenders=set(); all_changes=set()
    for part in re.split(r'(?m)^PHOTO [1-6]:\s*$',text or ''):
        tenders=set(); changes=set()
        for line in part.splitlines():
            s=label(line).strip(' |:')
            for names,values in ((r'ΜΕΤΡΗΤΑ|CASH|CΑΣΗ',tenders),(r'ΡΕΣΤΑ|CHANGE|CΗΑΝGΕ',changes)):
                m=re.fullmatch(r'(?:'+names+r')\s*[:=]?\s*('+NUM+r')',s)
                if m: values.add(dec(m[1]))
            if re.fullmatch(r'(?:ΚΑΡΤΑ|ΠΙΣΤΩΤΙΚΗ ΚΑΡΤΑ|CARD|CΑRD)\s*[:=]?\s*'+NUM,s): card=True
        all_tenders.update(tenders); all_changes.update(changes)
        if len(tenders)==len(changes)==1:
            pairs.add((next(iter(tenders)),next(iter(changes))))
    if len(all_tenders)>1 or len(all_changes)>1: return {'status':'conflict'}
    if len(pairs)==1:
        tender,change=next(iter(pairs))
        if tender>=change and tender-change==target and not card:
            return {'status':'matched','tender':fmt(tender),'change':fmt(change)}
        return {'status':'conflict'}
    return {'status':'conflict' if pairs else 'unknown'}

def count_values(text):
    values=set()
    for line in (text or '').splitlines():
        m=re.fullmatch(r'(?:ΣΥΝΟΛΟ|ΣΥΝΟΑΟ)\s+ΕΙΔ[ΩΟQ]Ν\s*[:*«»xΧΚκ ]*([0-9]{1,4})[*«»xΧΚκ ]*',label(line).strip(' |'))
        if m: values.add(int(m[1]))
    return values

def printed_counts(text):
    values=count_values(text)
    return next(iter(values)) if len(values)==1 else None

def vat_table(text, *, status=False):
    tables=[]; any_conflict=False
    for part in re.split(r'(?m)^PHOTO [1-6]:\s*$',text or ''):
        active=False; rates={}; conflict=False
        for line in part.splitlines():
            s=label(line)
            if 'ΑΝΑΛΥΣΗ ΦΠΑ' in s: active=True; continue
            if not active: continue
            if 'ΑΝΑΛΥΣΗ' in s or 'ΕΥΧΑΡΙΣΤ' in s: break
            m=re.fullmatch(r'([0-9]{1,2})[,.]\s*([0-9]{2})\s*%\s+('+NUM+r')\s+('+NUM+r')',s.strip(' |'))
            if m:
                rate=f'{m[1]}.{m[2]}'; pair=(dec(m[3]),dec(m[4]))
                if rate in rates and rates[rate]!=pair: conflict=True
                rates[rate]=pair
        if conflict: any_conflict=True
        if rates and not conflict: tables.append(rates)
    best=max(tables,key=len) if tables else {}
    for t in tables:
        if any(rate in best and best[rate]!=pair for rate,pair in t.items()): any_conflict=True
        # Do not combine VAT rows from different photos; report incomplete tables.
        if not set(t)<=set(best): any_conflict=True
    result={} if any_conflict else best
    return (result,any_conflict) if status else result

def scan_part(text):
    rows=[]; unknown=[]; pending=''; ended=False; total=None; orphan=False; last_safe=False
    has_header=any('ΑΠΟΔΕΙΞΗ' in label(line) and 'ΛΙΑΝΙΚ' in label(line) for line in text.splitlines())
    # Headerless frames can supply partial evidence, never a full receipt.
    active=not has_header
    for original in text.splitlines():
        s=original.strip(' |'); k=label(s)
        if 'ΑΠΟΔΕΙΞΗ' in k and 'ΛΙΑΝΙΚ' in k: active=True; continue
        if not active: continue
        if any(k.startswith(x) for x in ('ΑΝΑΛΥΣΗ ΦΠΑ','ΜΕΤΡΗΤΑ','ΡΕΣΤΑ','ΣΥΝΟΛΟ ΕΙΔ','ΣΥΝΟΑΟ ΕΙΔ')): break
        m=re.fullmatch(r'ΣΥΝΟΛΟ\s+('+NUM+r')(?:\s+ΕΥΡΩ)?',k)
        if m:
            total=dec(m[1]); ended=True; break
        if not s or re.fullmatch(r'[-_= .]+',s): continue
        m=ROW.fullmatch(s)
        if not m:
            if pending: unknown.append(pending)
            pending=s; last_safe=False
            continue
        name=m[1].strip(); gross=dec(m[2]); vat=f'{m[3]}.{m[4]}'
        if dec(vat)>100: unknown.append(s); last_safe=False; continue
        if gross<0:
            if pending: unknown.append(pending); pending=''; last_safe=False
            if last_safe and label(name).startswith('ΕΚΠΤΩΣΗ') and rows and rows[-1]['vat_rate']==vat and rows[-1]['line_discount']=='0.00' and -gross<=dec(rows[-1]['amount']):
                row=rows[-1]; row['line_discount']=fmt(-gross); row['amount']=fmt(dec(row['amount'])+gross)
            else: orphan=True; unknown.append(s)
            last_safe=False
            continue
        q=QTY.fullmatch(name)
        qty=unit=unit_kind=''
        clean=True
        if q and pending:
            qty=str(dec(q[1])); unit=str(dec(q[3])); unit_kind='kg' if q[2] else 'pcs'
            name=pending; pending=''
            if dec(qty)<=0 or (dec(qty)*dec(unit)).quantize(CENT,rounding=ROUND_HALF_UP)!=gross: unknown.append(s); clean=False
        elif pending:
            unknown.append(pending); pending=''
        if not name or not any(c.isalpha() for c in name) or re.search(r'\d[,.]\d{2}',name) or label(name).startswith('ΕΚΠΤΩΣΗ'): unknown.append(s); last_safe=False; continue
        rows.append(dict(description=name,raw_description=name,name_status='uncertain',amount=fmt(gross),quantity=qty,quantity_unit=unit_kind,unit_price=unit,printed_line_total=fmt(gross),line_discount='0.00',barcode='',vat_rate=vat,category='',price_basis='ocr-proposed',price_review='OCR proposal; verify original row and category.'))
        last_safe=clean
    if pending: unknown.append(pending)
    return rows,unknown,ended and has_header,total,orphan

def is_ab(extracted,text):
    return 'ΒΑΣΙΛΟΠΟΥΛ' in label(str(extracted.get('merchant') or '')+' '+(text or '')[:1200])

def audit(extracted,text):
    report={'cash':cash_evidence(text,extracted.get('total')), 'printed_count':printed_counts(text),'vat_status':'unknown','ocr_rows':0,'unreadable_lines':0,'candidate_rows':[],'complete_candidate':False,'count_conflict':len(count_values(text))>1}
    try: target=dec(str(extracted.get('total')))
    except Exception: return report
    if not target.is_finite() or target<=0: return report
    table,vat_conflict=vat_table(text,status=True)
    if vat_conflict: report['vat_status']='conflict'
    if table:
        gross=sum((n+v for n,v in table.values()),Decimal(0))
        report.update(vat_status='matches' if gross==target else 'mismatch',vat_table_total=fmt(gross),vat_total=fmt(sum((v for n,v in table.values()),Decimal(0))))
    if not is_ab(extracted,text): return report
    parts=re.split(r'(?m)^PHOTO ([1-6]):\s*$',text or '')
    photos=[(parts[i],parts[i+1]) for i in range(1,len(parts)-1,2)] if len(parts)>1 else [('1',parts[0])]
    candidates=[]; all_rows=[]
    for number,part in photos:
        candidate=scan_part(part)
        for row in candidate[0]: row['ocr_photo']=number
        if candidate[0]: candidates.append(candidate); all_rows.extend(candidate[0])
    report['photo_candidates']=all_rows[:300]
    if not candidates: return report
    def complete(p):
        rows,unknown,ended,total,orphan=p
        if report['count_conflict'] or vat_conflict or unknown or not ended or orphan or total!=target or len(rows)>150 or sum((dec(r['amount']) for r in rows),Decimal(0))!=target: return False
        count=sum((int(dec(r['quantity'])) if r['quantity_unit']=='pcs' else 1 for r in rows))
        if any(r['quantity_unit']=='pcs' and dec(r['quantity'])!=int(dec(r['quantity'])) for r in rows): return False
        if report['printed_count'] is not None and count!=report['printed_count']: return False
        if table:
            by_rate=defaultdict(Decimal)
            for r in rows: by_rate[r['vat_rate']]+=dec(r['amount'])
            if dict(by_rate)!={rate:n+v for rate,(n,v) in table.items()}: return False
        return True
    good=[p for p in candidates if complete(p)]
    best=max(candidates,key=lambda p:len(p[0]))
    if good:
        signatures={tuple((label(r['raw_description']),r['amount'],r['line_discount'],r['vat_rate'],r['quantity'],r['unit_price']) for r in p[0]) for p in good}
        if len(signatures)==1: best=good[0]; report['complete_candidate']=True
    report.update(ocr_rows=len(best[0]),unreadable_lines=len(best[1]),candidate_rows=best[0][:150])
    return report

def link_standalone(extracted, evidence):
    """Link only an unambiguous adjacent model discount corroborated by OCR.
    Clear invalid duplicate discount metadata on remaining negative rows, not their amounts.
    Never change the sum of the extracted rows.
    """
    from core import optional_money, price_factor
    items=extracted.get('items',[]); out=[]; linked=0; cleared=0
    original=deepcopy(items)
    for item in items:
        net=optional_money(item.get('amount'))
        if net is not None and net<0:
            name=label(item.get('raw_description') or item.get('description',''))
            prev=out[-1] if out else None
            if name=='ΕΚΠΤΩΣΗ' and prev:
                key=label(prev.get('raw_description') or '')
                gross=optional_money(prev.get('amount')); old=optional_money(prev.get('line_discount'))
                # Any repeated product label makes association ambiguous.
                unique=sum(label(i.get('raw_description') or '')==key for i in items)==1
                matching=[r for r in evidence if label(r['raw_description'])==key]
                signatures={(r['printed_line_total'],r['line_discount'],r['vat_rate']) for r in matching}
                if key and unique and gross is not None and gross>=-net and old in (None,Decimal(0)) and prev.get('line_discount') in (None,'','0','0.00','0,00') and len(signatures)==1:
                    price,discount,vat=next(iter(signatures)); qty=price_factor(prev.get('quantity')); unit=price_factor(prev.get('unit_price'))
                    rate=optional_money(prev.get('vat_rate')); neg_rate=optional_money(item.get('vat_rate'))
                    if (dec(price)==gross and dec(discount)==-net and (rate is None or rate==dec(vat)) and (neg_rate is None or neg_rate==dec(vat))
                            and (qty is None or unit is None or (qty*unit).quantize(CENT,rounding=ROUND_HALF_UP)==gross)):
                        prev.update(amount=fmt(gross+net),line_discount=fmt(-net),price_basis='ocr-linked-discount',price_review='OCR corroborates adjacent discount; verify product association and net price.')
                        linked+=1; continue
            if item.get('line_discount') not in ('',None):
                item['line_discount']=''; cleared+=1
        out.append(item)
    if linked or cleared:
        extracted.setdefault('original_model_items',original)
        extracted['items']=out
    return linked,cleared


def apply(extracted,text):
    from core import item_price_summary, ITEM_SUM_WARNING, normalize
    result=audit(extracted,text)
    warnings=extracted.setdefault('uncertainties',[])
    if not isinstance(warnings,list): warnings=[]; extracted['uncertainties']=warnings
    payment=normalize(extracted.get('payment') or '')
    if payment in {'cash','μετρητά','μετρητα'}: payment='cash'
    elif payment in {'card','κάρτα','καρτα','credit card','debit card'}: payment='card'
    else: payment=''
    cash=result['cash']['status']
    if cash=='matched':
        if payment=='card' or extracted.get('card_last4') or extracted.get('card_evidence')=='conflict':
            extracted['payment_conflict']=True; payment=''
            warnings.append('Cash and card evidence disagree; choose payment account manually.')
        else: payment='cash'; extracted['payment_evidence']='ocr'
    elif cash=='conflict':
        extracted['payment_conflict']=True; payment=''
        warnings.append('Cash tender/change evidence conflicts; verify payment manually.')
    extracted['payment']=payment
    if result['complete_candidate'] and (not item_price_summary(extracted.get('items',[]),extracted.get('total'))['matches'] or any(label(r.get('raw_description') or r.get('description','')).startswith('ΕΚΠΤΩΣΗ') for r in extracted.get('items',[]))):
        # Preserve the original output for diagnostics. Reuse classification only
        # where exactly one label matches AND its price matches gross or net.
        original=extracted.get('items',[])
        for row in result['candidate_rows']:
            matches=[r for r in original if label(r.get('raw_description',''))==label(row['raw_description']) and str(r.get('amount','')).replace(',','.') in {row['amount'],row['printed_line_total']}]
            if len(matches)==1:
                row['category']=matches[0].get('category','')
        extracted['original_model_items']=original
        extracted['items']=result['candidate_rows']
        warnings[:]=[w for w in warnings if w!=ITEM_SUM_WARNING]
        warnings.append('Complete OCR candidate balances to the receipt; proposed replacement rows require manual verification.')
        result['replacement']=True
    linked,cleared=link_standalone(extracted,result.get('photo_candidates',[]))
    if linked: warnings.append(f'Linked {linked} standalone discount rows to OCR-corroborated products; net item sum unchanged. Verify association.')
    if cleared: warnings.append(f'Cleared invalid linked-discount metadata from {cleared} negative adjustment rows. Their negative amounts are preserved; assign the correct category or link manually.')
    if result['count_conflict']: warnings.append('Different printed item counts detected in photos; verify manually.')
    if result['ocr_rows']:
        warnings.append(f"AB-style OCR detected {result['ocr_rows']} priced product rows in one photo; {result['unreadable_lines']} unparsed lines. Verify coverage and separate discount rows.")
    # Never present the OCR count as an actual purchased unit count.
    if result['printed_count'] is not None:
        warnings.append(f"Printed item count detected: {result['printed_count']}. Check purchased quantities and weighed items against the receipt.")
    if result['vat_status']=='conflict': warnings.append('Different OCR VAT breakdowns detected; verify printed table manually.')
    if result['vat_status'] in {'matches','mismatch'}:
        warnings.append(f"OCR VAT table gross total: {result['vat_table_total']}; VAT: {result['vat_total']} ({result['vat_status']} against receipt total). Verify the complete VAT table.")
    # For AB, compare printed unit count to item-row count with explicit
    # quantities when present. A weighed line counts as one item. Missing
    # piece quantities are assumed one for this diagnostic only.
    if is_ab(extracted,text) and result['printed_count'] is not None:
        count=0; known=True; assumed=0
        for row in extracted.get('items',[]):
            try:
                if dec(str(row.get('amount'))) <= 0: continue
                q=row.get('quantity'); unit=row.get('quantity_unit')
                if unit=='kg': count+=1
                elif not q: count+=1; assumed+=1
                elif unit=='pcs' and dec(str(q))==int(dec(str(q))) and dec(str(q))>0: count+=int(dec(str(q)))
                else: known=False
            except (ValueError,ArithmeticError): known=False
        if known:
            result.update(proposed_count=count,count_assumed_single=assumed,count_status='matches' if count==result['printed_count'] else 'mismatch')
            warnings.append(f"Proposed item count {count} vs printed {result['printed_count']} (assumed one unit for {assumed} rows with no quantity); verify physical units.")
    if result['vat_status']=='matches':
        table=vat_table(text); by_rate=defaultdict(Decimal); known=True
        for row in extracted.get('items',[]):
            try:
                rate=fmt(dec(str(row.get('vat_rate')))); value=dec(str(row.get('amount')))
                if not value.is_finite() or not dec(rate).is_finite(): raise ValueError()
                by_rate[rate]+=value
            except (ValueError,ArithmeticError): known=False
        if known:
            result['vat_group_status']='matches' if dict(by_rate)=={rate:n+v for rate,(n,v) in table.items()} else 'mismatch'
            warnings.append('Proposed item totals by VAT rate: '+result['vat_group_status']+' against OCR VAT table. Verify rates and amounts.')
    result.pop('candidate_rows',None)
    # Keep bounded raw evidence for review, not additional imported purchases.
    result['photo_candidates']=result.get('photo_candidates',[])[:150]
    extracted['ocr_verification']=result
    return extracted
