"""Loopback-only service. Images and uploaded workbooks are never written to disk."""
import json,secrets,threading,webbrowser
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from . import memory,history,packs,cloud,extract,review,vision,reference,money,pharmabytes,schemes,merge
from .master import Master, norm as master_norm
from .dates import parse_bill
from urllib.parse import urlsplit,parse_qs

ROOT=Path(__file__).resolve().parents[1]

AUTO_REQUIRED_FIELDS=('name','qty','rate','printed')

def auto_escalation_reason(doc,check_header=True):
    rows=doc.get('rows') or []
    if not rows:return 'No item rows were detected.'
    meta=doc.get('meta') or {}
    if check_header and not meta.get('company','').strip():
        return 'Could not identify the supplier.'
    if check_header and not meta.get('invoice','').strip():
        return 'Could not identify the invoice number.'
    fields=set(doc.get('fields') or ())
    for key in AUTO_REQUIRED_FIELDS:
        if key not in fields:return 'Could not identify the '+key.replace('_',' ')+' column.'
    for i,row in enumerate(rows,1):
        values=row.get('values') or {}
        confidence=row.get('confidence') or {}
        for key in AUTO_REQUIRED_FIELDS:
            if not values.get(key):return f'Line {i} is missing {key.replace("_"," ")}.'
            score=confidence.get(key)
            if isinstance(score,(int,float)) and score<70:
                return f'Line {i} has low OCR confidence for {key.replace("_"," ")}.'
        if schemes.fields(values):
            continue
        qty=money.number(values.get('qty',''))
        rate=money.number(values.get('rate',''))
        discount=money.number(values.get('discount','').strip().removesuffix('%') or '0')
        amount=money.number(values.get('printed',''))
        if qty is None or rate is None or discount is None or amount is None or discount>100:
            return f'Line {i} has invalid quantity, rate, discount or line amount.'
        if money.cash(qty*rate*(100-discount)/100)!=money.cash(amount):
            return f'Line {i} quantity, rate, discount and line amount do not agree.'
    count=(doc.get('details') or {}).get('photo_lines')
    if isinstance(count,int) and count!=len(rows):
        return f'The photo appears to have {count} item lines; local OCR found {len(rows)}.'
    return ''

def automatic_read(raw,turn=None,check_header=True):
    try:
        doc=extract.extract(raw,turn)
    except vision.ImageQualityError:
        raise
    except ValueError as local_error:
        if not cloud.configured():raise
        try:
            doc=cloud.extract(raw,turn)
        except ValueError as cloud_error:
            raise ValueError(f'Local OCR failed: {local_error} Automatic OpenAI fallback failed: {cloud_error}') from None
        doc['auto']={'route':'openai','reason':'Local OCR could not complete.',
                     'message':'Auto mode used paid OCR because local OCR could not complete.'}
        return doc

    reason=auto_escalation_reason(doc,check_header)
    if not reason:
        doc['auto']={'route':'local','reason':'Local OCR passed the automatic quality checks.'}
        return doc
    if not cloud.configured():
        doc['auto']={'route':'local','reason':reason,
                     'message':'Auto mode kept the local result; OpenAI is not configured for fallback. '+reason}
        return doc
    try:
        paid=cloud.extract(raw,turn)
    except ValueError as error:
        doc['auto']={'route':'local','reason':reason,
                     'message':'Automatic OpenAI fallback failed; showing the local result. '+str(error)}
        return doc
    paid['auto']={'route':'openai','reason':reason,
                  'message':'Auto mode used paid OCR: '+reason}
    return paid

