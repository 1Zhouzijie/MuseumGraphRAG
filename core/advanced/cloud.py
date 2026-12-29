"""Budgeted requests, content-addressed replay and local-only mode."""
import sqlite3, time, threading, json, os, hashlib
from pathlib import Path
from backend.model import Flash, Unavailable, key_from_env, MODEL, STATE
from .setup import CACHE

LIMIT=10_000_000
def encode(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
def digest(x):
    return hashlib.sha256(encode(x)).hexdigest()
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+f'.{os.getpid()}.{threading.get_ident()}.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
    tmp.replace(path)
def read(p):return json.loads(Path(p).read_bytes())

class LocalBudget(Flash):
    def reserve(self,stage,amount):
        if amount<=0 or type(amount)!=int:raise ValueError('预算参数无效')
        with sqlite3.connect(self.path,timeout=18) as db:
            db.execute("BEGIN IMMEDIATE")
            used=db.execute('SELECT coalesce(sum(cost),0) FROM calls').fetchone()[0]
            if used+amount>LIMIT:raise Unavailable('累计费用上限不足，未发送本次请求')
            return db.execute("""INSERT INTO calls(created,stage,cost,state)
                 VALUES(?,?,?,'reserved')""",(int(time.time()),'v58_'+stage,amount)).lastrowid
    def budget(self):
        return dict(super().budget(),limit=LIMIT/1e6)

class Gateway:
    """Only lab runs persist public prompts. Replay must match model and actual message."""
    locks=[threading.Lock() for _ in range(71)]
    def __init__(self,mode='local',folder=None,flash=None):
        assert mode in ('local','live','replay')
        self.mode=mode
        self.folder=folder
        self.flash=flash or LocalBudget(key_from_env() if mode=='live' else None)
    @property
    def enabled(self):return self.mode!='local'
    def call(self,kind,prompt,data,limit,trace):
        if not self.enabled:raise Unavailable('本地模式')
        spec=dict(model=MODEL,temperature=0,task=kind,system=prompt,data=data,limit=limit)
        h=digest(spec)
        p=self.folder/(h+'.json') if self.folder else None
        with self.locks[int(h[:6],16)%len(self.locks)]:
            if p and p.is_file():
                row=read(p)
                if digest(row['spec'])!=h or digest(row['result'])!=row['result_sha']:raise ValueError('模型缓存记录不符')
                trace.append(dict(row['usage'],cache=True,signature=h,cost_upper_cny=0))
                return row['result']
            if self.mode=='replay':raise Unavailable('未找到相同输入的模型归档')
            log=[]
            try:
                result=self.flash.call(kind,prompt,data,limit,log)
            finally:
                trace.extend(dict(c,signature=h,cache=False) for c in log)
            if p:save(p,dict(spec=spec,result=result,result_sha=digest(result),usage=log[0]))
            return result

