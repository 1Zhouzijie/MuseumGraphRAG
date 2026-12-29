"""Materialize local mask evidence. Separate TuGraph graph, no writes to the original graph."""
from . import CACHE,ROOT,B
from .reserve import keep,files
from studio.overlay import spec,audit,model,Database,post,graph_counts,import_files
from studio.data import nodes
from advanced.setup import filehash
from advanced.cloud import save,read,digest
from collections import Counter,defaultdict
from pathlib import Path
import tempfile,hashlib,base64,zlib,sys,csv,shutil,re,json,threading,fcntl
NAME='cma_regions'
LABEL='Museum-Regions'
DIR=B/'projection'
STORE=B/'masks/regions.jsonl'
LOCK=STORE.parent/'regions-manifest.json'
ALIGN={'bowl':'碗盘','plate':'碗盘','vase':'瓶罐','jar':'瓶罐','cup':'杯壶','teapot':'杯壶','box':'方盒','mirror':'镜','pendant':'挂件','statue':'雕像',
       'figure':'人物','animal':'动物','bird':'鸟','fish':'动物','dragon':'龙纹','flower':'花卉','tree':'树木','mountain':'山水','house':'建筑','boat':'舟船','inscription':'文字'}
def rawmask(region):
    raw=zlib.decompress(base64.b64decode(region['mask'],validate=True))
    if len(raw)!=2048 or hashlib.sha256(raw).hexdigest()!=region['mask_sha']:raise ValueError('区域掩膜异常')
    return raw
def validate_row(r):
    assert isinstance(r['regions'],list) and len(r['regions'])<=4 and len(r['regions'])+len(r['omitted'])==max(r['detected'],1)
    for k,item in enumerate(r['regions']):
        a,b,c,d=item['box'];assert 0<=a<c<=1 and 0<=b<d<=1
        assert .00399<=item['area']<=.99201 and item['quality']>=.51999 and item['stability']>=.44999
        if item['score'] is None:assert item['word']=='center'
        else:assert item['score']>=.21999
        raw=rawmask(item)
        assert abs(sum(bin(m).count('1') for m in raw)/16384-item['area'])<.000001
        assert all(type(v)==int and 0<=v<=255 for v in item['median'])
def policy():
    return hashlib.sha256((ROOT/'frontier/detect.py').read_bytes()+(B/'models.json').read_bytes()).hexdigest()
def gallery():
    return [r for r in read(ROOT/'data/images/photos.json') if r.get('sha256')]
def v11():
    f=ROOT/'data/vision/observations.jsonl'
    assert filehash(f)==read(f.parent/'observations-manifest.json')['sha256']
    return {r['id']:r for r in map(json.loads,f.read_bytes().splitlines())}
def link(r,o):
    item=dict(r)
    i=r['id'];assert o['sha256']==r['sha256'] and o['id']==i
    item['view']='v'+str(i)+'_'+r['sha256'][:20]
    for j,z in enumerate(item['regions']):
        z['uid']='r'+str(i)+'_'+str(j+1)+'_'+z['mask_sha'][:12]
        tag=ALIGN.get(z['word'])
        matches=[f for f in ('shape','motif') if tag and o[f]==tag]
        z['agreement']=[dict(kind=k,title=o[k],uid=digest([k,o[k]])[:20]) for k in matches]
    return item
def assemble():
    if LOCK.exists():return check()
    STORE.parent.mkdir(parents=True,exist_ok=True)
    records=gallery();group=v11();sig=policy()
    tmp=STORE.with_suffix('.tmp')
    stats=Counter();discard=Counter();words=Counter()
    with tmp.open('w') as f:
        for x in records:
            i=x['id'];r=read(CACHE/f'proposals/{i}.json')
            assert r['sha256']==x['sha256'] and r['id']==i and r['policy']==sig
            assert [r['width'],r['height']]==[x['width'],x['height']]
            validate_row(r)
            z=link(r,group[i]);regs=r['regions']
            stats['gallery']+=1;stats['boxes']+=r['detected'];stats['masks']+=len(regs)
            stats['detected_views']+=int(r['detected']>0)
            stats['detected_masks']+=sum(v['score'] is not None for v in regs)
            stats['covered']+=int(bool(regs));stats['box_covered']+=int(any(v['score'] is not None for v in regs))
            stats['agreements']+=sum(len(v['agreement']) for v in regs)
            stats['aligned_views']+=int(any(v['agreement'] for v in regs))
            stats['fallback']+=int(r['detected']==0);stats['blank']+=int(not regs)
            discard.update(r['omitted']);words.update([v['label'] for v in regs])
            f.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
    assert stats['gallery']==2516 and stats['masks']+sum(discard.values())==stats['boxes']+stats['fallback']
    tmp.replace(STORE)
    keep(LOCK,dict(policy=sig,sha256=filehash(STORE),stats=dict(stats),discard=dict(discard),words=dict(words),
      method='每幅图片以固定词表检测，候选最多 4 个。分割结果按面积、模型质量、稳定度、框内覆盖和重复性过滤。中心提示仅在零检测时使用，不计入自动检出。交叉标记只连接同一作品上与第十一阶段已经相符的形状或题材。'))
    print(dict(stats));return check()
