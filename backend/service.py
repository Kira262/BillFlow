"""Loopback-only service. Images and workbook contents are never written to the server's disk."""
import json,secrets,threading,webbrowser
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from . import memory,packs,cloud,extract,review,vision,reference,money,pharmabytes,schemes
from .master import Master
from .dates import parse_bill
from urllib.parse import urlsplit,parse_qs

ROOT=Path(__file__).resolve().parents[1]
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
                        if engine not in ('local','openai'):raise ValueError('Choose an OCR engine.')
                        if engine=='openai':
                            if route!='/read' or self.headers.get('X-BillFlow-Cloud')!='confirm':
                                return self.reply(403,{'error':'Confirm photo upload before OpenAI OCR.'})
                            reader=cloud.extract
                        else:reader=extract.extract
                        doc=reader(payload,None if turn=='auto' else int(turn))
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
