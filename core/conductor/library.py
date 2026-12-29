"""Retrieval over the official catalogue. No questions, labels or past QA are indexed."""
from . import A, DATA, ROOT
from .fixed import sha, read, keep, records
from advanced.models import pairs
from backend.hybrid_index import np, Encoder, Index, Sparse, MAX_LEN, MODEL, REV
from scripts.clean_text import plain_text
from collections import Counter,defaultdict
from functools import lru_cache
import re, hashlib, json, unicodedata, tempfile

META=A/'index/catalogue.json'
MATRIX=META.with_name('passages.npz')
def fields(r):
    yield '题名',plain_text(r['title'])
    for t in (r['alternate_titles'] or []):yield '别题',plain_text(t)
    for k,label in [('description','简介'),('did_you_know','趣闻')]:
        if r[k]:yield label,plain_text(r[k])
    for key,sub,label in [('inscriptions','inscription','题记'),('provenance','description','流传'),('citations','citation','书目')]:
        for x in r[key]or ():
            if x.get(sub):yield label,plain_text(x[sub])
def rows(d):
    return [(i,k,t)for i,r in sorted(d.items())for k,t in fields(r)if t]
def stamp(texts):return hashlib.sha256(json.dumps(texts,ensure_ascii=False).encode()).hexdigest()
def build():
    if META.exists():
        assert sha(MATRIX)==read(META)['npz'];return
    d=records();texts=rows(d);enc=Encoder()
    tokens=sorted([(j,s)for j,(i,k,t) in enumerate(texts)if k in ('简介','趣闻')
        for s in enc.passages({'lead':'','body':t})],key=lambda x:len(x[1]))
    print(len(d),'件，',len(texts),'条可查原文。',len(tokens),'段单独编码。',flush=True)
    data=[]
    for offset in range(0,len(tokens),12):
        data.append(enc.batch([s for j,s in tokens[offset:offset+12]]))
        if not offset%480:print(offset,flush=True)
    matrix=np.concatenate(data)
    assert np.allclose(np.linalg.norm(matrix,axis=1),1,atol=1.e-5)
    META.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=META.parent)as tmp:
        f=type(META)(tmp)/'index.npz'
        np.savez_compressed(f,matrix=matrix,pos=np.asarray([j for j,s in tokens]))
        f.replace(MATRIX)
    keep(META,dict(records=len(d),fields=dict(Counter(k for i,k,t in texts)),texts=len(texts),paragraphs=len(tokens),sha=stamp(texts),
        model=MODEL,revision=REV,max_tokens=MAX_LEN,dimensions=matrix.shape[1],npz=sha(MATRIX),raw=sha(DATA),legacy=sha(ROOT/'data/vectors/e5-manifest.json')))
def fold(x):
    return ' '.join(unicodedata.normalize('NFKC',x).casefold().split())
def order(scores):return sorted(scores,key=lambda i:(-scores[i],i))
def window(t,q,n=480):
    at=fold(t).find(fold(q))
    if at<0 and len(t)>n:
        terms=set(re.findall(r'[a-z]{3,}',fold(q)))
        at=max(range(0,len(t),n//2),key=lambda j:len(terms&set(re.findall(r'[a-z]{3,}',fold(t[j:j+n])))))
    start=max(0,min(max(0,len(t)-n),at-80))
    return t[start:start+n]
class Library:
    def __init__(self,d,base=None):
        self.d=d;self.base=base or Index()
        self.rows=rows(d);meta=read(META)
        if not (meta['sha']==stamp(self.rows) and meta['npz']==sha(MATRIX) and sha(DATA)==meta['raw'] and
                meta['legacy']==sha(ROOT/'data/vectors/e5-manifest.json') and set(self.base.docs)==set(d)):
            raise ValueError('全文索引或数据版本不符')
        with np.load(MATRIX,allow_pickle=False) as f:self.matrix,self.pos=f['matrix'],f['pos']
        self.lower=[fold(t)for i,k,t in self.rows]
        self.lexical=Sparse(dict(id=j,lead='',body=t)for j,(i,k,t)in enumerate(self.rows))
        self.numbers={x['accession_number'].lower():i for i,x in d.items()}
        self.description={i:t for i,k,t in self.rows if k=='简介'}
    @lru_cache(maxsize=384)
    def retrieve(self,query,mode='blend',scope='all',depth=12):
        """One ranked list per channel and artwork, followed by bounded cross-encoding."""
        if mode not in ('literal','blend','dense','lexical') or scope not in ('all','body','catalog') or not 1<=depth<=24:
            raise ValueError('无效的检索策略')
        query=query.strip()
        if not 1<=len(query)<=360:raise ValueError('无效的检索长度')
        focus=fold(query);hit=defaultdict(list);text={};ranks={}
        def allowed(k):return scope=='all' or (k in ('简介','趣闻'))==(scope=='body')
        for j,(i,k,t) in enumerate(self.rows):
            if allowed(k) and focus in self.lower[j]:
                pos=t.casefold().find(query.casefold())
                if pos>=0:
                    match=t[pos:pos+len(query)]
                    if match.casefold()==query.casefold():hit[i].append((k,match))
        if mode!='literal':
            def combine(name,scores):
                best={}
                for j in order(scores):
                    i,k,t=self.rows[j]
                    if allowed(k) and i not in best:
                        best[i]=scores[j];text.setdefault(i,(k,t))
                ranks[name]=order(best)
            if mode!='dense':combine('BM25',self.lexical.scores(query))
            if mode!='lexical':
                v=self.base.encoder.query(query)
                def product(matrix):return np.einsum('ij,j->i',matrix,v,optimize=False)
                def maximum(values,keys):
                    best={}
                    for ix,k in enumerate(keys):
                        k=int(k);best[k]=max(best.get(k,-2.),float(values[ix]))
                    return best
                if scope!='catalog':combine('E5原文',maximum(product(self.matrix),self.pos))
                if scope!='body':ranks['E5编目']=order(maximum(product(self.base.matrix),self.base.ids))
        fused=defaultdict(float)
        for group in ranks.values():
            for n,i in enumerate(group[:64],1):fused[i]+=1/(12+n)
        for i in hit:fused[i]+=1.
        proposals=order(fused)[:depth]
        def snippet(i):
            r=self.d[i]
            return text.get(i,('简介',self.description[i])if i in self.description else ('题名',plain_text(r['title'])))
        def pairtext(i):
            k,t=snippet(i)
            return plain_text(self.d[i]['title'])[:90]+' '+window(t,query)
        # Exact source lookup is deterministic. Invoke reranking only for soft matches.
        logits={}
        if mode!='literal' and not hit and proposals:
            logits=dict(zip(proposals,pairs('rank').predict([(query,pairtext(i))for i in proposals])))
            for n,i in enumerate(order(logits),1):fused[i]+=2.8/(4+n)
            proposals=order({i:fused[i] for i in proposals})
        cards=[]
        for i in proposals:
            k,t=snippet(i)
            if i in hit:k,t=hit[i][0]
            cards.append(dict(i=i,field=k,quote=t if i in hit else window(t,query,320),exact=bool(i in hit),
                              score=round(fused[i],6),ce=round(logits[i],5)if i in logits else None))
        return dict(cards=cards,exact={i:list(dict.fromkeys(v))for i,v in hit.items()},channels={k:v[:5]for k,v in ranks.items()})
if __name__=='__main__':build();print(read(META))