def check():
    meta=read(LOCK)
    if meta['policy']!=policy() or meta['sha256']!=filehash(STORE):raise ValueError('全库特征指纹变化')
    rows={r['id']:r for r in map(json.loads,STORE.read_bytes().splitlines())}
    assert [r['id'] for r in gallery()]==list(rows)
    assert sum(len(v['regions']) for v in rows.values())==meta['stats']['masks']
    return rows
def projection():
    defs=[spec('WorkRef',['artid','accession']),spec('ViewAsset',['uid','sha256','resolution']),
        spec('VisualRegion',['uid','rect','extent','mask_hash','fraction','stability','quality']),
        spec('RegionTag',['uid','title']),spec('VisualCue',['uid','kind','title']),
        spec('HAS_VIEW',['license'],'WorkRef','ViewAsset'),spec('HAS_REGION',['origin'],'ViewAsset','VisualRegion'),
        spec('DETECTS',['score'],'VisualRegion','RegionTag'),spec('AGREES_WITH',['origin'],'VisualRegion','VisualCue')]
    tab=defaultdict(list);art=nodes('Artwork');lex={};cues={}
    for i,r in check().items():
        validate_row(r);v=r['view']
        tab['WorkRef'].append([i,art[str(i)]['accession_number']])
        tab['ViewAsset'].append([v,r['sha256'],str(r['width'])+'x'+str(r['height'])])
        tab['HAS_VIEW'].append([i,v,'CC0'])
        for z in r['regions']:
            rid=z['uid'];word=z['word']
            tab['VisualRegion'].append([rid,' '.join(map(str,z['box'])),' '.join(map(str,z['bounds'])),z['mask_sha'],str(z['area']),str(z['stability']),str(z['quality'])])
            tab['HAS_REGION'].append([v,rid,'GROUNDING_DINO_SAM21' if z['score'] is not None else 'CENTER_SAM21'])
            if z['score'] is not None:
                lex[word]=[word,z['label']]
                tab['DETECTS'].append([rid,word,str(z['score'])])
            for link0 in z['agreement']:
                h=link0['uid'];cues[h]=[h,link0['kind'],link0['title']]
                tab['AGREES_WITH'].append([rid,h,'SAME_VIEW_QWEN3VL_COMPATIBLE'])
    tab['RegionTag']=list(lex.values());tab['VisualCue']=list(cues.values())
    return defs,tab
def export():
    defs,tab=projection();counts=[0,0];checks={}
    if (DIR/'fingerprint.json').exists():return check_files()
    for s,f in defs:
        rows=tab[s['label']];cols=f['columns'];v=int(s['type']=='EDGE');counts[v]+=len(rows)
        assert rows and len({tuple(r[:1+v]) for r in rows})==len(rows)
        assert all(len(r)==len(cols) and all(t!='' and t!=None for t in r) for r in rows)
        p=DIR/f['path'];p.parent.mkdir(parents=True,exist_ok=True)
        with p.open('w',encoding='utf8',newline='') as h:
            w=csv.writer(h,lineterminator='\n');w.writerow(cols);w.writerows(rows)
        checks[f['path']]=filehash(p)
    keep(DIR/'files.json',dict(files=[f for s,f in defs]))
    keep(DIR/'schema.json',dict(schema=[s for s,f in defs],files=[f for s,f in defs]))
    keep(DIR/'fingerprint.json',dict(name=NAME,counts=counts,inputs=checks))
    print('已核对投影',counts)
def check_files():
    for path,sig in read(DIR/'fingerprint.json')['inputs'].items():
        if filehash(DIR/path)!=sig:raise ValueError('导入表校验异常')
def runner(password):
    token=post('/login',dict(user='admin',password=password))['jwt']
    def run(q):
        rows=post('/cypher',dict(graph=NAME,script=q),token)['result']
        if not isinstance(rows,list):raise ValueError('图查询结果不完整')
        return rows
    return run
