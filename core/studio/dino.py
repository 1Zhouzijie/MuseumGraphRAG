"""Image-instance retrieval by normalized DINOv2 CLS embeddings, full frame and center."""
from . import RUNTIME,ROOT,ELEVEN
from advanced.setup import filehash
from advanced.cloud import save,read
from advanced.images import image_path
from advanced.models import np,ort,normed
from PIL import Image,ImageOps
from functools import lru_cache
import sys,subprocess,io
REV='c2bb04a51fab207c420665f1946016107bffc701'
SHA='83141175ec78b4ff9a2bb58a4c7c264ba0054d1c2e122e5a8114b79a8d4179ea'
PATH=RUNTIME/'dino.onnx'
INDEX=RUNTIME/'dino.npz'
def check(download=False):
    if download and not PATH.exists():
        tmp=PATH.with_suffix('.tmp')
        subprocess.run(['curl','-fsSL','--proto','=https','--proto-redir','=https','--max-time','1200','--retry','4','-o',str(tmp),f'https://huggingface.co/Xenova/dinov2-small/resolve/{REV}/onnx/model.onnx'],check=True)
        if filehash(tmp)!=SHA:raise ValueError('DINOv2 下载校验异常')
        tmp.replace(PATH)
    if filehash(PATH)!=SHA:raise ValueError('DINOv2 权重异常')
@lru_cache(maxsize=1)
def model():
    check()
    op=ort.SessionOptions();op.intra_op_num_threads=3;op.inter_op_num_threads=1
    op.add_session_config_entry('session.intra_op.allow_spinning','0')
    return ort.InferenceSession(str(PATH),sess_options=op,providers=['CPUExecutionProvider'])
def rgb(raw):
    with Image.open(io.BytesIO(raw),formats=['JPEG','PNG','WEBP']) as im:
        if max(im.size)>20000 or im.width*im.height>16000000 or min(im.size)<8 or getattr(im,'is_animated',False):raise ValueError('只接受静态、有限尺寸的照片')
        return ImageOps.exif_transpose(im).convert('RGB')
def transforms(raw):
    im=rgb(raw);s=Image.Resampling.BICUBIC
    for patch in (im.resize((224,224),s),ImageOps.fit(im,(224,224),method=s)):
        p=np.asarray(patch,dtype=np.float32)/255
        yield ((p-np.array([.485,.456,.406],np.float32))/np.array([.229,.224,.225],np.float32)).transpose(2,0,1)
def encode(images):
    x=np.stack([v for im in images for v in transforms(im)])
    y=model().run(None,{'pixel_values':x})[0]
    if y.ndim==3:y=y[:,0]
    assert y.shape==(len(images)*2,384)
    return normed(.65*normed(y[0::2])+.35*normed(y[1::2]))
def build():
    manifest=[v for v in read(ROOT/'data/images/photos.json') if v.get('sha256')]
    ids=[v['id'] for v in manifest];items=[]
    for j in range(0,len(ids),4):
        chunk=manifest[j:j+4]
        pics=[image_path(v['id']) for v in chunk]
        assert all(filehash(p)==v['sha256'] for p,v in zip(pics,chunk))
        items.append(encode([p.read_bytes() for p in pics]))
        if j%160==0:print(j,'/',len(ids),flush=True)
    with INDEX.with_suffix('.tmp').open('wb') as f:np.savez(f,ids=np.asarray(ids),matrix=np.concatenate(items))
    INDEX.with_suffix('.tmp').replace(INDEX)
    save(ELEVEN/'detail.json',dict(sha256=filehash(INDEX),images=len(ids),model=SHA,dimension=384,pool='CLS · 65% 全帧 + 35% 中心裁切'))
if __name__=='__main__':
    check('--download' in sys.argv)
    if '--build' in sys.argv:build()
