"""Public loopback service. Backend ledgers, trials and diagnostic pages are not HTTP resources."""
from pathlib import Path
from urllib.parse import urlsplit
from advanced.server import App,History,ThreadingHTTPServer
from advanced.cloud import Gateway
from frontier.vision import RegionalDesk,InvalidRegion
from frontier.roi import masks
from frontier.comparator import high
from frontier import CACHE as PREVIOUS
from studio.local import worker
from . import CACHE,ROOT
from .engine import Joint
from .public import present
import re,threading,os,signal,sys,json,argparse

STATIC=ROOT/'inquiry/static'
FILES={'/':('index.html','text/html'),'/gallery.css':('gallery.css','text/css'),'/gallery.js':('gallery.js','text/javascript'),
       '/seal.svg':('seal.svg','image/svg+xml'),'/spring.jpg':('spring.jpg','image/jpeg')}
class ReadingRoom(Joint,RegionalDesk):
    def __init__(self,gw):
        super().__init__(gw);self.configure(16)

class Gallery(App):
    def send_header(self,keyword,value):
        if keyword.lower()=='content-security-policy':
            value+="; img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-src 'none'"
        return super().send_header(keyword,value)
    def send(self,status,data,content_type=None):
        if isinstance(data,dict):
            if status==200:
                if 'session_id' in data and 'turn_id' in data:data=present(data,self.server.engine)
                elif 'turns' in data:data=dict(session_id=data['session_id'],turns=[present(t,self.server.engine) for t in data['turns']])
                elif 'sessions' in data:
                    data=dict(sessions=[dict(id=v['id'],title=v['title'],date=v['updated_at'][:10]) for v in data['sessions']])
                else:raise ValueError('不支持的响应')
            else:
                message={403:'请从本机问答页重试。',404:'未找到所需内容。',429:'当前有其他问题正在处理，请稍后再试。',503:'暂时无法完成查询，请稍后重试。',422:'请重新选择图片。'}.get(status)
                data=dict(error=message or ('请选择 5 MB 以内的 JPG、PNG 或 WebP 图片。' if self.path=='/api/photo' else '请输入有效的问题，最多 350 字。'))
        return super().send(status,data,content_type)
    def serve(self,method):
        port=self.server.server_port;host=self.headers.get('Host','')
        if host not in ('127.0.0.1:'+str(port),'localhost:'+str(port)) or self.headers.get('Origin') not in (None,'http://'+host):
            return self.send(403,{})
        path=urlsplit(self.path).path
        if method=='GET' and path in FILES:
            name,mime=FILES[path]
            return self.send(200,(STATIC/name).read_bytes(),mime)
        ok=(method=='GET' and (path=='/api/sessions' or re.fullmatch(r'/api/sessions/[0-9a-f]{32}|/api/art/[1-9]\d{0,7}\.jpg',path)))
        if method=='POST' and path in ('/api/chat','/api/photo') and not self.headers.get('Transfer-Encoding'):ok=True
        if not ok:return self.send(404,{})
        try:return super().serve(method)
        except InvalidRegion:return self.send(422,{})
