import json, unittest, sqlite3
from unittest.mock import patch, Mock
from decimal import Decimal
import core, receipt_verification as v, payment_memory as payments

# Entirely synthetic Greek receipt in an AB-style layout.
AB='''ΑΒ ΒΑΣΙΛΟΠΟΥΛΟΣ (ΣΥΝΘΕΤΙΚΟ ΔΕΙΓΜΑ)
ΑΠΟΔΕΙΞΗ ΛΙΑΝΙΚΩΝ ΣΥΝΑΛΛΑΓΩΝ
ΞΥΔΙ ΜΗΛΟΥ 4,52 13,00%
ΨΩΜΙ ΟΛΙΚΗΣ 2,26 13,00%
ΕΚΠΤΩΣΗ -0,26 13,00%
ΣΑΠΟΥΝΙ ΛΕΒΑΝΤΑ 3,18 6,00%
ΠΙΠΕΡΙ ΤΡΙΜΜΕΝΟ 1,13 13,00%
ΠΙΤΕΣ ΣΙΤΟΥ 2,26 13,00%
ΕΚΠΤΩΣΗ -0,26 13,00%
ΚΡΙΤΣΙΝΙΑ ΣΙΚΑΛΗΣ 3,39 13,00%
ΕΚΠΤΩΣΗ -0,39 13,00%
ΧΥΜΟΣ ΜΗΛΟΥ
2 X 0,70 1,40 13,00%
ΔΥΟΣΜΟΣ ΝΩΠΟΣ 1,13 13,00%
ΝΙΦΑΔΕΣ ΒΡΩΜΗΣ 5,65 13,00%
ΑΧΛΑΔΙΑ
0,250 KG X 4,00 1,00 13,00%
ΛΕΜΟΝΙΑ
0,300 KG X 4,00 1,20 13,00%
ΚΑΡΟΤΑ
0,500 KG X 1,00 0,50 13,00%
ΝΤΟΜΑΤΕΣ 2,26 13,00%
ΚΟΛΟΚΥΘΙΑ
0,400 KG X 2,00 0,80 13,00%
ΜΑΡΟΥΛΙ 1,13 13,00%
ΣΑΚΟΥΛΑ 0,25 24,00%
ΣΥΝΟΛΟ 31,15 ΕΥΡΩ
ΣΥΝΟΛΟ ΕΙΔΩΝ *17*
ΜΕΤΡΗΤΑ 32,65
ΡΕΣΤΑ 1,50
ΑΝΑΛΥΣΗ ΦΠΑ
6,00% 3,00 0,18
13,00% 24,53 3,19
24,00% 0,20 0,05
ΑΝΑΛΥΣΗ ΤΕΛΩΝ
'''

def sample(): return {'merchant':'ΑΒ ΒΑΣΙΛΟΠΟΥΛΟΣ','date':'2025-03-10','total':'31.15','currency':'EUR','payment':'32.65','items':[{'description':'Merged','raw_description':'Merged','amount':'15.00'}], 'uncertainties':[]}

