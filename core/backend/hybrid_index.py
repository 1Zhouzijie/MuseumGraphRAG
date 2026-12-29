"""Version-locked bilingual text index, BM25 and exact cosine retrieval."""
import csv
from collections import Counter, defaultdict
import hashlib
import json
import math
import re
import sys
import tempfile
import threading
import unicodedata

from scripts.phase2_setup import CACHE, PATH, ROOT, MODEL, REV, verify, digest

DIR=ROOT/"data/curation"/"records"
INDEX=CACHE/"phase2-e5.npz"
SPEC=ROOT/"data/vectors"/"e5-manifest.json"
sys.path.insert(0,str(CACHE/"pydeps"))
import numpy as np
from tokenizers import Tokenizer
import onnxruntime as ort

MAX_LEN=192
NAME="multilingual-e5-small · INT8"
FORMAT="artwork-384-v1"
def rows(name):
    with (DIR/name).open(encoding="utf-8",newline="") as stream:
        return list(csv.DictReader(stream))

def docs():
    manifest=json.loads((DIR/"manifest.json").read_text(encoding="utf-8"))
    for name in ("evidence.jsonl","technique_map.csv","graph/vertices/ObjectType.csv"):
        if digest(DIR/name)!=manifest[name]:raise ValueError("导出指纹不一致 "+name)
    terms={r["original_id"]:r for r in rows("technique_map.csv")}
    types={r["name"]:r["name_zh"] for r in rows("graph/vertices/ObjectType.csv")}
    with (DIR/"evidence.jsonl").open(encoding="utf-8") as stream:
        for a in map(json.loads,stream):
            term=terms[" ".join(unicodedata.normalize("NFC",a["technique"]).split()).casefold()]
            title=" ".join(dict.fromkeys(v for v in [a["title_simplified"],a["title_in_original_language"],
                                                       a["title"],*a["alternate_titles"]] if v))
            lead=f"{title}. {types[a['type']]} {a['type']} {term['tags'].replace('|',' ')}. {a['technique']}."
            body=" ".join(str(a.get(k) or "") for k in ["description","did_you_know"]).strip()
            yield dict(id=a["id"],lead=lead,body=body,title=title,number=a["accession_number"],
                       description=a.get("description") or "",extra=a.get("did_you_know") or "",
                       medium=a["technique"],tags=term["tags"],aliases=a["alternate_titles"],
                       kind=a["record_type"],url=a["url"],type=types[a["type"]],culture=" ".join(a["culture"]))

def words(text):
    """English words + Chinese single characters/bigrams. Preserve positions across terms."""
    for term in re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+",unicodedata.normalize("NFKC",text).casefold()):
        if term.isascii():
            if len(term)>1 and term not in {"the","of","by","with","for","in","and","to","at","on","an","as","from","is","it"}:
                yield term
        else:
            yield from term
            for i in range(len(term)-1):yield term[i:i+2]

class Sparse:
    def __init__(self,records):
        self.postings=defaultdict(list)
        self.lengths={}
        for d in records:
            counts=Counter(words(d["lead"]+" "+d["body"]))
            self.lengths[d["id"]]=sum(counts.values())
            for term,f in counts.items(): self.postings[term].append((d["id"],f))
        self.avg=sum(self.lengths.values())/len(self.lengths)

    def scores(self,text):
        results=defaultdict(float)
        for word in sorted(set(words(text))):
            hits=self.postings.get(word,[])
            if not hits:continue
            idf=math.log(1+(len(self.lengths)-len(hits)+0.5)/(len(hits)+0.5))
            weight=0.15 if len(word)==1 else 1.0
            for i,f in hits:
                results[i]+=weight*idf*f*2.5/(f+1.5*(0.25+0.75*self.lengths[i]/self.avg))
        return dict(results)

