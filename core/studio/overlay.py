"""Two disposable, versioned TuGraph projections. Existing databases have no write path."""
from pathlib import Path
from . import ROOT,NINE,ELEVEN
from .data import nodes,facts,read,save,digest,Counter,defaultdict
from advanced.setup import filehash
from backend.graph import Database
from scripts.verify_persistent import post
from scripts.import_persistent import import_files,graph_counts
from scripts.phase_graph import model
import tempfile,csv,shutil,threading,os,re,sys,fcntl
SCOPES={9:('cma_identity','Museum-Identity',NINE),11:('cma_visual','Museum-Visual',ELEVEN)}
def spec(name,fields,src='',dst=''):
    props=[dict(name=f,type=('INT64' if f in ('artid','cid','number_id','evidence_count') else 'STRING')) for f in fields]
    s=dict(label=name,type='EDGE' if src else 'VERTEX',properties=props)
    if src:
        s.update(constraints=[[src,dst]])
        fields=['SRC_ID','DST_ID']+fields
    else:s.update(primary=fields[0])
    f=dict(label=name,path='graph/'+name+'.csv',format='CSV',header=1,columns=fields)
    if src:f.update(SRC_ID=src,DST_ID=dst)
    return s,f
def fusion():
    d=read(NINE/'resolution/alignment.json');pr=read(NINE/'resolution/profiles.json')
    leads=[r for r in read(NINE/'resolution/authority.json') if r['eligible']]
    spec0=[spec('WorkRef',['artid','accession']),spec('TextAnchor',['uid','canonical','term','kind']),
           spec('EntityGroup',['uid','title','kind']),spec('AuthorityName',['cid','zh','english']),
           spec('HAS_MENTION',['origin','surface'],'WorkRef','TextAnchor'),spec('GROUP_MEMBER',['basis'],'TextAnchor','EntityGroup'),
           spec('IDENTITY_LEAD',['basis'],'TextAnchor','AuthorityName')]
    rows=defaultdict(list);av=nodes('Artwork')
    keys=set(d['mapping'])|{r['key'] for r in leads}
    work={i for k in keys for i in pr[k]['ids']}
    for i in sorted(work):rows['WorkRef'].append([i,av[str(i)]['accession_number']])
    for key in sorted(keys):
        r=pr[key];rows['TextAnchor'].append([digest(key)[:24],key,r['name'],r['kind']])
    for key,c in sorted(d['clusters'].items()):rows['EntityGroup'].append([key,c['name'],c['kind']])
    ids=set()
    for r in leads:
        if r['creator'] not in ids:
            ids.add(r['creator']);rows['AuthorityName'].append([r['creator'],r['zh'],r['name']])
        rows['IDENTITY_LEAD'].append([digest(r['key'])[:24],r['creator'],'BILINGUAL_NAME_ONLY'])
    for f in facts():
        if f['key'] in keys and f['rel'].startswith('MENTIONS_'):
            rows['HAS_MENTION'].append([f['artwork_id'],digest(f['key'])[:24],f['field'],f['surface']])
    for k,target in sorted(d['mapping'].items()):
        rows['GROUP_MEMBER'].append([digest(k)[:24],target,'TYPED_COMPLETE_LINK'])
    return spec0,rows
def vision():
    meta=read(ELEVEN/'observations-manifest.json')
    assert filehash(ELEVEN/'observations.jsonl')==meta['sha256']
    import json
    av=nodes('Artwork');labels={}
    spec0=[spec('WorkRef',['artid','accession']),spec('ViewAsset',['uid','detail','policy']),
           spec('VisualCue',['uid','kind','title']),spec('HAS_VIEW',['license'],'WorkRef','ViewAsset'),
           spec('VLM_SUGGESTS',['origin'],'ViewAsset','VisualCue')]
    rows=defaultdict(list)
    for r in map(json.loads,(ELEVEN/'observations.jsonl').read_bytes().splitlines()):
        i=r['id'];uid='v'+str(i)+'_'+r['sha256'][:20]
        rows['WorkRef'].append([i,av[str(i)]['accession_number']])
        rows['ViewAsset'].append([uid,r['detail'],meta['policy']])
        rows['HAS_VIEW'].append([i,uid,'CC0'])
        for kind in ('kind','shape','motif','color'):
            if r[kind] in ['不确定','其他']:continue
            key=digest([kind,r[kind]])[:20]
            labels[key]=[key,kind,r[kind]]
            rows['VLM_SUGGESTS'].append([uid,key,'QWEN3_VL_PIXEL_ONLY'])
    rows['VisualCue']=list(labels.values())
    return spec0,rows
def export(n):
    defs,rows=(fusion if n==9 else vision)()
    parent=SCOPES[n][2]/'projection'
    inputs={};count=[0,0]
    for s,f in defs:
        table=rows[s['label']]
        assert table and len(table)==len({tuple(x[:1 if s['type']=='VERTEX' else 2]) for x in table})
        p=parent/f['path'];p.parent.mkdir(parents=True,exist_ok=True)
        with p.open('w',encoding='utf8',newline='') as fd:
            w=csv.writer(fd,lineterminator='\n');w.writerow(f['columns']);w.writerows(table)
        inputs[f['path']]=filehash(p)
        count[int(s['type']=='EDGE')]+=len(table)
    save(parent/'schema.json',dict(schema=[s for s,f in defs],files=[f for s,f in defs]))
    save(parent/'files.json',dict(files=[f for s,f in defs]))
    save(parent/'fingerprint.json',dict(inputs=inputs,counts=count))
    print('projection',n,count)
