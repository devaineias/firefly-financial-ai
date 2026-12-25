"""Local, explicitly verified, merchant-scoped receipt product mappings."""
import unicodedata
from core import ReceiptError, money, normalize


def key(value):
    # Conservative matching: retain punctuation, pack sizes and all digits.
    return ' '.join(unicodedata.normalize('NFC', str(value or '')).casefold().split())


def init(con):
    con.create_function('receipt_key',1,normalize,deterministic=True)
    con.execute('''CREATE TABLE IF NOT EXISTS product_memory (
        merchant_key TEXT NOT NULL, raw_key TEXT NOT NULL,
        merchant TEXT NOT NULL, raw_label TEXT NOT NULL,
        product_name TEXT NOT NULL, category_id TEXT NOT NULL,
        category_name TEXT NOT NULL, updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (merchant_key, raw_key))''')


def entry(merchant, raw, name, category_id, cat):
    merchant, raw, name = (str(v or '').strip() for v in (merchant, raw, name))
    if not merchant or len(merchant) > 200 or not raw or len(raw) > 300 or not name or len(name) > 300:
        raise ReceiptError('Remembered products need a merchant, printed label and product name (max 200/300/300 characters).')
    category = next((c for c in cat['categories'] if str(c['id']) == str(category_id)), None)
    if not category:
        raise ReceiptError('Choose a valid item category for each product to remember.')
    return (key(merchant), key(raw), merchant, raw, name, str(category['id']), category['name'])


def save(con, entries):
    con.executemany('''INSERT INTO product_memory
        (merchant_key,raw_key,merchant,raw_label,product_name,category_id,category_name)
        VALUES (?,?,?,?,?,?,?) ON CONFLICT(merchant_key,raw_key) DO UPDATE SET
        merchant=excluded.merchant, raw_label=excluded.raw_label,
        product_name=excluded.product_name, category_id=excluded.category_id,
        category_name=excluded.category_name, updated=CURRENT_TIMESTAMP''', entries)


def lookup(con, extracted, cat):
    """Apply local mappings to review suggestions only. Never change amounts."""
    merchant = normalize(extracted.get('merchant'))
    if not merchant:
        return extracted
    categories = {str(c['id']): c['name'] for c in cat['categories']}
    remembered = False
    for item in extracted.get('items', [])[:150]:
        raw = normalize(item.get('raw_description'))
        if not raw:
            continue
        try:
            if money(item.get('amount')) <= 0:
                continue
        except ReceiptError:
            continue
        rows = con.execute('SELECT DISTINCT product_name,category_id FROM product_memory WHERE receipt_key(merchant_key)=? AND receipt_key(raw_key)=?', (merchant,raw)).fetchall()
        if not rows:
            continue
        if len(rows)>1:
            item.update(remembered=False,category='',name_status='uncertain',
                        memory_warning='Conflicting accent/case variants in the product dictionary; verify and correct them manually.')
            remembered=True
            continue
        row=rows[0]
        item['description'] = row[0]
        item['category'] = categories.get(row[1], '')
        item['remembered'] = True
        item['remembered_category_missing'] = row[1] not in categories
        remembered = True
    if remembered:
        # For a single-category purchase, let verified mappings improve the whole-receipt suggestion too.
        positive = []
        for item in extracted.get('items', [])[:150]:
            try:
                if money(item.get('amount')) > 0:
                    positive.append(item.get('category',''))
            except ReceiptError:
                positive.append('')
        if positive and positive[0] and len(set(positive)) == 1:
            extracted['category'] = positive[0]
        else:
            # Never silently assume a mixed receipt fits one category.
            extracted['category'] = ''
    return extracted


def approved_entries(form, extracted, cat, rows):
    """Use stored raw labels, not client-supplied labels, and explicit row opt-in."""
    selected = form.getlist('remember_row')
    if not selected:
        return []
    items = extracted.get('items', [])[:150]
    merchant = form.get('merchant','')
    # A corrected merchant is allowed; matching next time requires that merchant label.
    entries = {}
    for value in selected:
        if not str(value).isascii() or not str(value).isdigit():
            raise ReceiptError('Invalid remembered row; reload the receipt.')
        index = int(value)
        if index >= len(items) or index >= len(rows):
            raise ReceiptError('Only existing printed product rows can be remembered.')
        row = rows[index]
        if money(row['amount']) <= 0:
            raise ReceiptError('Only positive purchase rows can be remembered, not discounts.')
        value = entry(merchant, items[index].get('raw_description'), row['description'], row['category'], cat)
        pair = value[:2]
        if pair in entries and entries[pair][4:] != value[4:]:
            raise ReceiptError('Conflicting remembered product names or categories for the same printed label.')
        entries[pair] = value
    return list(entries.values())
