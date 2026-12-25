"""Verified purchase rows and barcode mappings; no changes to ledger amounts."""
import re
from decimal import Decimal, ROUND_HALF_UP
from core import ReceiptError, money, price_factor, validated_date, normalize
from product_memory import key


def valid_ean(value):
    s = str(value or '').strip()
    return bool(re.fullmatch(r'[0-9]{13}', s)) and sum(int(c)*(1 if i%2==0 else 3) for i,c in enumerate(s))%10==0 and s!='0000000000000'


def global_eligible(code):
    # Deliberately conservative: omit local/restricted prefixes, coupons, and
    # other special-purpose ranges. A checksum alone cannot prove assignment.
    return valid_ean(code) and (300 <= int(code[:3]) <= 950 or 953 <= int(code[:3]) <= 976)


def ocr_codes(text):
    # Exact tokens only; do not repair digits, concatenate fragments, or take
    # substrings of longer identifiers. Do not treat repeated codes as duplicates.
    return {s for s in re.findall(r'(?<![0-9])[0-9]{13}(?![0-9])', text or '') if valid_ean(s)}


def annotate(extracted, ocr):
    observed=ocr_codes(ocr)
    parts=re.split(r'(?m)^PHOTO ([1-6]):\s*$',ocr or '')
    sources={}
    for i in range(1,len(parts)-1,2):
        for code in ocr_codes(parts[i+1]): sources.setdefault(code,[]).append(parts[i])
    for item in extracted.get('items', [])[:150]:
        code=str(item.get('barcode') or '').strip()
        item['barcode']=code if valid_ean(code) else ''
        item['barcode_evidence']='ocr' if item['barcode'] in observed else 'model' if item['barcode'] else ''
        item['barcode_photos']=sources.get(item['barcode'],[])
        if code and not item['barcode']:
            item['barcode_warning']='Invalid EAN-13 checksum; read the printed code manually.'
        elif item['barcode_evidence']=='model':
            item['barcode_warning']='Barcode not corroborated by OCR; verify or clear it.'
    return extracted


def init(con):
    con.create_function('receipt_key',1,normalize,deterministic=True)
    con.execute('''CREATE TABLE IF NOT EXISTS barcode_memory (
        scope TEXT NOT NULL, barcode TEXT NOT NULL, merchant TEXT NOT NULL,
        product_name TEXT NOT NULL, category_id TEXT NOT NULL,
        updated TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(scope,barcode))''')
    con.execute('''CREATE TABLE IF NOT EXISTS purchase_history (
        receipt_id INTEGER NOT NULL, row_index INTEGER NOT NULL,
        group_id TEXT NOT NULL, purchase_date TEXT NOT NULL, merchant TEXT NOT NULL,
        product_name TEXT NOT NULL, raw_label TEXT NOT NULL, category_id TEXT NOT NULL,
        category_name TEXT NOT NULL, budget_id TEXT NOT NULL, currency TEXT NOT NULL,
        net_cents INTEGER NOT NULL, discount_cents INTEGER,
        barcode TEXT NOT NULL, quantity TEXT NOT NULL, quantity_unit TEXT NOT NULL,
        unit_price TEXT NOT NULL, vat_rate TEXT NOT NULL, split INTEGER NOT NULL,
        PRIMARY KEY(receipt_id,row_index))''')
    con.execute('CREATE INDEX IF NOT EXISTS purchase_history_date ON purchase_history(purchase_date,receipt_id,row_index)')
    con.execute('CREATE INDEX IF NOT EXISTS purchase_history_barcode ON purchase_history(barcode,purchase_date)')


def mapping(merchant, code, name, category_id, cat, share=False):
    merchant, code, name = (str(v or '').strip() for v in (merchant,code,name))
    if not valid_ean(code): raise ReceiptError('Enter a valid printed EAN-13 (13 digits including checksum).')
    if not merchant or len(merchant)>200 or not name or len(name)>300: raise ReceiptError('Enter a merchant and product name.')
    if str(category_id) not in {str(c['id']) for c in cat['categories']}: raise ReceiptError('Choose a valid product category.')
    if share and not global_eligible(code): raise ReceiptError('This barcode range is restricted or unsupported for cross-merchant matching. Save it for this merchant only.')
    return ('*' if share else key(merchant),code,merchant,name,str(category_id))