def runner(n,password):
    graph=SCOPES[n][0]
    token=post('/login',dict(user='admin',password=password))['jwt']
    def run(script):
        rows=post('/cypher',dict(graph=graph,script=script),token)['result']
        if not isinstance(rows,list):raise ValueError('投影查询异常')
        return rows
    return run
class Lookup:
    def __init__(self,n):
        self.graph=SCOPES[n][0];self.n=n
        self.password=Database('cma_catalogue').password
        self.run=runner(n,self.password)
        self.lock=threading.Lock()
        if list(graph_counts(self.query))!=read(SCOPES[n][2]/'projection/fingerprint.json')['counts']:raise ValueError('投影规模不一致')
    def query(self,s):
        if not re.fullmatch(r'MATCH [a-zA-Z0-9_ .,:()\[\]<>\-=]+',s):raise ValueError('只允许内置数字参数的 MATCH 模板')
        try:return self.run(s)
        except RuntimeError as err:
            if not any(w in str(err) for w in ('401','403')):raise
            with self.lock:self.run=runner(self.n,self.password)
            return self.run(s)
    def lookup(self,pack,ids):
        assert len(ids)<=100 and ids and all(type(i)==int and i>0 for i in ids)
        if self.n==9:
            q=f'MATCH (a:WorkRef)-[r:HAS_MENTION]->(t:TextAnchor)-[m:GROUP_MEMBER]->(g:EntityGroup) WHERE a.artid IN {ids} RETURN a.artid,t.canonical,g.uid,g.title'
        else:
            q=f'MATCH (a:WorkRef)-[r:HAS_VIEW]->(v:ViewAsset)-[s:VLM_SUGGESTS]->(c:VisualCue) WHERE a.artid IN {ids} RETURN a.artid,v.uid,c.kind,c.title'
        rows=self.query(q)
        pack.query_log.append(dict(script=q,graph=self.graph,rows=len(rows)))
        return rows
def audit(run,defs,rows):
    pk={s['label']:s['primary'] for s,f in defs if s['type']=='VERTEX'}
    logs=[]
    for s,f in defs:
        lab=s['label'];vert=s['type']=='VERTEX'
        if vert:
            q='MATCH (n:'+lab+') RETURN ';columns=[]
        else:
            a,b=f['SRC_ID'],f['DST_ID']
            q=f'MATCH (a:{a})-[n:{lab}]->(b:{b}) RETURN ';columns=['a.'+pk[a],'b.'+pk[b]]
        q+=','.join(columns+['n.'+x['name'] for x in s['properties']])
        actual=run(q)
        if Counter(map(tuple,actual))!=Counter(map(tuple,rows[lab])):raise ValueError('属性端点核对失败 '+lab)
        logs.append(dict(label=lab,query=q,total=len(actual),digest=digest(sorted(actual))))
    return logs
def online(n,allow=False):
    name,desc,root=SCOPES[n];parent=root/'projection';stats=read(parent/'fingerprint.json')
    defs,rows=(fusion if n==9 else vision)()
    if read(parent/'schema.json')!=dict(schema=[s for s,f in defs],files=[f for s,f in defs]):raise ValueError('schema 不符')
    if read(parent/'files.json')!=dict(files=[f for s,f in defs]):raise ValueError('清单不符')
    base=Database('cma_catalogue')
    assert base.totals()==[6577,20882]
    def inventory():return {r[0]:r for r in base.run('CALL dbms.graph.listGraphs()')}
    if name not in inventory():
        if not allow:raise ValueError('缺少投影')
        base.run(f"CALL dbms.graph.createGraph('{name}','{desc}',1)")
    if desc not in str(inventory()[name]):raise ValueError('同名图归属不明，停止')
    run=runner(n,base.password)
    before=list(graph_counts(run));empty=before==[0,0]
    if (empty and not allow) or (not empty and before!=stats['counts']):raise ValueError('已有图或非空图状态不同，停止')
    model(run,[s for s,f in defs],create=empty)
    if empty:
        with tempfile.TemporaryDirectory(prefix='cma-studio-',dir='/tmp') as tmp:
            path=Path(tmp).resolve()
            shutil.copytree(parent/'graph',path/'graph');shutil.copyfile(parent/'files.json',path/'files.json')
            for _,f in defs:
                if filehash(path/f['path'])!=stats['inputs'][f['path']]:raise ValueError('导入表指纹变化')
            if graph_counts(run)!=(0,0):raise ValueError('准备期间已有数据')
            import_files(path,base.password,name)
    assert list(graph_counts(run))==stats['counts']
    counts=base.totals()
    assert counts==[6577,20882]
    report=dict(database=name,base=counts,counts=stats['counts'],checks=audit(run,defs,rows))
    if allow:save(parent/'audit.json',report)
    else:assert report==read(parent/'audit.json')
    print(name,stats['counts'],'每个标签的端点和属性已核对')
if __name__=='__main__':
    n=int(sys.argv[1])
    if '--export' in sys.argv:export(n)
    if '--import-empty' in sys.argv or '--verify' in sys.argv:
        with open(__file__,'rb') as guard:
            fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB);online(n,'--import-empty' in sys.argv)