def make_server(prefer_cloud=False):
    state={'master':Master.restore(),'pending':None}
    session=secrets.token_urlsafe(32)
    master_lock=threading.Lock()
    scan_lock=threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,status,content,mime='application/json'):
            body=content if isinstance(content,bytes) else json.dumps(content,allow_nan=False).encode()
            self.send_response(status)
            self.send_header('Content-Type',mime)
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Cache-Control','no-store')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def expiry_window(self):
            raw=self.headers.get('X-BillFlow-Expiry-Window','6')
            if not raw.isascii() or not raw.isdigit() or not 0<=int(raw)<=36:
                raise ValueError('Near-expiry warning window must be from 0 to 36 months.')
            return int(raw)
        def do_GET(self):
            files={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8')}
            if self.headers.get('Host')!=host or self.path not in files:return self.reply(404,{})
            name,mime=files[self.path]
            return self.reply(200,(ROOT/'frontend'/name).read_bytes().replace(b'SESSIONID',session.encode()),mime)
        def do_POST(self):
            if self.headers.get('Host')!=host or self.headers.get('Origin')!=origin or self.headers.get('X-BillFlow')!=session:
                return self.reply(403,{'error':'Refresh the local BillFlow page.'})
            try:
                path=urlsplit(self.path)
                route=path.path
                size=int(self.headers.get('Content-Length',0))
                limit=64 if route.startswith('/master.') else 48 if route=='/recheck' else 40 if route=='/read' else 16 if route=='/merge' else 8
                if not 0<=size<=limit*1024**2:return self.reply(413,{'error':f'Choose a file under {limit} MB.'})
                payload=self.rfile.read(size)
                if route.startswith('/memory/'):
                    return self.reply(200,memory.handle(route[8:],json.loads(payload)))
                if route=='/history/record':
                    data=json.loads(payload)
                    history.record_export(data.get('supplier'),data.get('invoice'),data.get('purchaseDate'))
                    return self.reply(200,{'recorded':True})
                if route in ('/pharmabytes','/convert-review'):
                    doc=pharmabytes.from_review(payload) if route=='/convert-review' else json.loads(payload)
                    if route=='/convert-review':
                        missing={}
                        for field,header,flag in (
                            ('bill_date','X-BillFlow-Date','needsBillDate'),
                            ('purchase_date','X-BillFlow-Purchase','needsPurchaseDate')
                        ):
                            if parse_bill(doc['details'].get(field)):continue
                            supplied=self.headers.get(header,'')
                            if not supplied:missing[flag]=True
                            elif not parse_bill(supplied):raise ValueError('Check the '+field.replace('_',' ')+'. Use DD-MM-YYYY.')
                            else:doc['details'][field]=supplied
                        if missing:
                            return self.reply(422,dict(missing,error='Confirm the missing dates for this conversion.'))
                    scheme_test=self.headers.get('X-BillFlow-Scheme-Test')=='confirm'
                    if schemes.requires_test(doc) and not scheme_test:
                        return self.reply(422,{'needsSchemeTest':True,'error':'Confirm scheme/free quantity test draft.'})
                    supplier_codes=self.headers.get('X-BillFlow-Supplier-Codes')=='true'
                    with master_lock:
                        result=pharmabytes.draft(doc,scheme_test,state['master'],supplier_codes,self.expiry_window())
                    if history.was_exported(doc['meta']['company'],doc['meta']['invoice'],
                                            doc['details'].get('purchase_date','')):
                        if self.headers.get('X-BillFlow-Duplicate')!='confirm':
                            return self.reply(422,{'needsDuplicateConfirmation':True,
                                'error':'This supplier invoice was already exported in this financial year. Confirm to export it again.'})
                    return self.reply(200,result)
                if route=='/reference':
                    return self.reply(200,reference.inspect(payload))
                if route=='/merge':
                    data=json.loads(payload)
                    try:
                        doc=merge.merge_pages(data.get('pages'),data.get('grand_total_page'))
                    except merge.GrandTotalPageRequired as exc:
                        return self.reply(422,{'needsGrandTotalPage':True,
                            'candidatePages':exc.pages,'error':str(exc)})
                    with master_lock:
                        doc.update(review.assess(doc,state['master'],self.expiry_window()))
                    return self.reply(200,doc)
                if route=='/recheck':
                    from . import cellscan
                    n=int(self.headers.get('X-Photo-Bytes','0'))
                    if not (0<n<=40*1024**2 and 0<len(payload)-n<=8*1024**2):
                        raise ValueError('Select a photo and its original review file.')
                    if not scan_lock.acquire(False):
                        raise ValueError('Another scan is running. Wait for it to finish.')
                    try:
                        doc=cellscan.recheck(payload[:n],payload[n:])
                        packs.apply(doc)
                        with master_lock:doc.update(review.assess(doc,state['master'],self.expiry_window()))
                        return self.reply(200,doc)
                    finally:scan_lock.release()
                if route in ('/read','/sample20','/sample40'):
                    if not scan_lock.acquire(False):return self.reply(409,{'error':'Another scan is running. Wait for it to finish.'})
                    try:
                        turn=parse_qs(path.query).get('turn',['auto'])[0]
                        if turn not in ('0','1','2','3','auto'):raise ValueError('Choose the rotation again.')
                        page_number=int(parse_qs(path.query).get('page',['1'])[0])
                        if not 1<=page_number<=merge.MAX_PAGES:
                            raise ValueError(f'Invoice page number must be from 1 to {merge.MAX_PAGES}.')
                        if route!='/read':
                            payload=(ROOT/'samples'/('sample-20-1.png' if route=='/sample20' else 'dense-40.png')).read_bytes()
                        engine=parse_qs(path.query).get('engine',['local'])[0]
                        if engine not in ('local','openai','auto'):raise ValueError('Choose an OCR engine.')
                        if engine=='auto':
                            if route!='/read':raise ValueError('Automatic OCR is available for invoice photos only.')
                            doc=automatic_read(payload,None if turn=='auto' else int(turn),
                                               check_header=page_number==1)
                        elif engine=='openai':
                            if route!='/read' or self.headers.get('X-BillFlow-Cloud')!='confirm':
                                return self.reply(403,{'error':'Confirm photo upload before OpenAI OCR.'})
                            doc=cloud.extract(payload,None if turn=='auto' else int(turn))
                        else:
                            doc=extract.extract(payload,None if turn=='auto' else int(turn))
                        packs.apply(doc)
                        with master_lock:doc.update(review.assess(doc,state['master'],self.expiry_window()))
                        return self.reply(200,doc)
                    finally:scan_lock.release()
                with master_lock:
                    if route=='/info':
                        result={'preferCloud':prefer_cloud,'openai':cloud.configured(),'engine':bool(vision.engine()),'fields':extract.FIELDS,'labels':extract.LABELS,'footer':money.FOOTER,'count':state['master'].count,'masterBatch':state['master'].has_batch}
                    elif route in ('/master.csv','/master.xls','/master.xlsx'):
                        m=Master()
                        try:result=m.load(payload,Path(route).suffix)
                        except Exception:raise ValueError('Cannot read workbook. Use a trusted, unprotected XLSX, XLS or UTF-8 CSV.')
                        state['pending']=m
                    elif route=='/master/add':
                        data=json.loads(payload)
                        master=state['master']
                        count=master.count
                        result=master.add(data)
                        try:master.save()
                        except ValueError:
                            if master.count>count:
                                name=master_norm(data['name'])
                                master.index[name].pop()
                                if not master.index[name]:del master.index[name]
                                master.count=count
                            raise
                    elif route=='/disconnect':
                        Master.clear_saved()
                        state.update(master=Master(),pending=None)
                        result={'count':0}
                    elif route=='/cancel':
                        state['pending']=None
                        result={}
                    else:
                        data=json.loads(payload)
                        if route in ('/sheet','/apply'):
                            m=state['pending']
                            if m is None:raise ValueError('Select the master again.')
                            if route=='/sheet':result=m.preview(data['sheet'])
                            else:
                                result=m.apply(data['header'],data['mapping'])
                                m.save()
                                m.raw=None
                                m.preview_rows=[]
                                state.update(master=m,pending=None)
                        elif route=='/assess':result=review.assess(data,state['master'],self.expiry_window())
                        elif route=='/check':
                            result=review.check(data['rows'],state['master'],
                                (data.get('details') or {}).get('purchase_date'),self.expiry_window())
                        elif route=='/csv':
                            return self.reply(200,review.review_csv(data,state['master'],self.expiry_window()),'text/csv; charset=utf-8')
                        else:return self.reply(404,{})
                return self.reply(200,result)
            except (BrokenPipeError,ConnectionResetError):pass
            except ValueError as exc:return self.reply(400,{'error':str(exc)[:200]})
            except Exception as exc:
                print('Request failed:',type(exc).__name__,flush=True)
                return self.reply(500,{'error':'Processing failed. Try a smaller, clearer photo or re-export the workbook.'})
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    host='127.0.0.1:'+str(server.server_port)
    origin='http://'+host
    return server,origin

def serve(browser=True, prefer_cloud=False):
    server,url=make_server(prefer_cloud)
    print('BillFlow Local  |  '+url+'\nKeep this terminal open. Press Ctrl+C to stop.',flush=True)
    if browser:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
