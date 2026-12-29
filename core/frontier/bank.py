"""Fixed DINOv2 multi-scale and dense feature bank. No gallery annotations, query images or labels."""
from . import CACHE,ROOT,B
from advanced.images import image_path
from advanced.cloud import save,read
from advanced.setup import filehash
from studio.dino import model, rgb, normed, np, Image, SHA
from pathlib import Path
import math,sys,time,json
WORK=CACHE/'dense'
ARCH=B/'index'
PARTS=ARCH/'pyramid.json'
DIM=96
N=128
def gallery():return [v for v in read(ROOT/'data/images/photos.json') if v.get('sha256')]
def windows(im):
    yield im
    w,h=im.size
    for cx,cy,r in [(x,y,.34) for y in (.34,.66) for x in (.34,.66)]+[(.5,.5,.25)]:
        yield im.crop((round(w*(cx-r)),round(h*(cy-r)),round(w*(cx+r)),round(h*(cy+r))))
def embed(images):
    arr=np.stack([np.asarray(img.resize((224,224),Image.Resampling.BICUBIC),dtype=np.float32) for img in images])/255
    x=((arr-np.array([.485,.456,.406],np.float32))/np.array([.229,.224,.225],np.float32)).transpose(0,3,1,2)
    y=model().run(None,{'pixel_values':x})[0]
    assert y.shape==(len(x),257,384) and np.isfinite(y).all()
    return y
def features(im):
    y=embed(windows(im))
    return normed(y[:,0]),normed(y[0,1:])
def dense_file(r):return WORK/f"{r['sha256']}.npz"
def build():
    if PARTS.exists():return check()
    WORK.mkdir(exist_ok=True,parents=True);ARCH.mkdir(exist_ok=True,parents=True)
    rows=gallery()
    t=time.monotonic();sx=np.zeros(384);xx=np.zeros((384,384));n=0
    for j,r in enumerate(rows):
        f=dense_file(r)
        if not f.exists():
            pic=image_path(r['id'])
            assert filehash(pic)==r['sha256']
            cls,z=features(rgb(pic.read_bytes()))
            with f.with_suffix('.tmp').open('wb') as out:np.savez(out,cls=cls.astype('f2'),dense=z.astype('f2'),encoder=SHA)
            f.with_suffix('.tmp').replace(f)
        with np.load(f,allow_pickle=False) as rec:
            assert str(rec['encoder'])==SHA
            v=rec['dense'].astype('f8')[::4]
        sx+=v.sum(0);xx+=v.T@v;n+=len(v)
        if j<2 or (j+1)%100==0:print(j+1,len(rows),round(time.monotonic()-t,1),flush=True)
    mean=(sx/n)
    val,vec=np.linalg.eigh(xx/n-np.outer(mean,mean))
    mat=vec[:,-DIM:][:,::-1].copy()
    mat*=np.sign(mat[np.abs(mat).argmax(0),np.arange(DIM)])
    mean=mean.astype('f');mat=mat.astype('f')
    pca=ARCH/'gallery-pca.npz';np.savez(pca,mean=mean,mat=mat)
    parts={pca.name:filehash(pca)}
    for j in range(0,len(rows),768):
        ids=[];cs=[];ps=[]
        for r in rows[j:j+768]:
            with np.load(dense_file(r),allow_pickle=False) as rec:
                ids.append(r['id']);cs.append(rec['cls']);v=rec['dense'].astype('f')
            ps.append(compress(v,mean,mat))
        f=ARCH/('regions-%02d.npz'%(j//768))
        np.savez_compressed(f,ids=np.array(ids),tiles=np.stack(cs),patches=np.stack(ps))
        parts[f.name]=filehash(f)
    save(PARTS,dict(model=SHA,files=parts,n=len(rows),policy=filehash(Path(__file__)),gallery=filehash(ROOT/'data/images/photos.json'),
                    scales=[1,.68,.5],tiles=6,patches=256,dimension=DIM,pca_cases=n,variance=round(float(val[-DIM:].sum()/val.sum()),6)))
    check()
def compress(z,mean,mat):
    v=normed((z-mean)@mat)
    return np.clip(np.rint(v*127),-127,127).astype('i1')
def check():
    meta=read(PARTS)
    assert meta['policy']==filehash(Path(__file__)) and meta['model']==SHA and meta['gallery']==filehash(ROOT/'data/images/photos.json')
    for f,h in meta['files'].items():assert filehash(ARCH/f)==h,f
    return meta
class Bank:
    def __init__(self):
        info=check();blocks=[]
        with np.load(ARCH/'gallery-pca.npz',allow_pickle=False) as f:self.mean=f['mean'];self.mat=f['mat']
        for name in sorted(info['files']):
            if name.startswith('regions-'):
                with np.load(ARCH/name,allow_pickle=False) as f:blocks.append([f[k] for k in ('ids','tiles','patches')])
        ids,self.tiles,self.patches=[np.concatenate(v) for v in zip(*blocks)]
        self.ids=ids.tolist()
        assert self.ids==[r['id'] for r in gallery()] and self.patches.shape==(len(ids),256,DIM)
        self.tiles=self.tiles.astype('f')
        assert np.isfinite(self.tiles).all() and np.max(np.abs(np.linalg.norm(self.tiles,axis=2)-1))<.002
    def query(self,im):
        cls,z=features(im)
        return cls.astype('f2').astype('f'),compress(z.astype('f2').astype('f'),self.mean,self.mat)
if __name__=='__main__':
    if '--build' in sys.argv:build()
    print(check()['n'],Bank().patches.shape)
