"""CPU inference. Pair models have different weights, objectives and tokenizers."""
import threading,io,os,json
from functools import lru_cache
from PIL import Image,ImageOps
from backend.hybrid_index import np,ort,Tokenizer
from .setup import CACHE,MODELS,valid,ROOT,filehash
from .cloud import read,save,digest
os.environ.setdefault("TOKENIZERS_PARALLELISM","false")
_LOCK=threading.RLock()
def ensure(key):
    for name,v in MODELS[key]['files'].items():
        if not valid(CACHE/key/name.split('/')[-1],v):raise ValueError('模型文件异常 '+key)
@lru_cache(maxsize=5)
def session(key,name):
    op=ort.SessionOptions();op.intra_op_num_threads=3;op.inter_op_num_threads=1
    op.add_session_config_entry('session.intra_op.allow_spinning','0')
    op.add_session_config_entry('session.inter_op.allow_spinning','0')
    return ort.InferenceSession(str(CACHE/key/name),sess_options=op,providers=['CPUExecutionProvider'])
class Pairs:
    def __init__(self,key):
        ensure(key)
        self.key=key
        self.t=Tokenizer.from_file(str(CACHE/key/'tokenizer.json'))
        self.t.enable_truncation(max_length=256)
        self.net=session(key,'model_qint8_arm64.onnx' if key=='rank' else 'model.onnx')
        self.labels=read(CACHE/key/'config.json')['id2label']
    def predict(self,pairs):
        if not pairs:return []
        out=[]
        for off in range(0,len(pairs),6):
            with _LOCK:
                items=[self.t.encode(a,b).ids for a,b in pairs[off:off+6]]
                ids=np.ones((len(items),max(map(len,items))),np.int64)
                mask=np.zeros_like(ids)
                for j,v in enumerate(items):ids[j,:len(v)]=v;mask[j,:len(v)]=1
                y=self.net.run(None,dict(input_ids=ids,attention_mask=mask))[0]
            if not np.all(np.isfinite(y)):raise ArithmeticError('模型结果无效')
            if self.key=='rank':
                out.extend(float(x[0]) for x in y)
            else:
                probs=np.exp(y-y.max(axis=1,keepdims=True));probs/=probs.sum(axis=1,keepdims=True)
                out.extend({self.labels[str(k)]:round(float(v),6) for k,v in enumerate(row)} for row in probs)
        return out
@lru_cache(maxsize=2)
def pairs(key):return Pairs(key)

def normed(x):
    y=x/np.maximum(np.linalg.norm(x,axis=-1,keepdims=True),1e-8)
    if not np.isfinite(y).all():raise ValueError('向量非法')
    return y
class Clip:
    def __init__(self):
        ensure('clip')
        self.t=Tokenizer.from_file(str(CACHE/'clip/tokenizer.json'))
        self.t.enable_truncation(max_length=77)
        self.cfg=read(CACHE/'clip/preprocessor_config.json')
    def text(self,s):
        vec=np.array([self.t.encode(s).ids],dtype=np.int64)
        with _LOCK:
            return normed(session('clip','text_model_quantized.onnx').run(None,dict(input_ids=vec))[0])[0]
    def pixels(self,data):
        with Image.open(io.BytesIO(data),formats=['JPEG','PNG','WEBP']) as im:
            w,h=im.size
            if max(w,h)>20000 or w*h>16000000 or min(w,h)<8 or getattr(im,'is_animated',False):raise ValueError('图片尺寸不适合检索')
            im=ImageOps.exif_transpose(im).convert('RGB')
            w,h=im.size
            # Center crop on the shortest side is equivalent to resize-short-side then crop.
            short=min(w,h);left=(w-short)//2;top=(h-short)//2
            tile=im.crop((left,top,left+short,top+short)).resize((224,224),Image.Resampling.BICUBIC)
            pixels=np.asarray(tile,dtype=np.float32)/255
        return ((pixels-np.array(self.cfg['image_mean'],np.float32))/np.array(self.cfg['image_std'],np.float32)).transpose(2,0,1)
    def image(self,batch):
        x=np.stack([self.pixels(f) for f in batch])
        with _LOCK:
            return normed(session('clip','vision_model_quantized.onnx').run(None,dict(pixel_values=x))[0])
META=ROOT/'data/images/clip.json'
INDEX=CACHE/'clip.npz'
class VisualIndex:
    def __init__(self):
        self.model=Clip()
        self.spec=read(META)
        if filehash(INDEX)!=self.spec['sha256'] or filehash(ROOT/'data/images/photos.json')!=self.spec['manifest']:raise ValueError('视觉索引版本错误')
        with np.load(INDEX,allow_pickle=False) as f:self.ids=f['ids'];self.vecs=f['vecs']
        self.idx={int(v):i for i,v in enumerate(self.ids)}
        self.files={r['id']:r for r in read(ROOT/'data/images/photos.json') if 'error' not in r}
        if set(self.files)!=set(self.idx) or self.vecs.shape!=(len(self.files),512) or not np.allclose(np.linalg.norm(self.vecs,axis=1),1,atol=.0002):raise ValueError('视觉索引异常')
    def lookup(self,image=None,caption='',source=None,scope=None,limit=8):
        if image is not None:v=self.model.image([image])[0]
        elif source is not None:v=self.vecs[self.idx[source]]
        else:v=None
        if caption:
            t=self.model.text(caption)
            v=t if v is None else normed(.65*v+.35*t)
        if v is None:raise ValueError('请提供图像或画面描述')
        scores=np.einsum('ij,j->i',self.vecs,v,optimize=False)
        return [(int(self.ids[j]),round(float(scores[j]),6)) for j in np.argsort(-scores,kind='stable')
                if self.ids[j]!=source and (scope is None or int(self.ids[j]) in scope)][:limit]
def build_visual():
    from .images import DIR,MANIFEST,image_path
    model=Clip();data=[r for r in read(MANIFEST) if 'error' not in r]
    groups=[];ids=[]
    for j in range(0,len(data),8):
        block=data[j:j+8];files=[image_path(r['id']) for r in block]
        if not all(filehash(p)==r['sha256'] for p,r in zip(files,block)):raise ValueError('图片指纹已变化')
        token=digest([MODELS['clip'],[r['sha256'] for r in block],'CMA-center-v1'])
        dest=CACHE/'vision_cache'/(token+'.npy');dest.parent.mkdir(exist_ok=True)
        if not dest.is_file():
            val=model.image([p.read_bytes() for p in files])
            with dest.with_suffix('.partial').open('wb') as f:np.save(f,val)
            dest.with_suffix('.partial').replace(dest)
        groups.append(np.load(dest,allow_pickle=False));ids.extend(r['id'] for r in block)
        if j%160==0:print(j,'/',len(data),flush=True)
    with INDEX.with_suffix('.tmp').open('wb') as f:np.savez(f,ids=np.asarray(ids,dtype=np.int64),vecs=np.concatenate(groups))
    INDEX.with_suffix('.tmp').replace(INDEX)
    save(META,dict(model=MODELS['clip']['repo'],revision=MODELS['clip']['revision'],manifest=filehash(MANIFEST),sha256=filehash(INDEX),
         count=len(ids),dim=512,licence='CC0',pooling='RGB + center square + bicubic 224, L2, exact cosine'))
    print(VisualIndex().spec)
if __name__=='__main__':build_visual()

