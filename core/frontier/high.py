"""Frozen high resolution image features. Input consists solely of RGB and normalized binary masks."""
from . import CACHE,ROOT,B
from .weights import check,MODELS
import sys,os,time,hashlib,io,zlib,json,base64
os.environ.update(TRANSFORMERS_OFFLINE='1',HF_HUB_OFFLINE='1',PYTORCH_ENABLE_MPS_FALLBACK='1',TOKENIZERS_PARALLELISM='false')
import torch,numpy as np
from PIL import Image,ImageOps
from transformers import Dinov2WithRegistersModel
from pathlib import Path
torch.set_num_threads(4)
torch.set_num_interop_threads(1)
N=37
META=B/'index/encoder.json'
CODE=Path(__file__)
def sha(v):return hashlib.sha256(v).hexdigest()
POLICY=sha(CODE.read_bytes()+META.read_bytes())
def open_im(raw):
    with Image.open(io.BytesIO(raw),formats=['JPEG','PNG','WEBP']) as x:
        if x.width*x.height>16000000 or max(x.size)>20000 or min(x.size)<8 or getattr(x,'is_animated',False):raise ValueError('image shape')
        return ImageOps.exif_transpose(x).convert('RGB').resize((518,518),Image.Resampling.BICUBIC)
def fields(z):
    raw=zlib.decompress(base64.b64decode(z['mask'],validate=True))
    assert len(raw)==2048 and z['mask_sha']==sha(raw)
    grid=np.unpackbits(np.frombuffer(raw,'u1')).reshape(128,128)
    return np.asarray(Image.fromarray(grid*255).resize((N,N),Image.Resampling.BOX),dtype='f').ravel()/255
def pooled(z,regs):
    w=np.zeros((5,N*N),'f');items=[]
    for i,r in enumerate(regs):
        if r['score'] is None:continue
        w[i+1]=fields(r)
        # Discard full canvas masks when there is a specific foreground instance.
        if r['word'] not in ('painting','center') and .035<=r['area']<=.85:items.append(w[i+1])
    w[0]=.08+.92*np.maximum.reduce(items) if items else 1.
    w/=np.maximum(w.sum(axis=1,keepdims=True),1.e-6)
    return np.einsum('ic,cd->id',w,z,optimize=False)
def unit(z):
    arr=z/np.maximum(np.linalg.norm(z,axis=-1,keepdims=True),1.e-8)
    if not np.isfinite(arr).all():raise ValueError('nonfinite embeddings')
    return arr
class Extractor:
    def __init__(self):
        check(False,True)
        self.device='mps' if torch.backends.mps.is_available() else 'cpu'
        directory=MODELS/'dinov2-with-registers-base'
        model,errors=Dinov2WithRegistersModel.from_pretrained(directory,local_files_only=True,use_safetensors=True,output_loading_info=True)
        if any(errors.values()):raise ValueError('weights do not match model')
        assert model.config.num_register_tokens==4 and model.config.image_size==518
        self.model=model.eval().to(self.device)
    @torch.inference_mode()
    def embed(self,raw,regions):
        arr=np.asarray(open_im(raw),dtype='f')/255
        batch=(arr-np.array([.485,.456,.406],'f'))/np.array([.229,.224,.225],'f')
        x=torch.from_numpy(batch).permute(2,0,1).contiguous().unsqueeze(0).to(self.device)
        y=self.model(pixel_values=x).last_hidden_state[0].float().cpu().numpy()
        if y.shape!=(N*N+5,768):raise ValueError('unexpected patch number')
        # Skip four registers. Store the global token and normalized foreground/region averages.
        reg=pooled(unit(y[5:]),regions)
        features=unit(np.concatenate((y[:1],reg)))
        return features.astype('<f2')
def run():
    model=Extractor()
    if '--pipe' in sys.argv:
        print(json.dumps(dict(policy=POLICY,device=model.device)),flush=True)
        for line in sys.stdin.buffer:
            try:
                if len(line)>8_000_000:raise ValueError('oversized')
                data=json.loads(line);raw=base64.b64decode(data['image'],validate=True)
                x=model.embed(raw,data['regions'])
                print(json.dumps(dict(features=base64.b64encode(x.tobytes()).decode())),flush=True)
            except Exception as e:print(json.dumps(dict(error=type(e).__name__)),flush=True)
        return
    from .regions import check as corpus,LOCK
    from advanced.cloud import save,read
    from advanced.setup import filehash
    from advanced.images import image_path
    out=B/'index';info=out/'high.json';archive=out/'detail-518.npz'
    if info.exists():
        assert filehash(archive)==read(info)['sha256'] and read(info)['policy']==POLICY
        return
    folder=CACHE/'high'/POLICY;folder.mkdir(parents=True,exist_ok=True)
    records=corpus();ids=[];features=[];start=time.monotonic()
    print('离线',model.device,'518×518',flush=True)
    for count,(i,r) in enumerate(records.items(),1):
        ids.append(i);p=folder/(r['sha256']+'.npy')
        if not p.exists():
            raw=image_path(i).read_bytes()
            assert sha(raw)==r['sha256']
            vec=model.embed(raw,r['regions'])
            tmp=p.with_suffix('.tmp')
            with tmp.open('wb') as stream:np.save(stream,vec,allow_pickle=False)
            tmp.replace(p)
        arr=np.load(p,allow_pickle=False)
        assert arr.shape==(6,768) and np.isfinite(arr).all()
        features.append(arr)
        if count<=3 or count%100==0 or count==len(records):print('高分辨率',count,'张，秒',round(time.monotonic()-start,1),flush=True)
        if '--smoke' in sys.argv and count>=4:return
    assert len(ids)==2516
    tmp=archive.with_suffix('.tmp')
    with tmp.open('wb') as stream:np.savez_compressed(stream,ids=np.asarray(ids),features=np.stack(features))
    tmp.replace(archive)
    save(info,dict(policy=POLICY,manifest=filehash(LOCK),sha256=filehash(archive),images=len(ids),device=model.device,
      implementation=filehash(CODE),resolution=518,patch_grid=N,dimension=768,registers=4,precision='float32 → float16'))
if __name__=='__main__':run()
