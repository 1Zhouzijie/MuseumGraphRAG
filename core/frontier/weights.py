"""Download two fixed public checkpoints. Loading never contacts a model hub."""
from . import CACHE, B
from concurrent.futures import ThreadPoolExecutor
import json,sys,subprocess,hashlib
MODELS=CACHE/'models'
def verify(p,attrs):
    if not p.is_file() or p.stat().st_size!=attrs['size']:return False
    s=attrs['digest']
    h=hashlib.sha256() if len(s)==64 else hashlib.sha1(('blob %d\0'%attrs['size']).encode())
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
    return h.hexdigest()==s
def check(download=False,high=False):
    config=json.loads((B/('index/encoder.json' if high else 'models.json')).read_text())
    def get(job):
        n,k,attrs=job
        p=MODELS/n/k
        if verify(p,attrs):return
        if not download or p.exists():raise ValueError('缺少文件或指纹不一致 '+str(p))
        p.parent.mkdir(parents=True,exist_ok=True)
        dst=p.with_name(k+'.part')
        link='https://huggingface.co/{repo}/resolve/{rev}/'.format(**config[n])+k
        if not verify(dst,attrs):
            cmd=['curl','--proto','=https','--proto-redir','=https','-fsSL','--retry','4','--retry-delay','4','--connect-timeout','20','--speed-time','90','--speed-limit','100','--max-time','3500','-o',str(dst),link]
            if dst.is_file() and dst.stat().st_size<attrs['size']:
                if subprocess.run(cmd[:-1]+['-C','-',link]).returncode:subprocess.run(cmd,check=True)
            else:subprocess.run(cmd,check=True)
        if not verify(dst,attrs):raise ValueError('下载校验未通过 '+k)
        dst.replace(p)
        print('已核对',n,k,flush=True)
    jobs=[(n,k,v) for n,r in config.items() for k,v in r['files'].items()]
    with ThreadPoolExecutor(4) as t:list(t.map(get,sorted(jobs,key=lambda r:-r[-1]['size'])))
if __name__=='__main__':
    check('--download' in sys.argv)
    if '--high' in sys.argv:check('--download' in sys.argv,True)
    print('视觉模型核验完成')
