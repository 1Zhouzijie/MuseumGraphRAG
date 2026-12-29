"""Common read-only fingerprints. No evaluation or inference dependencies."""
from . import ROOT,DATA
from datetime import datetime
import json,gzip,hashlib,os,tempfile
def now():return datetime.now().astimezone().isoformat(timespec='seconds')
def read(p):return json.loads(p.read_bytes())
def records():
    with gzip.open(DATA) as f:return {r['id']:r for r in map(json.loads,f)}
def raw(value):return (json.dumps(value,ensure_ascii=False,indent=1)+'\n').encode()
def keep(f,v):
    if f.exists():
        if read(f)!=v:raise ValueError('已登记材料变化 '+f.name)
        return
    f.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=f.parent) as tmp:
        p=type(f)(tmp)/'writing';p.write_bytes(raw(v));os.link(p,f)
def sha(f):
    m=hashlib.sha256()
    with f.open('rb') as src:
        for chunk in iter(lambda:src.read(1024*1024),b''):m.update(chunk)
    return m.hexdigest()
def fingerprint(paths):return {str(p.relative_to(ROOT)):sha(p) for p in sorted(set(paths))}
def same(pins):
    for k,h in pins.items():
        p=ROOT/k
        if p.is_symlink() or not p.is_file() or not p.resolve().is_relative_to(ROOT) or sha(p)!=h:raise ValueError('版本不符 '+k)
def lock(path,files,**kw):
    if path.exists():
        a=read(path);same(a['files'])
        if set(a['files'])!={str(f.relative_to(ROOT)) for f in files} or any(a.get(k)!=v for k,v in kw.items()):raise ValueError('锁定内容变化')
    else:keep(path,dict(at=now(),files=fingerprint(files),**kw))
    return read(path)
