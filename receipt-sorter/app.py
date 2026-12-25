import asyncio, hashlib, json, os, secrets, sqlite3, threading, time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse
from fastapi.templating import Jinja2Templates
from core import *
import product_memory as memory
import payment_memory as payments
import receipt_bundle as bundles
import product_history as history

STATE=Path(os.getenv('RECEIPT_STATE','/data')); INBOX=Path(os.getenv('RECEIPT_INBOX','/inbox'))
ARCH=STATE/'archive'; DB=STATE/'receipts.sqlite3'; LOCK=threading.RLock()
T=Jinja2Templates(directory=str(Path(__file__).parent/'templates'))
CSRF=secrets.token_urlsafe(32)
# Only localhost hosts accepted by default. For remote review, use an SSH local port tunnel.
HOSTS={'localhost:3080','127.0.0.1:3080','localhost','127.0.0.1'}

@contextmanager
def db():
    con=sqlite3.connect(DB,timeout=30); con.row_factory=sqlite3.Row
    con.create_function('receipt_key',1,normalize,deterministic=True)
    try:
        yield con; con.commit()
    finally: con.close()

def init():
    STATE.mkdir(parents=True,exist_ok=True); ARCH.mkdir(exist_ok=True)
    with db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS receipts (id INTEGER PRIMARY KEY, digest TEXT UNIQUE NOT NULL, filename TEXT NOT NULL, status TEXT NOT NULL, extracted TEXT NOT NULL DEFAULT '{}', ocr TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '', group_id TEXT, journal_id TEXT, attachment_id TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)''')
        # Additive migration; preserve all existing extractions and import IDs.
        columns = {row['name'] for row in c.execute('PRAGMA table_info(receipts)')}
        for name in ('draft', 'skipped_from'):
            if name not in columns:
                c.execute(f"ALTER TABLE receipts ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
        memory.init(c)
        payments.init(c)
        history.init(c)
        c.execute("UPDATE receipts SET status='failed',error='Extraction interrupted; retry.' WHERE status='processing'")
        c.execute("UPDATE receipts SET status='uncertain',error='Import interrupted; check Firefly before any further action.' WHERE status='importing'")

def get(rid):
    with db() as c: r=c.execute('SELECT * FROM receipts WHERE id=?',(rid,)).fetchone()
    if not r: raise HTTPException(404,'Receipt not found')
    return dict(r)

def update(rid,**kw):
    if not set(kw)<= {'status','extracted','ocr','error','group_id','journal_id','attachment_id','draft','skipped_from'}: raise ValueError('bad update')
    with db() as c: c.execute('UPDATE receipts SET '+','.join(k+'=?' for k in kw)+' WHERE id=?',(*kw.values(),rid))

def ingest(raw,filename):
    is_pack=Path(filename).suffix.lower()=='.receiptpack'
    if len(raw)>(bundles.MAX_PACK_BYTES if is_pack else MAX_BYTES): raise ReceiptError('Image or receipt bundle too large.')
    digest=hashlib.sha256(raw).hexdigest()
    with LOCK:
        with db() as c:
            old=c.execute('SELECT id FROM receipts WHERE digest=?',(digest,)).fetchone()
            if old: return old['id']
        if is_pack:
            frames=[image_bytes(frame,max_input_pixels=bundles.MAX_FRAME_PIXELS) for frame in bundles.read_pack(raw)]
            jpeg=bundles.contact_sheet(frames)
        else:
            jpeg=image_bytes(raw)
        (ARCH/(digest+'.original')).write_bytes(raw)
        (ARCH/(digest+'.jpg')).write_bytes(jpeg)
        with db() as c:
            rid=c.execute('INSERT INTO receipts(digest,filename,status) VALUES(?,?,?)',(digest,Path(filename).name[:200],'queued')).lastrowid
        return rid

SEEN_FILES={}

def scan():
    # Syncthing writes temporary files and atomically renames them. Ignore hidden files,
    # symlinks, and files that have changed in the previous 5 seconds.
    if not INBOX.exists(): return
    for p in INBOX.rglob('*'):
        signature=None
        try:
            if p.is_symlink() or any(q.startswith('.') for q in p.relative_to(INBOX).parts) or p.suffix.lower() not in {'.jpg','.jpeg','.png','.webp','.receiptpack'} or not p.is_file(): continue
            st=p.stat()
            if st.st_size>(bundles.MAX_PACK_BYTES if p.suffix.lower()=='.receiptpack' else MAX_BYTES) or time.time()-st.st_mtime<5: continue
            signature=(st.st_size,st.st_mtime_ns)
            if SEEN_FILES.get(p)==signature: continue
            raw=p.read_bytes()
            if p.stat().st_mtime_ns!=st.st_mtime_ns or len(raw)!=st.st_size: continue
            ingest(raw,p.name)
            SEEN_FILES[p]=signature
        except (ValueError,Image.UnidentifiedImageError,Image.DecompressionBombError) as e:
            # Report invalid input once per unchanged file; a changed file or
            # service restart is eligible for another attempt. Never log image data.
            print(f'Inbox rejected {p.name!r}: {type(e).__name__}: {str(e)[:200]}',flush=True)
            if signature is not None: SEEN_FILES[p]=signature
        except OSError: continue

def process_one():
    with LOCK:
        with db() as c:
            r=c.execute("SELECT * FROM receipts WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
            if not r: return
            c.execute("UPDATE receipts SET status='processing' WHERE id=?",(r['id'],))
    try:
        jpeg=(ARCH/(r['digest']+'.jpg')).read_bytes()
        if Path(r['filename']).suffix.lower()=='.receiptpack':
            frames=[image_bytes(frame,max_input_pixels=bundles.MAX_FRAME_PIXELS) for frame in bundles.read_pack((ARCH/(r['digest']+'.original')).read_bytes())]
            result,ocr=extract(jpeg,catalog(),frames=frames)
        else:
            result,ocr=extract(jpeg,catalog())
        update(r['id'],status='review',extracted=json.dumps(result,ensure_ascii=False),ocr=ocr,error='')
    except Exception as e: update(r['id'],status='failed',error=f'{type(e).__name__}: {str(e)[:300]}')

def worker(stop):
    while not stop.is_set():
        try: scan(); process_one()
        except Exception as e: print('Worker error:',type(e).__name__,flush=True)
        stop.wait(5)

@asynccontextmanager
async def lifespan(app):
    init(); stop=threading.Event(); thread=threading.Thread(target=worker,args=(stop,),daemon=True); thread.start()
    yield
    stop.set()
app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)

@app.middleware('http')
async def guard(request,call_next):
    if request.headers.get('host','') not in HOSTS: return HTMLResponse('Host not allowed',status_code=403)
    # Never allow cross-site writes; every POST also requires a random CSRF token.
    if request.method=='POST' and request.headers.get('sec-fetch-site')=='cross-site': return HTMLResponse('Cross-site request denied',status_code=403)
    r=await call_next(request); r.headers['Cache-Control']='no-store'; r.headers['X-Content-Type-Options']='nosniff'; r.headers['X-Frame-Options']='DENY'; r.headers['Referrer-Policy']='no-referrer'; r.headers['Content-Security-Policy']="default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self'; script-src 'none'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"; return r

def redirect(path='/'): return RedirectResponse(path,status_code=303)
def render(request,name,**kwargs): return T.TemplateResponse(request=request,name=name,context={'csrf':CSRF,**kwargs})
async def form(request):
    f=await request.form(max_files=2,max_fields=2500)
    if not secrets.compare_digest(str(f.get('csrf','')),CSRF): raise HTTPException(403,'Invalid form token; reload the page.')
    return f

@app.get('/health')
def health():
    from fastapi.responses import JSONResponse
    try:
        # A liveness/readiness probe must not create or modify receipt state.
        from contextlib import closing
        with closing(sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as c:
            c.execute('SELECT id FROM receipts LIMIT 1').fetchone()
    except sqlite3.Error:
        return JSONResponse({'status':'unavailable'},status_code=503)
    return {'status':'ok'}


@app.get('/')
def home(request:Request):
    with db() as c: rows=[dict(r) for r in c.execute('SELECT id,filename,status,error,group_id,created FROM receipts ORDER BY id DESC')]
    return render(request,'index.html',rows=rows)

@app.get('/products')
def products(request:Request):
    with db() as c:
        entries=[dict(row) for row in c.execute('SELECT * FROM product_memory ORDER BY merchant_key,raw_key')]
        barcode_entries=[dict(row) for row in c.execute('SELECT * FROM barcode_memory ORDER BY scope,barcode')]
    error=''; categories=[]
    try: categories=catalog()['categories']
    except Exception as e: error=str(e)[:300]
    return render(request,'products.html',entries=entries,barcode_entries=barcode_entries,categories=categories,error=error)

@app.post('/products/save')
async def save_product(request:Request):
    f=await form(request)
    def run():
        cat=catalog()
        value=memory.entry(f.get('merchant'),f.get('raw_label'),f.get('product_name'),f.get('category_id'),cat)
        with LOCK,db() as c: memory.save(c,[value])
    try: await asyncio.to_thread(run)
    except (ReceiptError,sqlite3.Error) as e: raise HTTPException(400,str(e)[:300])
    return redirect('/products')

@app.post('/products/delete')
async def delete_product(request:Request):
    f=await form(request)
    def run():
        with LOCK,db() as c:
            c.execute('DELETE FROM product_memory WHERE merchant_key=? AND raw_key=?',(memory.key(f.get('merchant')),memory.key(f.get('raw_label'))))
    await asyncio.to_thread(run)
    return redirect('/products')

@app.post('/products/barcode/save')
async def save_barcode(request:Request):
    f=await form(request)
    def run():
        entry=history.mapping(f.get('merchant'),f.get('barcode'),f.get('product_name'),f.get('category_id'),catalog(),f.get('share')=='yes')
        with LOCK,db() as c: history.save_mapping(c,entry,replace=True)
    try: await asyncio.to_thread(run)
    except (ReceiptError,sqlite3.Error) as e: raise HTTPException(400,str(e)[:300])
    return redirect('/products')

@app.post('/products/barcode/delete')
async def delete_barcode(request:Request):
    f=await form(request)
    def run():
        with LOCK,db() as c:
            c.execute('DELETE FROM barcode_memory WHERE scope=? AND barcode=?',(f.get('scope'),f.get('barcode')))
    await asyncio.to_thread(run)
    return redirect('/products')

@app.get('/history')
def purchase_history(request:Request,barcode:str='',merchant:str='',start:str='',end:str='',page:int=1,download:bool=False):
    from fastapi.responses import JSONResponse
    if not 1<=page<=100000: raise HTTPException(400,'Invalid page.')
    try:
        with db() as c: result=history.query(c,barcode,merchant,start,end,page)
    except ReceiptError as e: raise HTTPException(400,str(e))
    filters=dict(barcode=barcode,merchant=merchant,start=start,end=end)
    if download:
        return JSONResponse({**result,'filters':filters,'scope':'New reconciled receipt imports only; not a live Firefly ledger.','currency':'EUR'},headers={'Content-Disposition':f'attachment; filename="purchase-history-{page}.json"'})
    from urllib.parse import urlencode
    return render(request,'history.html',result=result,filters=filters,query=urlencode(filters))

@app.get('/payments')
def payment_accounts(request:Request):
    with db() as c:
        entries=[dict(row) for row in c.execute('SELECT * FROM payment_memory ORDER BY payment_key,account_id')]
    error=''; assets=[]
    try: assets=payments.eligible_assets(catalog())
    except Exception as e: error=str(e)[:300]
    return render(request,'payments.html',entries=entries,assets=assets,error=error)

@app.post('/payments/save')
async def save_payment(request:Request):
    f=await form(request)
    def run():
        cat=catalog()
        kind=f.get('kind')
        if kind=='cash': payment_key='cash'
        elif kind=='card' and f.get('last4')!='cash': payment_key=f.get('last4')
        else: raise ReceiptError('Choose a valid payment mapping type.')
        with LOCK,db() as c: payments.save(c,payment_key,f.get('account_id'),cat)
    try: await asyncio.to_thread(run)
    except (ReceiptError,sqlite3.Error) as e: raise HTTPException(400,str(e)[:300])
    return redirect('/payments')

@app.post('/payments/delete')
async def delete_payment(request:Request):
    f=await form(request)
    def run():
        with LOCK,db() as c: payments.forget(c,f.get('payment_key'),f.get('account_id'))
    try:
        await asyncio.to_thread(run)
    except (ReceiptError,sqlite3.Error) as e: raise HTTPException(400,str(e)[:300])
    return redirect('/payments')

@app.post('/upload')
async def upload(request:Request):
    f=await form(request); image=f.get('image')
    if not hasattr(image,'read'): raise HTTPException(400,'Choose an image.')
    raw=await image.read((bundles.MAX_PACK_BYTES if Path(image.filename or '').suffix.lower()=='.receiptpack' else MAX_BYTES)+1)
    try: rid=await asyncio.to_thread(ingest,raw,image.filename or 'receipt.jpg')
    except Exception as e: raise HTTPException(400,str(e)[:200])
    return redirect(f'/receipt/{rid}')

@app.get('/receipt/{rid}/image')
def photo(rid:int):
    r=get(rid); return FileResponse(ARCH/(r['digest']+'.jpg'),media_type='image/jpeg')

@app.get('/receipt/{rid}/frame/{index}')
def receipt_frame(rid:int,index:int):
    r=get(rid)
    if Path(r['filename']).suffix.lower()!='.receiptpack': raise HTTPException(404,'Not a photo set')
    frames=bundles.read_pack((ARCH/(r['digest']+'.original')).read_bytes())
    if not 1<=index<=len(frames): raise HTTPException(404,'Photo not found')
    from fastapi.responses import Response
    return Response(content=frames[index-1],media_type='image/jpeg')

@app.get('/receipt/{rid}')
def review(request:Request,rid:int):
    r=get(rid); x=json.loads(r['extracted']); cat=None; matches=[]; err=''
    draft=json.loads(r['draft']) if r['draft'] and r['status'] in {'review','failed'} else None
    # Upgrade pending review suggestions without changing stored extraction or Firefly.
    if r['status']=='review': reconcile_printed_discounts(x)
    if r['status'] in {'review','failed'}:
        try: cat=catalog()
        except Exception as e: err=str(e)[:300]
        values=draft if draft is not None else x
        if cat and values.get('date') and values.get('total'):
            try: matches=candidates(values['date'],values['total'],values.get('currency') or 'EUR')
            except Exception as e: err=str(e)[:300]
    cat=cat or {'categories':[],'budgets':[],'assets':[],'merchants':[]}
    def suggest(name):
        c=unique_named(cat['categories'],name)
        return {'category':c['id'] if c else '', 'budget':budget_for(c['name'],cat) if c else ''}
    if r['status'] in {'review','failed'} and cat['categories']:
        with db() as c:
            memory.lookup(c,x,cat)
            history.annotate(x,r['ocr'])
            history.lookup(c,x,cat)
    payment_suggestion={'source':'','message':'Extraction unavailable; choose the account manually.'}
    if r['status']=='review':
        with db() as c: payment_suggestion=payments.suggest(c,x,cat)
    whole=suggest(x.get('category','')); lines=[]
    for i in x.get('items',[])[:150]: lines.append({**i,**suggest(i.get('category',''))})
    merchant=(unique_named(cat['merchants'],x.get('merchant','')) or {}).get('id','')
    fingerprint=[]
    if x.get('receipt_number') and x.get('date') and x.get('merchant'):
        with db() as c:
            for old in c.execute('SELECT id,extracted,status FROM receipts WHERE id!=?',(rid,)):
                z=json.loads(old['extracted'])
                if all(normalize(z.get(k,''))==normalize(x[k]) for k in ('receipt_number','date','merchant')): fingerprint.append(old['id'])
    suggested_description=purchase_description(lines,cat,whole['category'])
    price_summary=item_price_summary(lines,x.get('total'))
    item_note=receipt_item_notes(lines) if price_summary['matches'] else 'Item notes unavailable until net amounts reconcile.'
    frame_count=len(bundles.read_pack((ARCH/(r['digest']+'.original')).read_bytes())) if Path(r['filename']).suffix.lower()=='.receiptpack' else 0
    # Overlay editable values only, retaining the original OCR and evidence.
    n_extra=extra_review_rows(json.loads(r['extracted']))
    if draft is not None:
        for i in range(len(lines)+n_extra):
            if i>=len(lines): lines.append({})
            line=lines[i]
            for field, attr in ROW_FIELDS.items():
                values=draft.get(field,[])
                if i<len(values): line[attr]=values[i]
        n_extra=0
    return render(request,'review.html',draft=draft,frame_count=frame_count,r=r,x=x,cat=cat,whole=whole,lines=lines,merchant=merchant,matches=matches,err=err,fingerprint=fingerprint,item_note=item_note,suggested_description=suggested_description,payment_suggestion=payment_suggestion,price_summary=price_summary,extra_rows=n_extra)

def transition(rid, allowed, **changes):
    with LOCK:
        r=get(rid)
        if r['status'] not in allowed:
            raise HTTPException(409,'Receipt state changed; reload before taking action.')
        update(rid,**changes)


@app.post('/receipt/{rid}/retry')
async def retry(request:Request,rid:int):
    await form(request)
    await asyncio.to_thread(transition,rid,{'failed','review'},status='queued',error='',draft='')
    return redirect(f'/receipt/{rid}')


@app.post('/receipt/{rid}/skip')
async def skip(request:Request,rid:int):
    f=await form(request)
    if f.get('confirm_skip')!='yes': raise HTTPException(400,'Confirm you want to skip this receipt.')
    def run():
        with LOCK:
            r=get(rid)
            transition(rid,{'failed','review'},status='skipped',skipped_from=r['status'])
    await asyncio.to_thread(run)
    return redirect()


@app.post('/receipt/{rid}/restore')
async def restore(request:Request,rid:int):
    await form(request)
    def run():
        with LOCK:
            r=get(rid)
            previous=r['skipped_from']
            # Old skipped records predate this column; extracted data remains intact.
            if previous not in {'failed','review'}:
                previous='review' if json.loads(r['extracted']) else 'failed'
            transition(rid,{'skipped'},status=previous,skipped_from='')
    await asyncio.to_thread(run)
    return redirect(f'/receipt/{rid}')


@app.post('/receipt/{rid}/recover')
async def recover(request:Request,rid:int):
    f=await form(request)
    if f.get('confirmed_absent')!='yes':
        raise HTTPException(400,'First check Firefly for the receipt SHA256 and all possible matching transactions.')
    def run():
        with LOCK:
            r=get(rid)
            if r['group_id'] or r['journal_id'] or r['attachment_id']:
                raise HTTPException(409,'This receipt has a confirmed Firefly reference; do not reimport.')
            transition(rid,{'uncertain'},status='review',error='Manually released after checking Firefly. Verify the corrected form and duplicate checks again.')
    await asyncio.to_thread(run)
    return redirect(f'/receipt/{rid}')


def finish_attachment(rid):
    r=get(rid)
    if not r['journal_id']: raise ReceiptError('No confirmed journal ID; inspect Firefly first.')
    if not r['attachment_id']:
        # Persist an uncertain state before creating attachment metadata; never auto-retry a POST.
        update(rid,status='attachment_uncertain')
        try:
            aid=attach(r['journal_id'],'receipt-'+r['digest'][:16]+'.jpg')
        except FireflyHTTPError as e:
            if e.rejected: update(rid,status='attachment_pending')
            raise
        update(rid,attachment_id=aid,status='attachment_pending')
    r=get(rid)
    upload_attachment(r['attachment_id'],(ARCH/(r['digest']+'.jpg')).read_bytes())
    update(rid,status='imported',error='')

def extra_review_rows(extracted):
    # More correction space for missing-item cases; keep the form and approval
    # parser in sync using the stored extraction, not user-supplied row counts.
    if extracted.get('ocr_verification') and not item_price_summary(extracted.get('items',[]),extracted.get('total'))['matches']:
        return 12
    return 3

def review_rows(f,extracted):
    fields=[f.getlist(k) for k in ('line_desc','line_amount','line_category','line_budget')]
    discounts=f.getlist('line_discount')
    metadata_fields={k:f.getlist('line_'+k) for k in history.META_FIELDS}
    if not any(fields):
        if f.getlist('remember_row') or discounts or any(metadata_fields.values()): raise ReceiptError('Missing product rows; reload the receipt.')
        return []
    expected=len(extracted.get('items',[])[:150])+extra_review_rows(extracted)
    if any(len(field)!=expected for field in fields) or (discounts and len(discounts)!=expected) or any(v and len(v)!=expected for v in metadata_fields.values()):
        raise ReceiptError('Product rows changed; reload the receipt before approving.')
    rows=[dict(zip(('description','amount','category','budget'),v)) for v in zip(*fields,strict=True)]
    for row, discount in zip(rows, discounts or ['']*expected, strict=True):
        row['line_discount']=discount
    for i,row in enumerate(rows):
        row.update({k:v[i] if v else '' for k,v in metadata_fields.items()})
    return rows


def verified_note_items(rows, extracted, confirmed_metadata=False):
    items=extracted.get('items',[])[:150]
    reviewed=[]
    for index,row in enumerate(rows):
        raw_discount=str(row.get('line_discount') or '').strip()
        if not str(row['description']).strip() and not str(row['amount']).strip():
            if raw_discount and money(raw_discount)!=0:
                raise ReceiptError('A linked discount needs an item and net amount.')
            continue
        net=money(row['amount'])
        discount=abs(money(raw_discount)) if raw_discount else Decimal(0)
        if discount and (net<0 or net+discount>1000000):
            raise ReceiptError('Invalid linked discount. Negative adjustment rows must not also have linked discounts.')
        raw=items[index].get('raw_description','') if index<len(items) else ''
        clean={**row,'raw_description':raw,'line_discount':amount(discount) if raw_discount else '', 'row_index':index}
        clean.update(history.metadata(clean,confirmed_metadata))
        reviewed.append(clean)
    return reviewed


# Only known review fields are persisted. Never store CSRF tokens, credentials,
# or positive confirmation of the original receipt/duplicate checks.
DRAFT_FIELDS = ('merchant','destination','date','total','currency','source','category','budget',
                'description','split','verified_product_metadata','share_barcodes',
                'omit_unreconciled_items','note','existing','attach')
ROW_FIELDS = {'line_desc':'description','line_amount':'amount','line_category':'category',
              'line_budget':'budget','line_discount':'line_discount',
              **{'line_'+k:k for k in history.META_FIELDS}}


def save_draft(rid, f, extracted):
    draft={k:str(f.get(k,'')) for k in DRAFT_FIELDS}
    for k in (*ROW_FIELDS,'remember_row'):
        draft[k]=[str(v) for v in (f.getlist(k) if hasattr(f,'getlist') else [])]
    expected=len(extracted.get('items',[])[:150])+extra_review_rows(extracted)
    if any(len(draft[k])>expected for k in (*ROW_FIELDS,'remember_row')):
        raise ReceiptError('Too many submitted rows; reload the receipt.')
    encoded=json.dumps(draft,ensure_ascii=False)
    if len(encoded.encode('utf-8'))>1024*1024:
        raise ReceiptError('Review draft too large.')
    update(rid,draft=encoded)


def approve(rid,f):
    with LOCK:
        r=get(rid)
        if r['status'] not in {'review','failed'}: raise ReceiptError('Receipt is not awaiting approval.')
        extracted=json.loads(r['extracted'])
        save_draft(rid,f,extracted)
        if f.get('verified')!='yes': raise ReceiptError('Confirm you checked the original receipt.')
        if Path(r['filename']).suffix.lower()=='.receiptpack' and f.get('verified_frames')!='yes': raise ReceiptError('Verify all overlapping photos and check for duplicated or missing rows before approval.')
        cat=catalog(); total=money(f['total']); day=validated_date(f['date']); currency=f.get('currency','')
        if currency!='EUR' or total<=0: raise ReceiptError('Enter a positive EUR total.')
        found=candidates(str(day),total,currency) # all source accounts; detect bank-import matches
        existing=f.get('existing','')
        if existing:
            if f.getlist('remember_row'): raise ReceiptError('Attachment-only mode does not save product corrections. Uncheck Remember or use the Product dictionary page.')
            match=next((v for v in found if v['journal']==existing),None)
            if not match: raise ReceiptError('Existing transaction no longer matches amount/date. Reload and verify.')
            if match['receipt_marked']: raise ReceiptError('Existing transaction already marked receipt-imported; inspect Firefly manually.')
            with db() as c:
                if c.execute('SELECT id FROM receipts WHERE id!=? AND group_id=?',(rid,match['group'])).fetchone():
                    raise ReceiptError('Another receipt already references this transaction in the local queue. Inspect Firefly manually.')
            update(rid,group_id=match['group'],journal_id=match['journal'],status='attachment_pending',error='',draft='')
            finish_attachment(rid); return
        if f.get('no_duplicate')!='yes': raise ReceiptError('Confirm you checked for existing transactions and duplicate scans.')
        if found and f.get('override_duplicate')!='yes': raise ReceiptError('Possible existing transaction found. Attach it or explicitly confirm this is a separate purchase.')
        rows=review_rows(f,extracted)
        entries=memory.approved_entries(f,extracted,cat,rows)
        split=f.get('split')=='yes'
        lines=[row for row in rows if str(row['amount']).strip() or str(row['description']).strip()] if split else [{'description':'Receipt','amount':f['total'],'category':f.get('category',''),'budget':f.get('budget','')}]
        approved_form=dict(f)
        reviewed=None
        barcode_entries=[]
        populated=[row for row in rows if str(row['amount']).strip() or str(row['description']).strip()]
        if populated and not item_price_summary(populated,f['total'])['matches']:
            if f.get('split')=='yes':
                raise ReceiptError('Line amounts must add up exactly to the receipt total. Correct item amounts before importing splits.')
            if f.get('omit_unreconciled_items')!='yes':
                raise ReceiptError('Item amounts do not reconcile. Correct them or explicitly import only the receipt total without itemised notes.')
            if f.getlist('remember_row'):
                raise ReceiptError('Uncheck Remember when importing without reconciled itemised notes.')
            approved_form['note']=('Itemised amounts not reconciled; imported verified receipt total only.\n'+str(f.get('note','')))[:3000]
        elif populated:
            reviewed=history.prepare_rows(verified_note_items(rows,extracted,f.get('verified_product_metadata')=='yes'),cat,f)
            with db() as c: barcode_entries=history.learn_entries(c,f,reviewed,cat)
            if split: lines=reviewed
        body=payload(approved_form,cat,r['digest'],lines,reviewed_items=reviewed,extra_note=f.get('note',''))
        update(rid,status='importing',error='')
        try:
            result=api('POST','transactions',json=body)
            g=result['data']; j=g['attributes']['transactions'][0]['transaction_journal_id']
            if not all(str(value).isascii() and str(value).isdigit() and int(value)>0 for value in (g['id'],j)):
                raise ReceiptError('Missing valid Firefly transaction IDs.')
        except FireflyHTTPError as e:
            if e.rejected:
                update(rid,status='review',error=str(e)+' No transaction confirmed; correct the issue and review again.')
            else:
                update(rid,status='uncertain',error='Transaction POST not confirmed. '+str(e))
            return
        except Exception as e:
            update(rid,status='uncertain',error='Transaction POST not confirmed ('+type(e).__name__+'). Inspect Firefly before any manual retry.')
            return
        update(rid,group_id=str(g['id']),journal_id=str(j),status='attachment_pending' if f.get('attach')=='yes' else 'imported',draft='')
        if entries or reviewed:
            try:
                with db() as c:
                    if entries: memory.save(c,entries)
                    for entry in barcode_entries: history.save_mapping(c,entry)
                    if reviewed: history.save_history(c,rid,g['id'],f,reviewed)
            except (sqlite3.Error,ReceiptError) as e:
                # The Firefly write already succeeded. Never retry it for a dictionary failure.
                if f.get('attach')=='yes': finish_attachment(rid)
                update(rid,error='Transaction imported; product dictionary save failed or purchase history could not be saved. Do not retry the Firefly import.')
                return
        if f.get('attach')=='yes': finish_attachment(rid)

@app.post('/receipt/{rid}/approve')
async def approve_route(request:Request,rid:int):
    f=await form(request)
    def run():
        with LOCK:
            if get(rid)['status'] not in {'review','failed'}:
                raise HTTPException(409,'Receipt is not awaiting approval.')
            try: approve(rid,f)
            except Exception as e:
                update(rid,error=str(e)[:300] if isinstance(e,ReceiptError) else 'Approval failed ('+type(e).__name__+'). Review the receipt state.')
    await asyncio.to_thread(run)
    return redirect(f'/receipt/{rid}')

@app.post('/receipt/{rid}/attachment')
async def retry_attachment(request:Request,rid:int):
    await form(request)
    def run():
        with LOCK:
            if get(rid)['status']!='attachment_pending': raise HTTPException(409,'Attachment creation is uncertain or already completed. Inspect Firefly.')
            try: finish_attachment(rid)
            except Exception as e: update(rid,error=str(e)[:300] if isinstance(e,ReceiptError) else 'Attachment failed ('+type(e).__name__+'). Inspect Firefly.')
    await asyncio.to_thread(run)
    return redirect(f'/receipt/{rid}')
