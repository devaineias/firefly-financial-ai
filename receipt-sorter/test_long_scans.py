import io,json,unittest
from unittest.mock import Mock,patch
from PIL import Image,ImageDraw
import core

def picture(w,h,fmt='JPEG',orientation=None):
    im=Image.new('RGB',(w,h),'white');d=ImageDraw.Draw(im)
    for y in range(20,h-20,55): d.rectangle((15,y,w-15,y+9),fill='black')
    out=io.BytesIO(); kwargs={}
    if orientation is not None:
        exif=Image.Exif();exif[274]=orientation;kwargs['exif']=exif
    im.save(out,fmt,**kwargs);return out.getvalue()

class LongScans(unittest.TestCase):
    def test_jpeg_unchanged(self):
        j=picture(1200,9000);self.assertEqual(j,core.image_bytes(j))
    def test_bounds_and_orientation(self):
        j=picture(900,600,orientation=6)
        with Image.open(io.BytesIO(core.image_bytes(j))) as im:self.assertEqual(im.size,(600,900))
        j=picture(1500,12000)
        with Image.open(io.BytesIO(core.image_bytes(j))) as im:self.assertLessEqual(im.width*im.height,core.MAX_SCAN_PIXELS)
    def test_short_single_image(self):
        j=picture(800,1900);self.assertEqual(core.vision_images(j),([j],False))
    def test_ordered_nonoverlapping_full_coverage(self):
        j=picture(900,9000);tiles,warn=core.vision_images(j)
        sizes=[Image.open(io.BytesIO(t)).size for t in tiles]
        self.assertEqual(len(tiles),4);self.assertEqual(sum(h for w,h in sizes),9000)
        self.assertTrue(all(w==900 for w,h in sizes));self.assertFalse(warn)
    def test_single_model_call_and_review_warning(self):
        response=Mock();response.json.return_value={'message':{'content':json.dumps({'payment':'cash','items':[]})}}
        j=picture(900,5400)
        with patch.object(core,'receipt_ocr',return_value=('','',False,set())),patch.object(core.requests,'post',return_value=response) as post:
            result,_=core.extract(j,{'categories':[]})
        payload=post.call_args.kwargs['json'];self.assertEqual(post.call_count,1)
        self.assertEqual(len(payload['messages'][1]['images']),3);self.assertEqual(payload['keep_alive'],0 if core.os.getenv('RECEIPT_KEEP_ALIVE')=='0' else core.os.getenv('RECEIPT_KEEP_ALIVE','2m'))
        self.assertIn('ONE receipt',payload['messages'][0]['content']);self.assertTrue(any('Long receipt' in x for x in result['uncertainties']))
    def test_immediate_model_unload_override(self):
        response=Mock();response.json.return_value={'message':{'content':json.dumps({'payment':'cash','items':[]})}}
        with patch.dict(core.os.environ,{'RECEIPT_KEEP_ALIVE':'0'}),patch.object(core,'receipt_ocr',return_value=('','',False,set())),patch.object(core.requests,'post',return_value=response) as post:
            core.extract(picture(800,1000),{'categories':[]})
        self.assertEqual(post.call_args.kwargs['json']['keep_alive'],0)

    def test_no_blank_seam_warns(self):
        im=Image.new('RGB',(400,4000),'white');d=ImageDraw.Draw(im);d.rectangle((75,0,180,3999),fill='black');b=io.BytesIO();im.save(b,'JPEG')
        self.assertTrue(core.vision_images(b.getvalue())[1])

if __name__=='__main__':unittest.main()