class Encoder:
    def __init__(self):
        verify()
        self.t=Tokenizer.from_file(str(PATH/"tokenizer.json"))
        opts=ort.SessionOptions()
        opts.intra_op_num_threads=3
        opts.inter_op_num_threads=1
        self.s=ort.InferenceSession(str(PATH/"model_quantized.onnx"),sess_options=opts,providers=["CPUExecutionProvider"])
        self.pad=self.t.token_to_id("<pad>")
        self.bos=self.t.token_to_id("<s>")
        self.eos=self.t.token_to_id("</s>")
        self.lock=threading.Lock()

    def passages(self,d):
        prefix=self.t.encode("passage: "+d["lead"],add_special_tokens=False).ids[:88]
        tokens=self.t.encode(d["body"],add_special_tokens=False).ids
        step=MAX_LEN-2-len(prefix)
        offset=0
        while True:
            yield [self.bos]+prefix+tokens[offset:offset+step]+[self.eos]
            if offset+step>=len(tokens):break
            offset+=step-20

    def batch(self,items):
        ids=np.full((len(items),max(map(len,items))),self.pad,dtype=np.int64)
        mask=np.zeros_like(ids)
        for n,tokens in enumerate(items):
            ids[n,:len(tokens)]=tokens
            mask[n,:len(tokens)]=1
        with self.lock:
            data=self.s.run(None,{"input_ids":ids,"attention_mask":mask,"token_type_ids":np.zeros_like(ids)})[0]
        avg=(data*mask[:,:,None].astype("float32")).sum(1)/mask.sum(1,keepdims=True).astype("float32")
        return avg/np.maximum(np.linalg.norm(avg,axis=1,keepdims=True),1e-8)

    def query(self,text):
        encoded=self.t.encode("query: "+text,add_special_tokens=False).ids
        return self.batch([[self.bos]+encoded[:MAX_LEN-2]+[self.eos]])[0]

def signature(records):
    reference=json.dumps([[a["id"],a["lead"],a["body"]] for a in records],ensure_ascii=False).encode()
    return dict(model=MODEL,revision=REV,shape=FORMAT,max_tokens=MAX_LEN,
                manifest=digest(DIR/"manifest.json"),corpus=hashlib.sha256(reference).hexdigest(),
                records=len(records),with_body=sum(bool(a["body"]) for a in records),
                with_description=sum(bool(a["description"]) for a in records),
                overlap=20,dimensions=384,metric="cosine",aggregation="max per artwork")

def build():
    model=Encoder()
    records=list(docs())
    ordered=sorted(((a["id"],tokens) for a in records for tokens in model.passages(a)),key=lambda x:len(x[1]))
    meta=signature(records)
    meta.update(chunks=len(ordered))
    print("正在编码",len(records),"件作品",len(ordered),"段文本",flush=True)
    matrices=[]
    for i in range(0,len(ordered),12):
        matrices.append(model.batch([e for k,e in ordered[i:i+12]]))
        if i%300==0:print("已处理",min(i+12,len(ordered)),flush=True)
    data=np.concatenate(matrices)
    if not np.all(np.isfinite(data)) or not np.allclose(np.linalg.norm(data,axis=1),1,atol=1e-5):
        raise ValueError("向量归一化失败")
    meta["vectors_sha256"]=hashlib.sha256(data.tobytes()).hexdigest()
    with tempfile.TemporaryDirectory(dir=CACHE) as folder:
        from pathlib import Path
        f=Path(folder)/"index.npz"
        np.savez(f,matrix=data,ids=np.asarray([k for k,e in ordered]),spec=json.dumps(meta))
        f.replace(INDEX)
    SPEC.write_text(json.dumps(meta,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(meta,ensure_ascii=False,indent=2))

class Index:
    def __init__(self):
        self.encoder=Encoder()
        records=list(docs())
        self.docs={d["id"]:d for d in records}
        self.sparse=Sparse(records)
        if not INDEX.exists():raise ValueError("请先执行 python3 -B -m backend.hybrid_index")
        with np.load(INDEX,allow_pickle=False) as data:
            self.spec=json.loads(data["spec"].item())
            self.matrix,self.ids=data["matrix"],data["ids"]
        order=sorted(((a["id"],len(p)) for a in records for p in self.encoder.passages(a)),
                     key=lambda item:item[1])
        if (any(self.spec.get(k)!=v for k,v in signature(records).items())
            or self.matrix.shape!=(self.spec.get("chunks"),384) or len(self.ids)!=len(self.matrix)
            or not np.array_equal(self.ids,[key for key,size in order])
            or self.spec["vectors_sha256"]!=hashlib.sha256(self.matrix.tobytes()).hexdigest()):
            raise ValueError("图谱、向量索引不一致，请重建")
    def vector(self,text):
        sim=np.einsum("ij,j->i",self.matrix,self.encoder.query(text),optimize=False)
        if not np.isfinite(sim).all():raise ValueError("相似度异常")
        ranked={}
        for i,k in enumerate(self.ids):
            ranked[int(k)]=max(ranked.get(int(k),-1.0),float(sim[i]))
        return ranked

if __name__=="__main__":build()
