import io
import unittest
from unittest.mock import patch, Mock
from PIL import Image
import core


def tsv(*lines):
    out = ['level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext']
    for i, words in enumerate(lines, 1):
        for j, (word, conf) in enumerate(words, 1):
            out.append(f'5\t1\t1\t1\t{i}\t{j}\t0\t0\t10\t10\t{conf}\t{word}')
    return '\n'.join(out)


def jpeg():
    buf = io.BytesIO()
    Image.new('RGB',(400,800),'white').save(buf,'JPEG')
    return buf.getvalue()


class OCRQualityTests(unittest.TestCase):
    def test_filter_noise_preserve_whole_line(self):
        data = core.parse_ocr_tsv(tsv([('ΜΗΛΑ',96),('500G',88),('3,17',40)], [('ee',0),('SoS',12),('..',0)]))
        self.assertIn('ee SoS ..', data['text'])
        self.assertEqual(data['hints'],'ΜΗΛΑ 500G 3,17')
        self.assertTrue(core.weak_ocr(data))

    def test_blank(self):
        result = core.parse_ocr_tsv('')
        self.assertTrue(core.weak_ocr(result))
        self.assertEqual(result['hints'],'')

    def test_preprocessing(self):
        img = Image.new('RGB',(400,800),'gray')
        cleaned = core.prepare_ocr_image(img)
        self.assertEqual(cleaned.mode,'L')
        self.assertEqual(cleaned.size,(800,1600))
        self.assertEqual(img.mode,'RGB')

    def test_weak_scan_retries(self):
        bad = core.parse_ocr_tsv(tsv([('ee',1),('SoS',10)]))
        good = core.parse_ocr_tsv(tsv([('ΜΗΛΑ',97),('500G',95),('3,17',95)], [('TOTAL',95),('14,86',95)], [('CARD',98),('12345678****0123',97)]))
        with patch.object(core,'run_ocr_pass',side_effect=[bad,good]) as run:
            text,hints,weak,cards = core.receipt_ocr(jpeg())
        self.assertEqual(run.call_count,2)
        self.assertTrue(run.call_args.kwargs['adaptive'])
        self.assertEqual(text,good['text'])
        self.assertEqual(hints,good['hints'])
        self.assertFalse(weak)
        self.assertEqual(cards,{'0123'})

    def test_good_scan_no_retry(self):
        good = core.parse_ocr_tsv(tsv([('ΜΗΛΑ',97),('500G',95),('3,17',95)], [('TOTAL',95),('14,86',95)], [('CARD',98),('12345678****0123',97)]))
        with patch.object(core,'run_ocr_pass',return_value=good) as run:
            core.receipt_ocr(jpeg())
        self.assertEqual(run.call_count,1)

    def test_weak_hints_not_sent(self):
        bad = core.parse_ocr_tsv(tsv([('ee',5),('SoS',10)]))
        with patch.object(core,'run_ocr_pass',return_value=bad):
            text,hints,weak,_ = core.receipt_ocr(jpeg())
        self.assertEqual(text,'ee SoS')
        self.assertEqual(hints,'')
        self.assertTrue(weak)

    def test_conflicting_card_candidates_preserved(self):
        first = core.parse_ocr_tsv(tsv([('12345678****0123',50)]))
        second = core.parse_ocr_tsv(tsv([('12345678****5678',95)]))
        with patch.object(core,'run_ocr_pass',side_effect=[first,second]):
            text,_,_,cards = core.receipt_ocr(jpeg())
        self.assertEqual(cards,{'0123','5678'})
        self.assertEqual(core.resolve_card_last4({'card_last4':''},text,cards)['card_last4'],'')

    def test_model_receives_hints_not_noisy_review_text(self):
        response = Mock(); response.json.return_value = {'message':{'content':'{"payment":"card","card_last4":"","items":[]}'}}
        with patch.object(core,'receipt_ocr',return_value=('noisy full transcription','TOTAL 12.44',True,set())), patch.object(core,'footer_card_endings',return_value=set()), patch.object(core.requests,'post',return_value=response) as post:
            result,review = core.extract(jpeg(),{'categories':[]})
        self.assertEqual(review,'noisy full transcription')
        prompt=post.call_args.kwargs['json']['messages'][1]['content']
        self.assertIn('TOTAL 12.44',prompt)
        self.assertNotIn('noisy full transcription',prompt)
        self.assertIn('Low OCR quality',result['uncertainties'][0])

if __name__ == '__main__': unittest.main()
