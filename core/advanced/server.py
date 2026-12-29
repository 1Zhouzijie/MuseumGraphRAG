"""Serve the advanced workbench on loopback. Raw photos never reach storage or the API."""
import argparse,base64,binascii,json,os,threading,re
from urllib.parse import urlsplit
from http.server import ThreadingHTTPServer
from PIL import Image
from backend.server import Handler,History,SID
from .setup import ROOT,filehash
from .images import image_path
from .cloud import Gateway,Unavailable
from .planning import GLOSSARY,unique
MAX=5*1024*1024
KEYWORDS={'青花':'blue and white porcelain','瓷器':'porcelain','陶瓷':'ceramic','青铜':'bronze','铜镜':'bronze mirror',
    '佛像':'Buddha statue','山水':'landscape painting','水墨':'ink painting','书法':'calligraphy','白底':'white background',
    '玉器':'carved jade','玉佩':'jade pendant','龙纹':'dragon motif','莲花':'lotus','花纹':'floral decoration',
    '人物':'figures','红色':'red','绿色':'green','蓝色':'blue','花瓶':'vase','碗':'bowl','盘':'dish','马':'horse',
    '雕塑':'sculpture','鸟':'bird','竹':'bamboo','船':'boat','云':'cloud','石头':'rock','花卉':'flowers',
    '木雕':'wood carving','金色':'gold','黑色':'black','纹样':'ornament','山峰':'mountains','卷轴':'scroll'}
def translate_offline(text):
    if not text:return ''
    phrases=unique([v for k,v in {**GLOSSARY,**KEYWORDS}.items() if k in text]+re.findall('[A-Za-z]+',text))
    return ' '.join(phrases)[:240] or text[:180]

class PhotoTurn:
    def __init__(self,engine,image,caption):
        self.engine=engine;self.image=image;self.caption=caption
    def answer(self,q,ctx):
        return self.engine.answer(q,ctx,photo=self.image,caption=self.caption)
class App(Handler):
    def serve(self,method):
        port=self.server.server_port;host=self.headers.get('Host','')
        if host not in ('127.0.0.1:'+str(port),'localhost:'+str(port)) or self.headers.get('Origin') not in (None,'http://'+host):
            return self.send(403,dict(error='只支持本机同源请求'))
        url=urlsplit(self.path);path=url.path
        if method=='GET' and path.startswith('/api/art/'):
            m=re.fullmatch(r'/api/art/(\d{1,8})\.jpg',path)
            if m and int(m[1]) in self.server.engine.vision.files:
                i=int(m[1]);p=image_path(i)
                if p.is_file() and filehash(p)==self.server.engine.vision.files[i]['sha256']:
                    return self.send(200,p.read_bytes(),'image/jpeg')
            return self.send(404,dict(error='没有可用的公开图片'))
        if method=='POST' and path=='/api/photo':
            if self.headers.get_content_type()!='application/json':return self.send(415,dict(error='请上传一张图片'))
            if not self.server.gate.acquire(timeout=3):return self.send(429,dict(error='服务繁忙，请稍后重试'))
            try:
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=4*(MAX//3+1)+8192:raise ValueError()
                    data=json.loads(self.rfile.read(size))
                    if not isinstance(data,dict) or set(data)-{'image','question','session_id'}:raise ValueError()
                    sid=data.get('session_id');q=data.get('question','')
                    if sid is not None and (not isinstance(sid,str) or not SID.fullmatch(sid)):raise ValueError()
                    if not isinstance(q,str) or len(q)>360 or not isinstance(data.get('image'),str):raise ValueError()
                    raw=base64.b64decode(data.pop('image'),validate=True)
                    if not 0<len(raw)<=MAX:raise ValueError()
                    # Validate the entire stream before creating the history record.
                    self.server.engine.vision.model.pixels(raw)
                except (ValueError,TypeError,binascii.Error,Image.DecompressionBombError,OSError,SyntaxError,OverflowError):
                    return self.send(400,dict(error='请使用 5 MB 内、像素总数不超过 1600 万的静态 JPG、PNG 或 WebP 图片。'))
                caption=q.strip().removeprefix('按图片检索相似的馆藏').strip(' ，。·')
                gateway=PhotoTurn(self.server.engine,raw,translate_offline(caption))
                try:
                    result=self.server.history.chat(gateway,sid,'按图片检索相似的馆藏'+((' · '+caption) if caption else ''))
                except LookupError as exc:
                    if type(exc) is LookupError:return self.send(404,dict(error='会话不存在'))
                    raise
                return self.send(200,result)
            finally:self.server.gate.release()
        return super().serve(method)