def save_mapping(con, entry, *, replace=False):
    old=con.execute('SELECT product_name,category_id FROM barcode_memory WHERE receipt_key(scope)=? AND barcode=?',(normalize(entry[0]),entry[1])).fetchall()
    if any(tuple(row)!=entry[3:] for row in old) and not replace:
        raise ReceiptError('Conflicting remembered barcode. Update or delete its mapping on the Product dictionary page first.')
    con.execute('''INSERT INTO barcode_memory(scope,barcode,merchant,product_name,category_id)
        VALUES(?,?,?,?,?) ON CONFLICT(scope,barcode) DO UPDATE SET
        merchant=excluded.merchant,product_name=excluded.product_name,category_id=excluded.category_id,updated=CURRENT_TIMESTAMP''',entry)


def lookup(con, extracted, cat):
    merchant=normalize(extracted.get('merchant'))
    categories={str(c['id']):c['name'] for c in cat['categories']}
    changed=False
    for item in extracted.get('items',[])[:150]:
        code=item.get('barcode')
        if item.get('memory_warning'): continue
        if not merchant or not valid_ean(code) or item.get('barcode_evidence')!='ocr': continue
        try:
            if money(item.get('amount'))<=0: continue
        except ReceiptError: continue
        rows=con.execute('SELECT product_name,category_id FROM barcode_memory WHERE barcode=? AND receipt_key(scope) IN (?,?)',(code,merchant,'*' if global_eligible(code) else merchant)).fetchall()
        if not rows: continue
        identities={tuple(r) for r in rows}
        if len(identities)!=1:
            item['barcode_warning']='Conflicting barcode mappings; verify product manually.'
            item['category']=''; item['remembered']=False; changed=True; continue
        name,cid=next(iter(identities))
        if item.get('remembered') and (item['description']!=name or item['category']!=categories.get(cid,'')):
            item['barcode_warning']='Barcode and printed-label mappings disagree; verify both before learning.'
            item['category']=''; item['remembered']=False; changed=True; continue
        item.update(description=name,category=categories.get(cid,''),remembered=True,remembered_category_missing=cid not in categories,barcode_remembered=True)
        changed=True
    if changed:
        positive=[i.get('category','') for i in extracted.get('items',[])[:150] if _positive(i)]
        extracted['category']=positive[0] if positive and positive[0] and len(set(positive))==1 else ''
    return extracted


def _positive(item):
    try: return money(item.get('amount'))>0
    except ReceiptError: return False


META_FIELDS=('barcode','quantity','quantity_unit','unit_price','vat_rate')


def metadata(row, confirmed):
    blank={k:'' for k in META_FIELDS}
    if not confirmed or money(row['amount'])<=0: return blank
    raw={k:str(row.get(k) or '').strip() for k in META_FIELDS}
    if raw['barcode'] and not valid_ean(raw['barcode']): raise ReceiptError('Invalid EAN-13 checksum. Correct or clear the barcode before confirming metadata.')
    if raw['quantity_unit'] not in {'','pcs','kg','l','m'}: raise ReceiptError('Choose a supported quantity unit.')
    for k in ('quantity','unit_price','vat_rate'):
        if not raw[k]: continue
        d=price_factor(raw[k])
        if d is None or (k=='quantity' and d<=0) or (k=='vat_rate' and (d>100 or d!=d.quantize(Decimal('.01')))):
            raise ReceiptError('Invalid '+k+'; correct or clear the optional metadata.')
        raw[k]=format(d,'f')
    if not raw['quantity'] and raw['quantity_unit']: raise ReceiptError('A quantity unit needs a quantity.')
    if raw['quantity'] and raw['unit_price']:
        gross=(Decimal(raw['quantity'])*Decimal(raw['unit_price'])).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
        net=money(row['amount']); disc=row.get('line_discount')
        if (disc not in (None,'') and abs(gross-net-abs(money(disc)))>Decimal('.01')) or (disc in (None,'') and net-gross>Decimal('.01')):
            raise ReceiptError('Quantity × unit price conflicts with net amount/discount. Correct or clear the optional fields.')
    return raw


def prepare_rows(rows, cat, form):
    """Rows already reconcile; keep unknown metadata unknown, even for one-item receipts."""
    categories={str(c['id']):c['name'] for c in cat['categories']}
    budgets={str(b['id']) for b in cat['budgets']}
    for row in rows:
        if not str(row['description']).strip() or len(str(row['description']))>300: raise ReceiptError('Enter an item description (max 300 characters).')
        c,b=str(row.get('category','')),str(row.get('budget',''))
        if (c and c not in categories) or (b and b not in budgets): raise ReceiptError('Unknown item category or budget.')
        row.update(category_name=categories.get(c,''))
    return rows


