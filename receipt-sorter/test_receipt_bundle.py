import base64, io, json, os, time, unittest, warnings, zipfile
from unittest.mock import patch, Mock
from PIL import Image
from fastapi.testclient import TestClient
import app, core, receipt_bundle as bundles, test_receipts
from test_long_scans import picture


def pack(frames, names=None):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for i,frame in enumerate(frames):
            z.writestr(names[i] if names else f'frame-{i+1:02d}.jpg',frame)
    return out.getvalue()

class BundleTests(unittest.TestCase):
    def setUp(self):
        self.frames=[picture(320,500),picture(320,600)]
    def test_roundtrip(self):
        self.assertEqual(bundles.read_pack(pack(self.frames)),self.frames)
    def test_bad_path_order_and_duplicate_names(self):
        for names in [['../frame-01.jpg','frame-02.jpg'],['frame-02.jpg','frame-01.jpg'],['frame-01.jpg','frame-01.jpg']]:
            with self.assertRaises(ValueError): bundles.read_pack(pack(self.frames,names))
    def test_empty_and_over_count(self):
        for frames in [[],self.frames*4]:
            with self.assertRaises(ValueError): bundles.read_pack(pack(frames))
    def test_invalid_images_and_zip(self):
        for raw in [b'bad',pack([b'not jpeg']),pack([picture(320,500,'PNG')])]:
            with self.assertRaises(ValueError): bundles.read_pack(raw)
    def test_size_cap(self):
        with patch.object(bundles,'MAX_FRAME_BYTES',50):
            with self.assertRaises(ValueError): bundles.read_pack(pack(self.frames))
        with patch.object(bundles,'MAX_PACK_BYTES',50):
            with self.assertRaises(ValueError): bundles.read_pack(pack(self.frames))
    def test_overview(self):
        result=bundles.contact_sheet(self.frames)
        with Image.open(io.BytesIO(result)) as im:
            self.assertEqual(im.format,'JPEG');self.assertEqual(im.width,1000);self.assertGreater(im.height,1100)
    def test_extraction_uses_ordered_frames_one_request(self):
        response=Mock();response.json.return_value={'message':{'content':json.dumps({'payment':'cash','items':[]})}}
        with patch.object(core,'receipt_ocr',side_effect=[('first','first',False,{'0123'}),('second','second',True,{'4321'})]) as ocr, patch.object(core.requests,'post',return_value=response) as post:
            result,text=core.extract(b'not a source image',{'categories':[]},frames=self.frames)
        self.assertEqual(ocr.call_count,2);self.assertEqual(post.call_count,1)
        data=post.call_args.kwargs['json'];self.assertEqual([base64.b64decode(x) for x in data['messages'][1]['images']],self.frames)
        self.assertIn('same printed row',data['messages'][0]['content']);self.assertIn('PHOTO 2',text)
        self.assertEqual(result['card_last4'],'');self.assertTrue(any('Overlapping photo set' in x for x in result['uncertainties']))

class BundleIntegrationTests(unittest.TestCase):
    setUp=test_receipts.StateTests.setUp
    tearDown=test_receipts.StateTests.tearDown
    def test_sync_once_and_originals(self):
        frames=[picture(320,500),picture(320,600)]
        raw=pack(frames); inbox=app.STATE/'inbox'; inbox.mkdir(); path=inbox/'test.receiptpack';path.write_bytes(raw);os.utime(path,(time.time()-10,time.time()-10))
        with patch.object(app,'INBOX',inbox),patch.object(app,'SEEN_FILES',{}):
            app.scan();app.scan()
        with app.db() as c:
            rows=c.execute("SELECT * FROM receipts WHERE filename='test.receiptpack'").fetchall()
        self.assertEqual(len(rows),1); rid=rows[0]['id']; self.assertEqual(app.ingest(raw,'same.receiptpack'),rid)
        # process_one must use the group as a single receipt, not the overview image.
        with patch.object(app,'catalog',return_value=test_receipts.CAT),patch.object(app,'extract',return_value=({'items':[]},'ocr')) as extract:
            app.process_one()
            self.assertEqual(extract.call_args.kwargs['frames'],frames)
        self.assertEqual(app.get(rid)['status'],'review')
        client=TestClient(app.app,base_url='http://localhost:3080')
        self.assertEqual(client.get(f'/receipt/{rid}/frame/2').content,frames[1]);self.assertEqual(client.get(f'/receipt/{rid}/frame/3').status_code,404)
        with patch.object(app,'catalog',return_value=test_receipts.CAT),patch.object(app,'candidates',return_value=[]):
            html=client.get(f'/receipt/{rid}').text
        self.assertIn('verified_frames',html);self.assertIn('Photo 2',html)
        with self.assertRaisesRegex(core.ReceiptError,'overlapping photos'):
            app.approve(rid,{'verified':'yes'})


class HighResolutionBundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 8192 x 6144 is exactly the pixel count reported by the phone.
        out=io.BytesIO()
        with Image.new('L',(8192,6144),240) as im:
            exif=Image.Exif(); exif[274]=6
            im.save(out,'JPEG',exif=exif)
        cls.frame=out.getvalue()

    def test_large_frame_preserved_and_normalised(self):
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',Image.DecompressionBombWarning)
            self.assertEqual(bundles.read_pack(pack([self.frame])),[self.frame])
            with self.assertRaises(core.ReceiptError): core.image_bytes(self.frame)
            normal=core.image_bytes(self.frame,max_input_pixels=bundles.MAX_FRAME_PIXELS)
        self.assertNotEqual(normal,self.frame)
        with Image.open(io.BytesIO(normal)) as im:
            self.assertEqual(im.size,(3000,4000))
            self.assertLessEqual(im.width*im.height,core.MAX_SCAN_PIXELS)
            self.assertEqual(im.getexif().get(274,1),1)
        self.assertEqual(Image.MAX_IMAGE_PIXELS,45_000_000)

    def test_frame_limit_stays_enforced(self):
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',Image.DecompressionBombWarning)
            with patch.object(bundles,'MAX_FRAME_PIXELS',50_000_000):
                with self.assertRaisesRegex(ValueError,'pixel dimensions'):
                    bundles.read_pack(pack([self.frame]))
            with self.assertRaises(core.ReceiptError):
                core.image_bytes(self.frame,max_input_pixels=50_000_000)
            # A JPEG header claiming 8192 x 8192 (>64MP) must be rejected
            # before decoding, even if its compressed bytes are very small.
            large_header=self.frame.replace(b'\xff\xc0\x00\x0b\x08\x18\x00\x20\x00',b'\xff\xc0\x00\x0b\x08\x20\x00\x20\x00',1)
            self.assertNotEqual(large_header,self.frame)
            with self.assertRaisesRegex(ValueError,'pixel dimensions'):
                bundles.read_pack(pack([large_header]))
            with self.assertRaises(core.ReceiptError):
                core.image_bytes(large_header,max_input_pixels=100_000_000)

    def test_ingest_and_worker_preserve_original(self):
        # Reuse the isolated temporary database fixture.
        state=test_receipts.StateTests()
        state.setUp()
        try:
            raw=pack([self.frame])
            with warnings.catch_warnings():
                warnings.simplefilter('ignore',Image.DecompressionBombWarning)
                rid=app.ingest(raw,'high-res.receiptpack')
                row=app.get(rid)
                self.assertEqual(row['status'],'queued')
                self.assertEqual((app.ARCH/(row['digest']+'.original')).read_bytes(),raw)
                with patch.object(app,'catalog',return_value=test_receipts.CAT),patch.object(app,'extract',return_value=({'items':[]},'ocr')) as extract:
                    app.process_one()
                    frames=extract.call_args.kwargs['frames']
                    with Image.open(io.BytesIO(frames[0])) as im: self.assertEqual(im.size,(3000,4000))
                self.assertEqual(app.get(rid)['status'],'review')
                client=TestClient(app.app,base_url='http://localhost:3080')
                self.assertEqual(client.get(f'/receipt/{rid}/frame/1').content,self.frame)
        finally: state.tearDown()

    def test_invalid_bundle_logged_once(self):
        state=test_receipts.StateTests(); state.setUp()
        try:
            inbox=app.STATE/'inbox'; inbox.mkdir(); path=inbox/'invalid.receiptpack';path.write_bytes(b'bad zip');os.utime(path,(time.time()-10,time.time()-10))
            with patch.object(app,'INBOX',inbox),patch.object(app,'SEEN_FILES',{}),patch('builtins.print') as log:
                app.scan();app.scan()
                self.assertEqual(log.call_count,1)
                self.assertIn('Inbox rejected',log.call_args.args[0])
                self.assertIn('Invalid receipt bundle',log.call_args.args[0])
        finally: state.tearDown()
