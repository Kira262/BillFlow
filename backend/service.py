"""Loopback-only service. Images and workbook contents are never written to the server's disk."""
import json,secrets,threading,webbrowser
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from . import memory,packs,cloud,extract,review,vision,reference,money,pharmabytes,schemes
from .master import Master
from .dates import parse_bill
from urllib.parse import urlsplit,parse_qs

ROOT=Path(__file__).resolve().parents[1]

AUTO_REQUIRED_FIELDS=('name','qty','rate','printed')
AUTO_OPTIONAL_FIELDS=('batch','pack','exp')

def auto_escalation_reason(doc):
    rows=doc.get('rows') or []
    if not rows:return 'No item rows were detected.'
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
        for key in AUTO_OPTIONAL_FIELDS:
            score=confidence.get(key)
            if key in fields and values.get(key) and isinstance(score,(int,float)) and score<70:
                return f'Line {i} has low OCR confidence for {key.replace("_"," ")}.'
    count=(doc.get('details') or {}).get('photo_lines')
    if isinstance(count,int) and count!=len(rows):
        return f'The photo appears to have {count} item lines; local OCR found {len(rows)}.'
    return ''

def automatic_read(raw,turn=None):
    try:
        doc=extract.extract(raw,turn)
    except ValueError as local_error:
        if not cloud.configured():raise
        try:
            doc=cloud.extract(raw,turn)
        except ValueError as cloud_error:
            raise ValueError(f'Local OCR failed: {local_error} Automatic OpenAI fallback failed: {cloud_error}') from None
        doc['auto']={'route':'openai','reason':'Local OCR could not complete.',
                     'message':'Auto mode used paid OCR because local OCR could not complete.'}
        return doc

    reason=auto_escalation_reason(doc)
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
    state={'master':Master(),'pending':None}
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
                limit=64 if route.startswith('/master.') else 48 if route=='/recheck' else 40 if route=='/read' else 8
                if not 0<=size<=limit*1024**2:return self.reply(413,{'error':f'Choose a file under {limit} MB.'})
                payload=self.rfile.read(size)
                if route.startswith('/memory/'):
                    return self.reply(200,memory.handle(route[8:],json.loads(payload)))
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
                    return self.reply(200,pharmabytes.draft(doc,scheme_test))
                if route=='/reference':
                    return self.reply(200,reference.inspect(payload))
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
                        with master_lock:doc.update(review.assess(doc,state['master']))
                        return self.reply(200,doc)
                    finally:scan_lock.release()
                if route in ('/read','/sample20','/sample40'):
                    if not scan_lock.acquire(False):return self.reply(409,{'error':'Another scan is running. Wait for it to finish.'})
                    try:
                        turn=parse_qs(path.query).get('turn',['auto'])[0]
                        if turn not in ('0','1','2','3','auto'):raise ValueError('Choose the rotation again.')
                        if route!='/read':
                            payload=(ROOT/'samples'/('sample-20-1.png' if route=='/sample20' else 'dense-40.png')).read_bytes()
                        engine=parse_qs(path.query).get('engine',['local'])[0]
                        if engine not in ('local','openai','auto'):raise ValueError('Choose an OCR engine.')
                        if engine=='auto':
                            if route!='/read':raise ValueError('Automatic OCR is available for invoice photos only.')
                            doc=automatic_read(payload,None if turn=='auto' else int(turn))
                        elif engine=='openai':
                            if route!='/read' or self.headers.get('X-BillFlow-Cloud')!='confirm':
                                return self.reply(403,{'error':'Confirm photo upload before OpenAI OCR.'})
                            doc=cloud.extract(payload,None if turn=='auto' else int(turn))
                        else:
                            doc=extract.extract(payload,None if turn=='auto' else int(turn))
                        packs.apply(doc)
                        with master_lock:doc.update(review.assess(doc,state['master']))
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
                        result=state['master'].add(data)
                    elif route=='/disconnect':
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
                                m.raw=None
                                m.preview_rows=[]
                                state.update(master=m,pending=None)
                        elif route=='/assess':result=review.assess(data,state['master'])
                        elif route=='/check':result=review.check(data['rows'],state['master'])
                        elif route=='/csv':return self.reply(200,review.review_csv(data,state['master']),'text/csv; charset=utf-8')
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
