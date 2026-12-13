import json
import sys
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse
from . import engine
ROOT=Path(__file__).resolve().parents[1]
class API(SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw): super().__init__(*a,directory=str(ROOT/'web'),**kw)
    def reply(self,code,data):
        payload=json.dumps(data).encode(); self.send_response(code); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Content-Length',str(len(payload))); self.end_headers(); self.wfile.write(payload)
    def body(self):
        try: return json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))) or '{}')
        except (ValueError, TypeError): raise ValueError('Body must be valid JSON.')
    def do_GET(self):
        p=urlparse(self.path).path
        if p=='/api/health': return self.reply(200,{'status':'ok','mode':'offline-local','production_access':False})
        if p=='/api/requests': return self.reply(200,engine.list_requests())
        if p.startswith('/api/requests/'): 
            try: return self.reply(200,engine.get_request(p.rsplit('/',1)[-1]))
            except KeyError: return self.reply(404,{'error':'not found'})
        return super().do_GET()
    def do_POST(self):
        p=urlparse(self.path).path
        try:
            b=self.body()
            if p=='/api/requests': out=engine.create_request(b['text'])
            elif p.startswith('/api/demo/'): out=engine.demo(p.rsplit('/',1)[-1])
            else:
                parts=p.strip('/').split('/')
                if len(parts)!=4 or parts[:2]!=['api','requests']: raise ValueError('Unknown API route.')
                rid,action=parts[2],parts[3]
                if action=='answer': out=engine.answer(rid,b.get('text',''))
                elif action=='investigate': out=engine.investigate(rid)
                elif action=='approve': out=engine.approve(rid)
                elif action=='prd': out=engine.generate_prd(rid)
                elif action=='validate': out=engine.validate(rid,bool(b.get('accepted',False)))
                elif action=='patch': out=engine.apply_patch(rid,b.get('approval_id',''),bool(b.get('inject_failure',False)))
                elif action=='conflict': out=engine.add_conflict(rid,b.get('a',''),b.get('b',''))
                elif action=='resolve-conflict': out=engine.resolve_conflict(rid,b.get('decision',''))
                else: raise ValueError('Unknown action.')
            self.reply(200,out)
        except KeyError as e: self.reply(404,{'error':str(e)})
        except (ValueError,PermissionError,TypeError) as e: self.reply(400,{'error':str(e)})
def main():
    port=int(sys.argv[1]) if len(sys.argv)>1 else 8010
    print(f'Autonomous Engineering Desk: http://127.0.0.1:{port}')
    ThreadingHTTPServer(('127.0.0.1',port),API).serve_forever()
if __name__=='__main__': main()
