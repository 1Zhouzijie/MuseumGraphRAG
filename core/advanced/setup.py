"""Download pinned ONNX models. No remote code, new files are verified before use."""
from pathlib import Path
import concurrent.futures as cf
import subprocess, hashlib, json, os, sys, tempfile

ROOT=Path(__file__).resolve().parents[1]
CACHE=ROOT/'.runtime'/'advanced'
MODELS=json.loads((ROOT/'advanced/models.json').read_bytes())

def filehash(f):
    h=hashlib.sha256()
    with f.open('rb') as fd:
        for chunk in iter(lambda:fd.read(1048576),b''): h.update(chunk)
    return h.hexdigest()
def valid(p,m):
    if not p.is_file() or p.stat().st_size != m['size']:return False
    if m['sha256']:return filehash(p)==m['sha256']
    return hashlib.sha1(f'blob {m["size"]}\0'.encode()+p.read_bytes()).hexdigest()==m['git']

def fetch(arg):
    k,n,download=arg
    m=MODELS[k];meta=m['files'][n]; path=CACHE/k/Path(n).name
    if valid(path,meta):return
    if not download:raise ValueError('缺少模型或校验失败 '+n)
    path.parent.mkdir(parents=True,exist_ok=True)
    url=f"https://huggingface.co/{m['repo']}/resolve/{m['revision']}/{n}"
    temp=path.with_suffix(path.suffix+'.tmp')
    print('获取',k,n,meta['size'],flush=True)
    if temp.exists() and temp.stat().st_size>=meta['size']:temp.unlink()
    if not valid(temp,meta):
        subprocess.run(['curl','-fsSL','--proto','=https','--proto-redir','=https','--retry','4','--retry-delay','4','--connect-timeout','20','--max-time','3600','--speed-time','90','--speed-limit','100','-C','-','-o',str(temp),url],check=True)
    if not valid(temp,meta):raise ValueError('模型指纹不一致 '+n)
    temp.replace(path)
    print('已核验',k,n,flush=True)

def setup(download=False):
    with cf.ThreadPoolExecutor(4) as ex:
        list(ex.map(fetch,[(k,n,download) for k,m in MODELS.items() for n in m['files']]))
if __name__=='__main__':
    setup('--download' in sys.argv)
    print("本地模型均已核验")
