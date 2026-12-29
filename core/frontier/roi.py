"""One local detector per process. Region prompts are passed through a pipe, with no disk storage."""
from . import CACHE,ROOT,B
from .regions import policy,validate_row,rawmask,gallery
from .bank import rgb,np
from advanced.images import image_path
from advanced.cloud import save,read
from advanced.setup import filehash
from pathlib import Path
import base64,contextlib,functools,sys,io,os,json,subprocess,threading,atexit,select,time
sys.path.insert(0,str(CACHE/'keydeps'))
import cv2
cv2.setNumThreads(1)
class RegionFailure(Exception):pass
class OfflineMasks:
    def __init__(self):
        self.lock=threading.RLock();self.proc=None;self.idle=None;atexit.register(self.close)
    def close(self):
        with self.lock:
            if self.idle:self.idle.cancel();self.idle=None
            if self.proc:
                self.proc.stdin.close()
                try:self.proc.wait(timeout=6)
                except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait(timeout=8)
                self.proc.stdout.close();self.proc=None
    def read(self):
        if not select.select([self.proc.stdout],[],[],110)[0]:raise RegionFailure('掩膜生成超时')
        return json.loads(self.proc.stdout.readline(2_000_000))
    def analyze(self,raw):
        if len(raw)>5*1024*1024:raise ValueError('照片过大')
        with self.lock:
            if self.idle:self.idle.cancel()
            try:
                if not self.proc or self.proc.poll() is not None:
                    self.close()
                    python=CACHE/'venv/bin/python'
                    env={k:os.environ[k] for k in ('HOME','TMPDIR','LANG','PATH','USER') if k in os.environ}
                    self.proc=subprocess.Popen([str(python),'-u','-B','-m','frontier.detect','--pipe'],cwd=str(ROOT),
                        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env)
                    if self.read().get('policy')!=policy():raise RegionFailure('区域模型版本错误')
                self.proc.stdin.write(base64.b64encode(raw)+b'\n');self.proc.stdin.flush()
                r=self.read()
                validate_row(r)
                return r
            except (OSError,ValueError,TypeError,KeyError,AssertionError,RegionFailure):
                self.close();raise RegionFailure('未得到有效的分割结果') from None
            finally:
                self.idle=threading.Timer(180,self.close);self.idle.daemon=True;self.idle.start()
masks=OfflineMasks()
def bitmap(z):
    return np.unpackbits(np.frombuffer(rawmask(z),dtype='uint8')).reshape(128,128)
def mask_grid(z):
    return bitmap(z).reshape(16,8,16,8).mean(axis=(1,3)).reshape(256).astype('f')
def mask_image(z):
    return cv2.imencode('.png',(bitmap(z)*255).astype('uint8'))[1].tobytes()
DIR=B/'index'
LOCK=DIR/'keypoints.json'
K=384
def keypoints(im):
    x=cv2.cvtColor(np.asarray(im),cv2.COLOR_RGB2GRAY)
    if max(x.shape)>920:
        z=920/max(x.shape);x=cv2.resize(x,None,fx=z,fy=z,interpolation=cv2.INTER_AREA)
    kp,desc=cv2.SIFT_create(nfeatures=K*2,contrastThreshold=.024).detectAndCompute(x,None)
    if not kp:return np.empty((0,2),'f'),np.empty((0,128),'u1')
    keep=[];seen=set()
    for j in sorted(range(len(kp)),key=lambda i:-kp[i].response):
        a,b=kp[j].pt;t=(round(a/2),round(b/2))
        if t in seen:continue
        keep.append(j);seen.add(t)
        if len(keep)==K:break
    points=np.array([kp[i].pt for i in keep],np.float32)/np.array([x.shape[1],x.shape[0]],np.float32)
    return points,np.rint(desc[keep]).clip(0,255).astype('u1')
def rootsift(v):
    x=v.astype('f')
    return np.sqrt(x/np.maximum(np.sum(x,axis=1,keepdims=True),1e-8))
def prepare():
    if LOCK.exists():return check()
    DIR.mkdir(exist_ok=True,parents=True)
    records=gallery();sha={};counts=0
    for start in range(0,len(records),512):
        ids=[];xy=[];key=[];off=[0]
        for j,r in enumerate(records[start:start+512]):
            i=r['id'];p=image_path(i);assert filehash(p)==r['sha256']
            a,b=keypoints(rgb(p.read_bytes()))
            ids.append(i);xy.append(a);key.append(b);off.append(off[-1]+len(a))
            if (start+j+1)%200==0:print(start+j+1,'张',flush=True)
        counts+=off[-1];out=DIR/('sift-%02d.npz'%(start//512))
        np.savez_compressed(out,ids=np.asarray(ids),pts=np.concatenate(xy),vec=np.concatenate(key),offset=np.asarray(off))
        sha[out.name]=filehash(out)
    save(LOCK,dict(policy=filehash(Path(__file__)),gallery=filehash(ROOT/'data/images/photos.json'),cv2=cv2.__version__,images=len(records),keypoints=counts,files=sha))
    check()
def check():
    info=read(LOCK)
    assert filehash(Path(__file__))==info['policy'] and info['gallery']==filehash(ROOT/'data/images/photos.json')
    for f,h in info['files'].items():assert filehash(DIR/f)==h
    return info
class Keys:
    def __init__(self):
        self.index={}
        for name in sorted(check()['files']):
            with np.load(DIR/name,allow_pickle=False) as t:
                pts=t['pts'];vec=t['vec'];off=t['offset'].tolist()
                for j,i in enumerate(t['ids'].tolist()):
                    a,b=off[j:j+2]
                    self.index[i]=(pts[a:b],vec[a:b])
        assert list(self.index)==[r['id'] for r in gallery()]
def align(first,second):
    # RootSIFT, symmetric nearest-neighbour test, then 2D similarity consensus.
    a,x=first;b,y=second
    if min(len(x),len(y))<4:return (0,0,[])
    u=rootsift(x);v=rootsift(y)
    bf=cv2.BFMatcher(cv2.NORM_L2)
    raw=bf.knnMatch(u,v,k=2)
    links=[z for z,w in raw if z.distance<.79*w.distance]
    if len(links)<4:return (len(links),0,[])
    back={z.queryIdx:z.trainIdx for z in bf.match(v,u)}
    links=[z for z in links if back.get(z.trainIdx)==z.queryIdx]
    if len(links)<4:return (len(links),0,[])
    left=np.asarray([a[z.queryIdx] for z in links]);right=np.asarray([b[z.trainIdx] for z in links])
    cv2.setRNGSeed(14371)
    tr,ind=cv2.estimateAffinePartial2D(left,right,method=cv2.RANSAC,ransacReprojThreshold=.036,maxIters=1000,confidence=.99,refineIters=5)
    if tr is None or not .1<np.linalg.norm(tr[:,0])<5:return (len(links),0,[])
    good=ind.ravel()>0
    if good.sum()<4 or min(np.linalg.norm(np.ptp(x[good],axis=0)) for x in (left,right))<.095:return (len(links),0,[])
    pairs=np.column_stack([left[good],right[good]])[:14]
    return len(links),int(good.sum()),np.round(pairs.astype('f8'),4).tolist()
if __name__=='__main__':
    if '--build' in sys.argv:prepare()
    print(check()['keypoints'])
