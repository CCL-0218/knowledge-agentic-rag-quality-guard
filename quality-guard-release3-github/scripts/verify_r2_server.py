"""Local UI acceptance environment. Judge below is a protocol test stub, not AI."""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
artifacts=ROOT/'artifacts'
artifacts.mkdir(exist_ok=True)
os.environ['DATABASE_URL']='sqlite:///'+(artifacts/'release2-browser.db').as_posix()
os.environ['BOOTSTRAP_ADMIN_PASSWORD']='Browser-test-only-3948'
os.environ['JWT_SECRET']='r2-browser-test-only-'+'x'*48


class Stub(BaseHTTPRequestHandler):
    fail_next=False
    def do_POST(self):
        if self.path=='/test/fail-next':
            Stub.fail_next=True
            self.send_response(204);self.end_headers();return
        if self.path!='/v1/chat/completions':
            self.send_error(404);return
        if Stub.fail_next:
            Stub.fail_next=False
            self.send_error(503);return
        length=int(self.headers.get('Content-Length','0'))
        if length>300000:
            self.send_error(413);return
        json.loads(self.rfile.read(length))
        grades={'faithfulness':{'score':.9,'reason':'协议验收桩的固定测试值，不代表真实模型评分。'},'relevancy':{'score':.8,'reason':'仅验证评分字段、中文理由与图表，真实质量需接入裁判模型。'}}
        output={'model':'protocol-test-stub-not-a-real-llm','choices':[{'finish_reason':'stop','message':{'content':json.dumps(grades,ensure_ascii=False)}}],'usage':{'total_tokens':1}}
        data=json.dumps(output,ensure_ascii=False).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def log_message(self,*args):
        pass


if __name__=='__main__':
    server=ThreadingHTTPServer(('127.0.0.1',8022),Stub)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    import uvicorn
    try:
        uvicorn.run('app.main:app',host='127.0.0.1',port=8021)
    finally:
        server.shutdown()
