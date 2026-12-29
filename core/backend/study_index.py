"""An extra E5 metadata passage per object, shared by dense-only and hybrid retrieval."""
import hashlib, json
from .hybrid_index import Index, ROOT, Sparse, np
from scripts.phase2_setup import CACHE, digest
DEST=CACHE/'phase4-metadata.npz'
SPEC=ROOT/'data/retrieval/metadata-manifest.json'
def corpus():
    data={}
    for line in (ROOT/'data/curation/records/evidence.jsonl').read_text(encoding='utf8').splitlines():
        r=json.loads(line)
        exhibits=sorted({str(x['id']) for x in (r.get('exhibitions') or {}).get('current',[]) or [] if x.get('id')})
        data[r['id']]=dict(number=r['accession_number'],title=r['title_simplified'] or r['title_in_original_language'] or r['title'],
            shows=exhibits,culture=' / '.join(r['culture'] or []),url=r['url'])
    return data

def header(d):
    return f"馆藏号 {d['number']} {d['title']} 编目文化 {d['culture']} 正式展览编号 {' '.join(d['shows'])}"

def desc(data,index):
    return dict(corpus=hashlib.sha256(json.dumps(list(data.items()),ensure_ascii=False).encode()).hexdigest(),
                original=index.spec['vectors_sha256'],revision=index.spec['revision'],records=len(data),
                dim=384,index='phase4-metadata-v1')

def build():
    from pathlib import Path
    from tempfile import TemporaryDirectory
    data=corpus()
    index=Index()
    pairs=[(i,index.encoder.t.encode('passage: '+header(d)).ids[:192]) for i,d in data.items()]
    pairs.sort(key=lambda x:len(x[1]))
    vectors=[]
    for start in range(0,len(pairs),32):
        vectors.append(index.encoder.batch([a for _,a in pairs[start:start+32]]))
        if start%512==0:print(start,len(pairs),flush=True)
    m=np.concatenate(vectors)
    ids=np.asarray([i for i,_ in pairs])
    meta=desc(data,index)
    meta['sha256']=hashlib.sha256(m.tobytes()+ids.tobytes()).hexdigest()
    if SPEC.exists() and json.loads(SPEC.read_bytes())!=meta:raise ValueError('已有索引版本与本次重建不一致')
    with TemporaryDirectory(dir=CACHE) as tmp:
        tmpfile=Path(tmp)/'meta.npz'
        np.savez(tmpfile,m=m,ids=ids)
        tmpfile.replace(DEST)
    SPEC.write_text(json.dumps(meta,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('E5 metadata',meta)
    
class Pool:
    def __init__(self,index):
        self.index=index
        self.data=corpus()
        with np.load(DEST,allow_pickle=False) as nz:self.matrix,self.ids=nz['m'],nz['ids']
        signature=desc(self.data,index)
        signature['sha256']=hashlib.sha256(self.matrix.tobytes()+self.ids.tobytes()).hexdigest()
        if (signature!=json.loads(SPEC.read_bytes()) or set(self.ids)!=set(self.data)
            or self.matrix.shape!=(len(self.data),384) or not np.isfinite(self.matrix).all()):
            raise ValueError('第四阶段元数据向量索引不匹配')
        for r in map(json.loads,(ROOT/'data/curation/records/evidence.jsonl').read_text(encoding='utf8').splitlines()):
            self.data[r['id']]['credits']=' '.join('署名 '+(c.get('qualifier') or '')+' '+(c.get('description') or '') for c in r['creators'] if c.get('id'))
        self.bm=Sparse([dict(id=i,lead=header(self.data[i])+' '+d['lead'],body=d['body']) for i,d in index.docs.items()])
    def dense(self,text):
        vec=self.index.encoder.query(text)
        scores={}
        for m,ids in ((self.index.matrix,self.index.ids),(self.matrix,self.ids)):
            for i,x in zip(ids,np.einsum("ij,j->i",m,vec,optimize=False)):
                scores[int(i)]=max(scores.get(int(i),-2),float(x))
        return scores
if __name__=='__main__':build()