def online(create=False):
    check_files();defs,rows=projection()
    assert read(DIR/'schema.json')==dict(schema=[s for s,f in defs],files=[f for s,f in defs])
    assert read(DIR/'files.json')==dict(files=[f for s,f in defs])
    base=Database('cma_catalogue');before=base.totals()
    assert before==[6577,20882]
    def inventory():return {r[0]:r for r in base.run('CALL dbms.graph.listGraphs()')}
    if NAME not in inventory():
        if not create:raise ValueError('缺少区域图')
        base.run(f"CALL dbms.graph.createGraph('{NAME}','{LABEL}',1)")
    if LABEL not in str(inventory()[NAME]):raise ValueError('图归属不一致')
    q=runner(base.password);counts=read(DIR/'fingerprint.json')['counts'];current=list(graph_counts(q))
    empty=current==[0,0]
    if (empty and not create) or (not empty and current!=counts):raise ValueError('独立图库已有其他内容，停止')
    model(q,[s for s,f in defs],create=empty)
    if empty:
        with tempfile.TemporaryDirectory(prefix='cma-region-',dir='/tmp') as tmp:
            p=Path(tmp).resolve()
            shutil.copytree(DIR/'graph',p/'graph');shutil.copyfile(DIR/'files.json',p/'files.json')
            for name,h in read(DIR/'fingerprint.json')['inputs'].items():assert filehash(p/name)==h
            if graph_counts(q)!=(0,0):raise RuntimeError('导入前图已改变，停止')
            import_files(p,base.password,NAME)
    assert list(graph_counts(q))==counts and base.totals()==before
    info=dict(graph=NAME,base=before,counts=counts,checks=audit(q,defs,rows))
    keep(DIR/'audit.json',info)
    print(NAME,counts,'已核对所有属性和关系端点，旧图',before)
class RegionDB:
    def __init__(self):
        self.password=Database('cma_catalogue').password
        self.lock=threading.Lock();self.run=runner(self.password);self.graph=NAME
        if list(graph_counts(self.query))!=read(DIR/'audit.json')['counts']:raise ValueError('实库内容有变化')
    def query(self,s):
        if not re.fullmatch(r'MATCH [a-zA-Z0-9_ .,:()\[\]<>\-=]+',s):raise ValueError('只允许带数字的只读模板')
        try:return self.run(s)
        except RuntimeError as err:
            if not any(w in str(err) for w in ('401','403')):raise
            with self.lock:self.run=runner(self.password)
            return self.run(s)
    def lookup(self,ids,rows,log):
        assert ids and len(ids)<=20 and all(type(i)==int and i in rows for i in ids)
        start=f'MATCH (w:WorkRef)-[v:HAS_VIEW]->(p:ViewAsset)-[r:HAS_REGION]->(b:VisualRegion)'
        tail=f' WHERE w.artid IN {sorted(set(ids))} RETURN w.artid,p.uid,b.uid,'
        queries=[start+tail+'b.mask_hash,b.rect,b.fraction,b.quality,r.origin',
                 start+'-[u:DETECTS]->(d:RegionTag)'+tail+'d.uid,d.title,u.score',
                 start+'-[g:AGREES_WITH]->(c:VisualCue)'+tail+'c.uid,c.kind,c.title']
        expected=[[],[],[]]
        for i in sorted(set(ids)):
            for z in rows[i]['regions']:
                key=[i,rows[i]['view'],z['uid']]
                expected[0].append(key+[z['mask_sha'],' '.join(map(str,z['box'])),str(z['area']),str(z['quality']),'GROUNDING_DINO_SAM21' if z['score'] is not None else 'CENTER_SAM21'])
                if z['score'] is not None:expected[1].append(key+[z['word'],z['label'],str(z['score'])])
                expected[2].extend(key+[a['uid'],a['kind'],a['title']] for a in z['agreement'])
        found=[]
        for q,items in zip(queries,expected):
            records=self.query(q)
            if sorted(records)!=sorted(items):raise ValueError('区域投影与掩膜证据不一致')
            log.append(dict(graph=NAME,script=q,rows=len(records)));found.append(sorted(records))
        return found
if __name__=='__main__':
    with open(__file__,'rb') as guard:
        fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if '--export' in sys.argv:assemble();export()
        if '--import-empty' in sys.argv or '--verify' in sys.argv:online('--import-empty' in sys.argv)

