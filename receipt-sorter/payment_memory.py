"""Local, explicitly verified payment mappings. Never authorizes imports."""
import re
from core import ReceiptError, normalize


def init(con):
    con.execute('''CREATE TABLE IF NOT EXISTS payment_memory (
        payment_key TEXT NOT NULL, account_id TEXT NOT NULL,
        account_name TEXT NOT NULL, updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(payment_key, account_id))''')


def key(value):
    value = str(value or '').strip()
    if value != 'cash' and not re.fullmatch(r'[0-9]{4}', value):
        raise ReceiptError('Enter exactly four card digits, or select Cash. Never enter a full card number.')
    return value


def eligible_assets(cat):
    return [a for a in cat.get('assets', []) if a.get('active', True) and a.get('currency') == 'EUR']


def save(con, payment_key, account_id, cat):
    payment_key = key(payment_key)
    account = next((a for a in eligible_assets(cat) if a['id'] == str(account_id)), None)
    if account is None:
        raise ReceiptError('Choose an active EUR asset account.')
    # Cash has a single explicitly configured default; card collisions are kept
    # as multiple mappings so a shared ending cannot silently select an account.
    if payment_key == 'cash':
        con.execute('DELETE FROM payment_memory WHERE payment_key=?', (payment_key,))
    con.execute('''INSERT INTO payment_memory(payment_key,account_id,account_name)
        VALUES(?,?,?) ON CONFLICT(payment_key,account_id) DO UPDATE SET
        account_name=excluded.account_name,updated=CURRENT_TIMESTAMP''',
        (payment_key, account['id'], account['name']))


def forget(con, payment_key, account_id):
    con.execute('DELETE FROM payment_memory WHERE payment_key=? AND account_id=?',
                (key(payment_key), str(account_id)))


def suggest(con, extracted, cat):
    """Only a unique, current mapping may preselect an account. No writes."""
    def result(message, source='', matched=''):
        return {'source': source, 'message': message, 'matched': matched}
    if extracted.get('currency') != 'EUR':
        return result('Confirm EUR currency and select the payment account manually.')
    if extracted.get('payment_conflict'):
        return result('Conflicting payment evidence; choose the account manually.')
    evidence = extracted.get('card_evidence')
    ending = str(extracted.get('card_last4') or '').strip()
    payment = normalize(extracted.get('payment') or '')
    cash = payment in {'cash', 'μετρητά', 'μετρητα'}
    if evidence == 'conflict' or any('conflicting card endings' in str(w).lower() for w in extracted.get('uncertainties') or []):
        return result('Conflicting card endings; choose the account manually.')
    if ending and cash:
        return result('Cash and card evidence disagree; choose the account manually.')
    if ending and re.fullmatch(r'[0-9]{4}', ending):
        payment_key = ending
    elif cash and not ending:
        payment_key = 'cash'
    else:
        return result('No reliable payment identifier; choose the account manually.')
    rows = con.execute('SELECT account_id FROM payment_memory WHERE payment_key=?', (payment_key,)).fetchall()
    if not rows:
        return result('No saved payment mapping. Choose the account or add a verified mapping in Payment accounts.')
    if len(rows) != 1:
        return result('Several accounts share this card ending; choose the account manually.')
    account = next((a for a in eligible_assets(cat) if a['id'] == rows[0][0]), None)
    if account is None:
        return result('Saved account is no longer an active EUR asset account. Update the mapping.')
    if payment_key != 'cash' and evidence != 'ocr':
        return result('Saved mapping matches ' + account['name'] + ', but the ending has no OCR evidence. Select manually after checking the image.', matched=account['id'])
    return result('Suggested from saved ' + ('cash' if cash else 'card ending') + ' mapping: ' + account['name'] + '. Verify against the original receipt.', source=account['id'], matched=account['id'])
