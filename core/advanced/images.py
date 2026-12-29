"""Harvest only CC0 web JPEGs from the actual CMA snapshot for local CLIP inference."""
import gzip, json, concurrent.futures, re, threading, time, io, hashlib, os
from pathlib import Path
from PIL import Image
from .setup import ROOT, CACHE
DIR=CACHE/'images'
MANIFEST=ROOT/'data/images/photos.json'
local=threading.local()
def records():
    with gzip.open(ROOT/'data/raw/chinese_art.jsonl.gz') as f:
        for x in map(json.loads,f):
            web=(x.get('images') or {}).get('web')
            if x['share_license_status']!='CC0' or not web:continue
            u=web['url']
            if type(x['id']) is not int or not re.fullmatch(r'https://openaccess-cdn\.clevelandart\.org/[A-Za-z0-9._%+-]+/[A-Za-z0-9._%+-]+\.jpg',u):raise ValueError('不在开放馆藏清单内')
            yield dict(id=x['id'],number=x['accession_number'],url=u,license='CC0')
def validate(data):
    if len(data)>10_000_000:raise ValueError('文件过大')
    with Image.open(io.BytesIO(data),formats=['JPEG']) as im:
        if im.width*im.height>10_000_000:raise ValueError('像素过多')
        im.load()
        return dict(width=im.width,height=im.height,size=len(data),sha256=hashlib.sha256(data).hexdigest())
def alternate(r):
    with gzip.open(ROOT/'data/raw/chinese_art.jsonl.gz') as f:
        x=next(x for x in map(json.loads,f) if x['id']==r['id'] and x['share_license_status']=='CC0')
    for alt in (x.get('alternate_images') or []):
        u=((alt or {}).get('web') or {}).get('url','')
        if re.fullmatch(r'https://openaccess-cdn\.clevelandart\.org/[A-Za-z0-9._%+-]+/[A-Za-z0-9._%+-]+\.jpg',u):
            return dict(r,url=u,primary=r['url'],reason='主图返回 404，使用馆方同一作品的备用视图')
    return None

def image_path(i):
    alt=DIR/f"{i}_alt.jpg"
    return alt if alt.is_file() else DIR/f"{i}.jpg"

def get(r):
    import requests
    if 'primary' not in r and (DIR/f"{r['id']}_alt.jpg").is_file():r=alternate(r)
    p=DIR/(str(r['id'])+('_alt' if 'primary' in r else '')+'.jpg')
    if not hasattr(local,'session'):local.session=requests.Session()
    for attempt in range(3):
        try:
            if p.exists():
                data=p.read_bytes()
            else:
                time.sleep(.2)
                with local.session.get(r['url'],stream=True,allow_redirects=False,timeout=(9,30),headers={'User-Agent':'Museum-GraphRAG/1.0 (local educational search; CC0 collection)'}) as res:
                    if res.status_code==429:
                        time.sleep(max(15,min(90,int(res.headers.get('Retry-After','25')))))
                    if res.status_code==404 and 'primary' not in r:
                        alt=alternate(r)
                        if alt:return get(alt)
                    if res.status_code!=200:raise ValueError('HTTP '+str(res.status_code))
                    data=res.raw.read(10_000_001)
            meta=validate(data)
            if not p.exists():
                tmp=p.with_suffix('.partial')
                tmp.write_bytes(data);tmp.replace(p)
            return dict(r,**meta)
        except Exception as exc:
            err=type(exc).__name__ if not isinstance(exc,ValueError) else str(exc)[:65]
            if attempt<2:time.sleep(2**attempt)
    return dict(r,error=err)
def main():
    DIR.mkdir(exist_ok=True,parents=True)
    work=list(records())
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--download',action='store_true')
    a=parser.parse_args()
    if not a.download:
        old=json.loads(MANIFEST.read_bytes())
        assert len(old)==len(work)
        for t,r in zip(old,work):
            if 'error' not in t:
                assert t==dict(alternate(r) if 'primary' in t else r,**validate(image_path(r['id']).read_bytes()))
        print('核查通过',sum('error' not in x for x in old))
        return
    results=[]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for r in pool.map(get,work):
            results.append(r)
            if len(results)%100==0 or len(results)<=3:print('CC0',len(results),'/',len(work),'累计失败',sum('error' in i for i in results),r.get('error',''),flush=True)
    tmp=MANIFEST.with_suffix('.tmp')
    tmp.write_text(json.dumps(results,ensure_ascii=False,indent=1)+'\n')
    tmp.replace(MANIFEST)
    print('可用',sum('error' not in i for i in results),'/',len(work))
if __name__=='__main__':main()
