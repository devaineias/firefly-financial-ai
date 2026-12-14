"""Bounded, ordered multi-photo capture format. No archive member is extracted to disk."""
import io
import zipfile
from PIL import Image, ImageDraw

MAX_PACK_BYTES = 64 * 1024 * 1024
MAX_FRAME_BYTES = 20 * 1024 * 1024
MAX_FRAME_TOTAL = 60 * 1024 * 1024
MAX_FRAMES = 6
MAX_FRAME_PIXELS = 64_000_000


def read_pack(raw):
    if len(raw) > MAX_PACK_BYTES:
        raise ValueError('Receipt bundle exceeds 64 MiB.')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries = z.infolist()
            if not 1 <= len(entries) <= MAX_FRAMES:
                raise ValueError('Expected 1–6 receipt photos.')
            expected = [f'frame-{i:02d}.jpg' for i in range(1, len(entries)+1)]
            if [x.filename for x in entries] != expected:
                raise ValueError('Invalid or unordered receipt bundle entries.')
            if any(not 2 <= x.file_size <= MAX_FRAME_BYTES or x.flag_bits & 1 or
                   x.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for x in entries):
                raise ValueError('Invalid or oversized receipt frame.')
            if sum(x.file_size for x in entries) > MAX_FRAME_TOTAL:
                raise ValueError('Uncompressed receipt bundle too large.')
            frames=[]
            for x in entries:
                with z.open(x) as f:
                    frame=f.read(MAX_FRAME_BYTES+1)
                if len(frame)!=x.file_size or not frame.startswith(b'\xff\xd8'):
                    raise ValueError('Invalid JPEG frame.')
                with Image.open(io.BytesIO(frame)) as image:
                    if image.format!='JPEG' or image.width*image.height>MAX_FRAME_PIXELS:
                        raise ValueError('Invalid frame format or pixel dimensions.')
                    image.verify()
                frames.append(frame)
            return frames
    except (zipfile.BadZipFile, RuntimeError, OSError, Image.DecompressionBombError) as e:
        raise ValueError('Invalid receipt bundle.') from e


def contact_sheet(frames):
    """Evidence overview only, not a reconstruction. Each frame stays separate."""
    width=1000
    blocks=[]
    for frame in frames:
        with Image.open(io.BytesIO(frame)) as im:
            im.thumbnail((width, 1600), Image.Resampling.LANCZOS)
            blocks.append(im.convert('RGB'))
    height=48+sum(im.height+38 for im in blocks)
    sheet=Image.new('RGB',(width,height),'#e2e8f0'); draw=ImageDraw.Draw(sheet)
    draw.text((12,15),'RECEIPT PHOTO SET - overlapping photos, NOT a stitched receipt',fill='black')
    y=48
    for i,im in enumerate(blocks,1):
        draw.text((12,y+7),f'PHOTO {i}/{len(blocks)} - check original for small text',fill='black')
        y+=30; sheet.paste(im,((width-im.width)//2,y)); y+=im.height+8
    out=io.BytesIO(); sheet.save(out,'JPEG',quality=93)
    if out.tell()>MAX_FRAME_BYTES: raise ValueError('Receipt preview exceeds image limit.')
    return out.getvalue()