def learn_entries(con, form, reviewed, cat):
    if form.get('verified_product_metadata')!='yes': return []
    selected=set(form.getlist('remember_row')); share=form.get('share_barcodes')=='yes'
    entries={}
    for row in reviewed:
        if str(row['row_index']) not in selected or not row.get('barcode'): continue
        entry=mapping(form.get('merchant'),row['barcode'],row['description'],row['category'],cat,share and global_eligible(row['barcode']))
        if entry[:2] in entries and entries[entry[:2]]!=entry: raise ReceiptError('Conflicting barcode mappings in this receipt.')
        old=con.execute('SELECT product_name,category_id FROM barcode_memory WHERE receipt_key(scope)=? AND barcode=?',(normalize(entry[0]),entry[1])).fetchall()
        if any(tuple(row)!=entry[3:] for row in old): raise ReceiptError('Conflicting remembered barcode. Edit it on the Product dictionary page first.')
        entries[entry[:2]]=entry
    return list(entries.values())


def save_history(con, rid, group, form, rows):
    for row in rows:
        discount=row.get('line_discount'); net=money(row['amount'])
        con.execute('''INSERT INTO purchase_history VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (rid,row['row_index'],str(group),str(validated_date(form['date'])),str(form['merchant']).strip(),
             str(row['description']).strip(),str(row.get('raw_description',''))[:300],str(row.get('category','')),row['category_name'],str(row.get('budget','')),'EUR',
             int(net*100),int(abs(money(discount))*100) if discount not in ('',None) and net>=0 else None,
             *(row.get(k,'') for k in META_FIELDS),int(form.get('split')=='yes')))


def query(con, barcode='', merchant='', start='', end='', page=1, limit=100):
    if barcode and not valid_ean(barcode): raise ReceiptError('Filter by a valid EAN-13.')
    if len(merchant)>200: raise ReceiptError('Merchant filter too long.')
    for value in (start,end):
        if value and str(validated_date(value))!=value: raise ReceiptError('Use YYYY-MM-DD dates.')
    if start and end and start>end: raise ReceiptError('Start date must precede end date.')
    where=[]; args=[]
    for value,clause in [(barcode,'barcode=?'),(normalize(merchant),'receipt_key(merchant)=?'),(start,'purchase_date>=?'),(end,'purchase_date<=?')]:
        if value: where.append(clause); args.append(value)
    sql=' FROM purchase_history'+(' WHERE '+' AND '.join(where) if where else '')
    count,net,discount,known=con.execute('SELECT COUNT(*),COALESCE(SUM(net_cents),0),COALESCE(SUM(discount_cents),0),COUNT(discount_cents)'+sql,args).fetchone()
    rows=[dict(r) for r in con.execute('SELECT *'+sql+' ORDER BY purchase_date DESC,receipt_id DESC,row_index LIMIT ? OFFSET ?',(*args,limit,(page-1)*limit))]
    for row in rows:
        row['net_amount']=format(Decimal(row.pop('net_cents'))/100,'.2f')
        d=row.pop('discount_cents'); row['linked_discount']=None if d is None else format(Decimal(d)/100,'.2f')
        row['gross_amount']=None if d is None else format(Decimal(row['net_amount'])+Decimal(row['linked_discount']),'.2f')
    # Compare only verified printed prices per explicit billed unit, never mix
    # kg with pieces, or treat a pre-discount unit price as the net unit price.
    price_groups={}
    prices_truncated=bool(barcode and count>10000)
    if barcode and not prices_truncated:
        for store,unit,price,day in con.execute('SELECT merchant,quantity_unit,unit_price,purchase_date'+sql+' ORDER BY purchase_date,receipt_id,row_index',args):
            if not unit or not price: continue
            val=Decimal(price)
            group=price_groups.setdefault((normalize(store),unit),{'merchant':store,'unit':unit,'count':0,'min':val,'max':val})
            group.update(merchant=store,count=group['count']+1,min=min(group['min'],val),max=max(group['max'],val),latest=val,latest_date=day)
    price_stats=[{k:format(v,'f') if isinstance(v,Decimal) else v for k,v in g.items()} for g in price_groups.values()]
    return {'rows':rows,'count':count,'page':page,'page_size':limit,'net_total':format(Decimal(net)/100,'.2f'),'known_linked_discounts':format(Decimal(discount)/100,'.2f'),'rows_with_known_discount':known,'unit_price_comparison':price_stats,'price_comparison_omitted_large_range':prices_truncated}
