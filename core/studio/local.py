"""One on-demand, offline VLM worker on an ephemeral loopback port. No upload archive."""
import atexit,base64,threading,subprocess,tempfile,os,socket,http.client,time,json,secrets,io
from . import RUNTIME
from .runtime import BIN
from .weights import check,WEIGHTS
from .dino import rgb
from PIL import Image

class VisionError(Exception):pass

def pixels(data):
    image=rgb(data)
    image.thumbnail((832,832),Image.Resampling.LANCZOS)
    f=io.BytesIO()
    image.save(f,format='JPEG',quality=92)
    return 'data:image/jpeg;base64,'+base64.b64encode(f.getvalue()).decode('ascii')

class Worker:
    def __init__(self):
        self.lock=threading.RLock()
        self.process=None
        self.idle=None
        self.port=None
        self.key=None
        atexit.register(self.close)
    def close(self):
        with self.lock:
            if self.idle:self.idle.cancel();self.idle=None
            if self.process is not None:
                if self.process.poll() is None:
                    self.process.terminate()
                    try:self.process.wait(8)
                    except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
                self.process=None
            self.key=None
    def request(self,method,path,body=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.port,timeout=140)
        try:
            args=None if body is None else json.dumps(body,ensure_ascii=False).encode()
            conn.request(method,path,args,{'Content-Type':'application/json','Authorization':'Bearer '+self.key})
            response=conn.getresponse();data=response.read(500000)
            if response.status!=200:raise VisionError('本地视觉服务 HTTP '+str(response.status))
            return json.loads(data)
        finally:conn.close()
    def start(self):
        if self.process is not None and self.process.poll() is None:return
        m,v=[check(n) for n in WEIGHTS]
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));self.port=sock.getsockname()[1]
        self.key=secrets.token_urlsafe(34)
        with tempfile.NamedTemporaryFile('w',dir=RUNTIME) as cred:
            cred.write(self.key+'\n');cred.flush()
            args=[str(BIN/'llama-server'),'-m',str(m),'--mmproj',str(v),'--host','127.0.0.1','--port',str(self.port),
               '--api-key-file',cred.name,'--offline','--log-disable','--no-webui','--no-slots','--parallel','1',
               '--image-max-tokens','384','--image-min-tokens','64','-c','4096','-ngl','99','--no-warmup',
               '--cache-ram','0','--threads','4','--alias','museum-vision']
            env={k:os.environ[k] for k in ('HOME','TMPDIR','LANG','PATH','USER') if k in os.environ}
            self.process=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env)
            for _ in range(160):
                if self.process.poll() is not None:raise VisionError('本地视觉进程启动失败 '+str(self.process.returncode))
                try:
                    if self.request('GET','/health').get('status')=='ok':return
                except (OSError,ValueError,VisionError,http.client.HTTPException):pass
                time.sleep(.4)
            self.close()
            raise VisionError('本地视觉服务启动超时')
    def infer(self,prompt,schema,photos=(),limit=150):
        content=[{'type':'image_url','image_url':{'url':pixels(x)}} for x in photos]+[{'type':'text','text':prompt}]
        args=dict(model='museum-vision',messages=[dict(role='user',content=content)],max_tokens=limit,temperature=0,seed=18213,
                  stream=False,cache_prompt=False,response_format={'type':'json_schema','json_schema':{'name':'museum','strict':True,'schema':schema}})
        with self.lock:
            if self.idle:self.idle.cancel()
            try:
                self.start()
                r=self.request('POST','/v1/chat/completions',args)
                c=r['choices'][0]
                if c['finish_reason']!='stop':raise VisionError('视觉结果不完整')
                out=json.loads(c['message']['content'])
                if not isinstance(out,dict):raise VisionError('视觉结果不是对象')
                return out
            except (OSError,KeyError,ValueError,TypeError,http.client.HTTPException) as exc:
                raise VisionError('视觉计算失败 '+type(exc).__name__) from None
            finally:
                self.idle=threading.Timer(240,self.close);self.idle.daemon=True;self.idle.start()
worker=Worker()
def obj(props):
    return dict(type='object',properties=props,required=list(props),additionalProperties=False)
def enum(items):return dict(type='string',enum=list(items))