class VerificationTests(unittest.TestCase):
    def test_exact_ab_reconstruction(self):
        x=v.apply(sample(),AB); r=x['ocr_verification']; self.assertTrue(r['replacement']); self.assertEqual(len(x['items']),16)
        self.assertEqual(core.item_price_summary(x['items'],x['total'])['difference'],'0.00')
        self.assertEqual(core.linked_discount_total(x['items']),Decimal('.91'))
        self.assertEqual(r['printed_count'],17); self.assertEqual(r['proposed_count'],17);self.assertEqual(r['vat_total'],'3.42');self.assertEqual(r['vat_group_status'],'matches')
        self.assertEqual(x['payment'],'cash');self.assertEqual(x['payment_evidence'],'ocr')
        self.assertEqual(x['original_model_items'][0]['amount'],'15.00')
        self.assertEqual(x['items'][1]['amount'],'2.00');self.assertEqual(x['items'][1]['line_discount'],'0.26')
    def test_missing_ocr_row_not_balanced(self):
        x=v.apply(sample(),AB.replace('ΔΥΟΣΜΟΣ ΝΩΠΟΣ 1,13 13,00%\n',''))
        self.assertFalse(x['ocr_verification']['complete_candidate']);self.assertEqual(x['items'][0]['amount'],'15.00')
    def test_unparsed_label_not_merged(self):
        x=v.audit(sample(),AB.replace('1,13 13,00%','broken'))
        self.assertGreater(x['unreadable_lines'],0);self.assertFalse(x['complete_candidate'])
    def test_orphan_discount(self):
        x=v.audit(sample(),AB.replace('ΨΩΜΙ ΟΛΙΚΗΣ 2,26 13,00%\n',''))
        self.assertFalse(x['complete_candidate'])
    def test_duplicate_photos_preserve_physical_rows(self):
        # Two complete photos are alternative candidates, not summed.
        x=v.apply(sample(),'PHOTO 1:\n'+AB+'\nPHOTO 2:\n'+AB)
        self.assertEqual(len(x['items']),16);self.assertEqual(core.linked_discount_total(x['items']),Decimal('.91'))
    def test_count_conflict_rejects_replacement(self):
        self.assertFalse(v.audit(sample(),AB.replace('*17*','*18*'))['complete_candidate'])
    def test_vat_conflict_rejects_replacement(self):
        self.assertFalse(v.audit(sample(),AB.replace('24,53 3,19','24,53 3,20'))['complete_candidate'])
    def test_cash_mismatch_and_model_card(self):
        x=v.apply(sample(),AB.replace('32,65','32,66'));self.assertTrue(x['payment_conflict']);self.assertEqual(x['payment'],'')
        x=sample();x['payment']='card';x=v.apply(x,AB);self.assertTrue(x['payment_conflict']);self.assertEqual(x['payment'],'')
    def test_cash_different_photos_not_combined(self):
        self.assertEqual(v.cash_evidence('PHOTO 1:\nΜΕΤΡΗΤΑ 32,65\nPHOTO 2:\nΡΕΣΤΑ 1,50','31.15')['status'],'unknown')
    def test_cash_mapping_conflict(self):
        con=sqlite3.connect(':memory:');payments.init(con)
        cat={'assets':[{'id':'1','name':'Cash','currency':'EUR'}]};payments.save(con,'cash','1',cat)
        self.assertEqual(payments.suggest(con,v.apply(sample(),AB),cat)['source'],'1')
        self.assertEqual(payments.suggest(con,{'currency':'EUR','payment':'cash','payment_conflict':True},cat)['source'],'')
        con.close()
    def test_non_ab_does_not_replace_rows(self):
        x=sample();x['merchant']='Other';r=v.audit(x,AB.replace('ΑΒ ΒΑΣΙΛΟΠΟΥΛΟΣ','Other'));self.assertFalse(r['complete_candidate'])
    def test_partial_ocr_links_standalone_discount_without_changing_sum(self):
        x=sample();x['items']=[{'raw_description':'ΨΩΜΙ ΟΛΙΚΗΣ','amount':'2.26','category':'Groceries'}, {'raw_description':'ΕΚΠΤΩΣΗ','amount':'-0.26','line_discount':'0.26'}]
        text=AB.replace('ΔΥΟΣΜΟΣ ΝΩΠΟΣ 1,13 13,00%\n','')
        x=v.apply(x,text);self.assertEqual(len(x['items']),1);self.assertEqual(x['items'][0]['amount'],'2.00');self.assertEqual(x['items'][0]['line_discount'],'0.26');self.assertEqual(x['items'][0]['category'],'Groceries')
    def test_uncorroborated_discount_not_linked(self):
        x=sample();x['items']=[{'raw_description':'Unrelated','amount':'2.26'}, {'raw_description':'ΕΚΠΤΩΣΗ','amount':'-0.26','line_discount':'0.26'}]
        text=AB.replace('ΔΥΟΣΜΟΣ ΝΩΠΟΣ 1,13 13,00%\n','')
        x=v.apply(x,text);self.assertEqual(len(x['items']),2);self.assertEqual(x['items'][1]['amount'],'-0.26');self.assertEqual(x['items'][1]['line_discount'],'')
    def test_conflicting_count_across_photos(self):
        x=v.audit(sample(),'PHOTO 1:\n'+AB+'\nPHOTO 2:\nΣΥΝΟΛΟ ΕΙΔΩΝ *18*');self.assertTrue(x['count_conflict']);self.assertFalse(x['complete_candidate'])
    def test_conflicting_vat_across_photos(self):
        x=v.audit(sample(),'PHOTO 1:\n'+AB+'\nPHOTO 2:\nΑΝΑΛΥΣΗ ΦΠΑ\n13,00% 24,53 3,20');self.assertEqual(x['vat_status'],'conflict');self.assertFalse(x['complete_candidate'])
    def test_partial_photos_never_combined_for_replacement(self):
        first=AB[:AB.index('ΔΥΟΣΜΟΣ')];second=AB[AB.index('ΔΥΟΣΜΟΣ'):]
        r=v.audit(sample(),'PHOTO 1:\n'+first+'\nPHOTO 2:\n'+second);self.assertFalse(r['complete_candidate']);self.assertEqual({x['ocr_photo'] for x in r['photo_candidates']},{'1','2'})
    def test_extra_correction_rows_and_review_panel(self):
        import app, test_receipts
        from fastapi.testclient import TestClient
        from starlette.datastructures import FormData
        fixture=test_receipts.StateTests();fixture.setUp();self.addCleanup(fixture.tearDown)
        x=v.apply(sample(),AB.replace('1,13 13,00%','broken'))
        app.update(fixture.rid,extracted=json.dumps(x),status='review')
        with patch.object(app,'catalog',return_value=test_receipts.CAT),patch.object(app,'candidates',return_value=[]):
            html=TestClient(app.app,base_url='http://localhost:3080').get(f'/receipt/{fixture.rid}')
        self.assertEqual(html.status_code,200);self.assertIn('Independent OCR checks',html.text);self.assertEqual(html.text.count('name="line_desc"'),13)
        fields=FormData([(k,'') for k in ('line_desc','line_amount','line_category','line_budget') for _ in range(13)])
        self.assertEqual(len(app.review_rows(fields,x)),13)
    def test_one_bounded_retry(self):
        text=AB.replace('1,13 13,00%','broken')
        first=Mock();first.json.return_value={'message':{'content':json.dumps(sample())}}
        lines=AB.splitlines(); middle=len(lines)//2
        repaired={'sections':[{'index':1,'lines':lines[:middle]},{'index':2,'lines':lines[middle:]}]}
        second=Mock();second.json.return_value={'message':{'content':json.dumps(repaired)}}
        with patch.object(core,'receipt_ocr',return_value=(text,text,False,set())),patch.object(core.requests,'post',side_effect=[first,second]) as post,patch('receipt_transcription.focused_sections',return_value=[b'top',b'bottom']):
            x,_=core.extract(b'not image',{'categories':[]},frames=[b'not image'])
        self.assertEqual(post.call_count,2);self.assertEqual(len(x['items']),16);self.assertIn('Focused line transcription proposed', ' '.join(x['uncertainties']))
        self.assertEqual(x['transcription_retry']['status'],'reconciled')
    def test_retry_failure_preserves_original(self):
        text=AB.replace('1,13 13,00%','broken');first=Mock();first.json.return_value={'message':{'content':json.dumps(sample())}}
        with patch.object(core,'receipt_ocr',return_value=(text,text,False,set())),patch.object(core.requests,'post',side_effect=[first,core.requests.Timeout()]) as post,patch('receipt_transcription.focused_sections',return_value=[b'top',b'bottom']):
            x,_=core.extract(b'not image',{'categories':[]},frames=[b'not image'])
        self.assertEqual(post.call_count,2);self.assertEqual(x['items'][0]['amount'],'15.00')

if __name__=='__main__': unittest.main()
