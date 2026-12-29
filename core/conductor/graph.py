"""A small typed query compiler, read-through graph cache and independent witness checks."""
from scripts.clean_text import clean
from .library import fields
from collections import defaultdict

class Conflict(Exception):pass
def insist(x,msg='图与馆方原始记录不符'):
    if not x:raise Conflict(msg)
def exhibition(r):
    return {int(e['id']):clean(e['title']) for e in (r['exhibitions']or{}).get('current')or [] if e.get('id')}
READ={
    'identity':('','a.id,a.accession_number,a.title'),
    'time':('','a.id,a.creation_date,a.year_start,a.year_end'),
    'kind':('-[:HAS_TYPE]->(t:ObjectType)','a.id,t.id,t.name,t.name_zh'),
    'material':('-[u:USES_TECHNIQUE]->(t:Technique)','a.id,t.id,u.raw_term'),
    'exhibit':('-[:EXHIBITED_IN]->(e:Exhibition)','a.id,e.id,e.title'),
    'neighbors':('-[:EXHIBITED_IN]->(e:Exhibition)<-[:EXHIBITED_IN]-(m:Artwork)','a.id,e.id,m.id')}
def compile_read(kind,ids):
    """Strings are fixed by the schema. No raw text, properties or free query from a model."""
    insist(type(kind)==str and kind in (*READ,'pair','via'),'只允许只读图操作')
    insist(isinstance(ids,(tuple,list)) and 1<=len(ids)<=6 and all(type(i)==int and 0<i<10**8 for i in ids) and len(ids)==len(set(ids)),'无效节点')
    if kind in READ:
        pattern,cols=READ[kind]
        return 'MATCH (a:Artwork)'+pattern+' WHERE a.id IN ['+','.join(map(str,ids))+'] RETURN '+cols
    insist(len(ids)==2,'需恰好两个不同端点')
    a,b=ids
    s='MATCH (a:Artwork {id:'+str(a)+'})-[:EXHIBITED_IN]->(e:Exhibition)<-[:EXHIBITED_IN]-'
    if kind=='via':s+='(m:Artwork)-[:EXHIBITED_IN]->(f:Exhibition)<-[:EXHIBITED_IN]-'
    s+='(b:Artwork) WHERE b.id='+str(b)
    if kind=='via':
        return s+' AND a.id <> m.id AND m.id <> b.id AND e.id <> f.id RETURN a.id,e.id,m.id,f.id,b.id ORDER BY m.id,e.id,f.id LIMIT 1'
    return s+' RETURN a.id,e.id,b.id ORDER BY e.id'
class Ledger:
    def __init__(self,db,d):
        self.db=db;self.d=d;self.loaded={};self.log=[];self.nodes={};self.edges={}
    def query(self,kind,ids):
        cy=compile_read(kind,ids)
        insist(len(self.log)<24 and all(i in self.d for i in ids),'读取范围无效')
        rows=sorted(self.db.query(cy))
        self.log.append(dict(kind=kind,script=cy,rows=len(rows),raw=rows))
        return rows
    def load(self,kind,ids):
        missing=list(dict.fromkeys(i for i in ids if (kind,i)not in self.loaded))
        if not missing:return
        if kind!='identity':self.load('identity',missing)
        got=defaultdict(list)
        for row in self.query(kind,missing):
            insist(row[0]in missing)
            got[row[0]].append(row[1:])
        for i in missing:
            r=self.d[i];x=got[i]
            if kind=='exhibit':
                insist(x==[[k,v]for k,v in sorted(exhibition(r).items())])
                self.loaded[kind,i]=dict(x);continue
            insist(len(x)==1)
            v=x[0]
            if kind=='identity':insist(v==[r['accession_number'],clean(r['title'])])
            if kind=='time':insist(v==[clean(r['creation_date']),r['creation_date_earliest'],r['creation_date_latest']])
            if kind=='kind':insist(v[1]==clean(r['type']) and v[2])
            if kind=='material':insist(v[1]==clean(r['technique']))
            self.loaded[kind,i]=v
    def at(self,k,i):return self.loaded[k,i]
    def common(self,ids):
        self.load('exhibit',ids)
        common=set.intersection(*(set(self.at('exhibit',i))for i in ids))
        if len(ids)==2:
            if ('pair',tuple(ids))not in self.loaded:
                pairs=self.query('pair',ids)
                insist(pairs==[[ids[0],k,ids[1]]for k in sorted(common)])
                self.loaded['pair',tuple(ids)]=pairs
        return sorted(common)
    def distant(self,ids,method="via"):
        insist(not self.common(ids),'已存在更短的共展关系')
        a,b=ids;left,right=[set(self.at('exhibit',i)) for i in ids]
        if method=='meet':
            reach={a:defaultdict(set),b:defaultdict(set)}
            for end,ex,m in self.query('neighbors',ids):
                insist(end in ids and ex in self.at('exhibit',end) and m in self.d and ex in exhibition(self.d[m]))
                if m not in ids:reach[end][m].add(ex)
            keys=sorted(reach[a].keys() & reach[b].keys())
            rows=[[a,min(reach[a][m]),m,min(reach[b][m]),b]for m in keys[:1]]
        else:rows=self.query('via',ids)
        # Check both success and absence using the complete immutable exhibition incidence list.
        choice=[]
        for i,r in sorted(self.d.items()):
            if i in ids:continue
            x=set(exhibition(r))
            if left&x and right&x:
                choice=[a,min(left&x),i,min(right&x),b];break
        insist(rows==([choice] if choice else []))
        if choice:self.load('exhibit',[choice[2]])
        self.loaded['via',tuple(ids)]=choice
        return choice
    def node(self,key,i,name):
        tag=key+':'+str(i)
        self.nodes[tag]=dict(id=tag,label=key,name=name)
        return tag
    def link(self,i,rel,k,key,value):
        a=self.art(i);b=self.node(k,key,value)
        self.edges[a,b,rel]=dict(source=a,target=b,label=rel)
    def art(self,i):return self.node('Artwork',i,self.at('identity',i)[1])
    def number(self,i):return self.at('identity',i)[0]
    def kind(self,i):
        k,raw,zh=self.at('kind',i)
        self.link(i,'HAS_TYPE','ObjectType',k,zh);return raw,zh
    def material(self,i):
        k,value=self.at('material',i)
        self.link(i,'USES_TECHNIQUE','Technique',k,value);return value
    def show(self,i,e):
        self.link(i,'EXHIBITED_IN','Exhibition',e,self.at('exhibit',i)[e])
    def graph(self):return dict(nodes=list(self.nodes.values()),edges=list(self.edges.values()))
    def source(self,i,k,x):
        r=self.d[i];self.art(i)
        if k not in ('exhibitions','bounds','type','accession_number','technique','creation_date'):
            insist(bool(x) and any(k==key and x in t for key,t in fields(r)))
        return dict(id=i,field=k,excerpt=x,url=r['url'])
    def fill(self,op,ids):
        self.load('identity',ids)
        tool={'year':'time','before':'time','medium':'material','matches':'material','type':'kind','same':'kind',
              'shows':'exhibit','count':'exhibit','joint':'exhibit','bridge':'exhibit'}.get(op)
        if tool:self.load(tool,ids)
    def conclude(self,op,ids,links,claim=None,path=None):
        """Displayable facts are generated solely from verified fields, never from a model's answer."""
        self.fill(op,ids);i,j=ids[0],ids[-1];a,b=self.number(i),self.number(j)
        sources=[];none=False;trail={}
        def cite(i,k,value):sources.append(self.source(i,k,value))
        def exhibit(w):
            for x in w:cite(x,'exhibitions',sorted(self.at('exhibit',x)))
        def kind(i):
            raw,zh=self.kind(i);cite(i,'type',raw);return raw,zh
        def years(bounds):
            return '–'.join('公元前'+str(-x)+' 年' if x<0 else str(x)+' 年' for x in bounds)
        def number(s):return '、'.join(map(str,s))
        if op=='number':
            value=a;cite(i,'accession_number',a);text='馆藏号为 '+a+'。'
            if i in links:
                k,t,exact=links[i];cite(i,k,t)
                if exact:text='“'+t+'”见于 '+a+' 的'+k+'。'
                else:text='按描述匹配，较接近的是 '+clean(self.d[i]['title'])+'（'+a+'）。这是一项候选，仍需对照馆方'+k+'。'
        elif op=='origin':
            k,t,exact=links[i];insist(exact)
            value=[t,k,claim,k==claim];cite(i,k,t)
            text=a+' 的这段原文'+('确实在'+k if claim==k else '出自'+k+('，与“'+claim+'”的说法不符' if claim else ''))+'。'
        elif op=='type':
            value,zh=kind(i);text=a+' 归入'+zh+'（'+value+'）。'
        elif op=='year':
            value=self.at('time',i)[0];cite(i,'creation_date',value);text=a+' 的制作年代为 '+value+'。'
        elif op in ('medium','matches'):
            raw=self.material(i);cite(i,'technique',raw);value=raw;text=a+' 的材料与技法原文为“'+raw+'”。'
            if op=='matches':
                value=[claim,claim==raw];text=a+' 的原始用词与“'+claim+'”'+('逐字一致。' if claim==raw else '不完全一致。')
        elif op=='same':
            x,u=kind(i);y,v=kind(j);value=[x,y,x==y]
            text=(a+' 和 '+b+' 同属'+u+'。') if x==y else a+' 属于'+u+'，'+b+' 属于'+v+'，两件类别不同。'
        elif op=='before':
            x,y=[self.at('time',z)[1:] for z in ids]
            cite(i,'bounds',x);cite(j,'bounds',y)
            tag='yes' if x[1]<y[0] else 'no' if x[0]>y[1] else 'overlap'
            value=[x,y,tag]
            text=a+' 的年代范围为 '+years(x)+'，'+b+' 为 '+years(y)+'。'+dict(yes='前者严格早于后者。',no='前者严格晚于后者。',overlap='两段年代有重叠，无法确定严格的先后顺序。')[tag]
        elif op=='count':
            items=sorted(self.at('exhibit',i));exhibit(ids);n=len(items)or None
            value=[claim,n,n==claim if n and claim is not None else None]
            for e in items:self.show(i,e)
            if not n:
                none=True;text=a+' 没有可核对的正式展号，无法确认参展次数。记录缺失不能按零次计算。'
            else:
                verdict=('，与所说的 '+str(claim)+' 场'+('一致' if n==claim else '不符')) if claim is not None else ''
                text=a+' 按正式展号去重后有 '+str(n)+' 场展览'+verdict+'。展号为 '+number(items)+'。'
        elif op in ('shows','joint'):
            value=self.common(ids);exhibit(ids)
            for x in ids:
                for e in value:self.show(x,e)
            prefix=' 与 '.join(self.number(x)for x in ids)
            text=prefix+(' 的共同展号为 ' if op=='joint' else ' 的展号为 ')+number(value)+'。' if value else (
                '馆方现有记录未列出 '+prefix+(' 的共同展号，无法证实曾经共展。' if op=='joint' else ' 的正式展号，无法确认参展情况。'))
            if not value and op=='shows':none=True
        elif op=='bridge':
            common=self.common(ids)
            insist(isinstance(path,list) and bool(common)==(len(path)==3))
            if not common:insist(path==self.loaded.get(('via',tuple(ids))))
            trail['path']=path;value=max(0,len(path)-1)
            if not path:
                exhibit(ids);none=True
                text='限定正式参展关系、最多经过一件中间藏品时，未找到 '+a+' 与 '+b+' 的连接。更远的关联尚未核实。'
            else:
                insist(path[0]==i and path[-1]==j and len(path)in (3,5))
                exhibit(path[::2]);display=[a]
                for x,e,y in zip(path[::2],path[1::2],path[2::2]):
                    self.show(x,e);self.show(y,e)
                    display.extend(['展号 '+str(e),self.number(y)])
                text=('有直接共展记录。' if value==2 else '没有查到共同展号，需经一件藏品中转。')+'最短路径为 '+str(value)+' 跳。'+' — '.join(display)+'。'
        else:raise Conflict('越界操作')
        return dict(text=text,sources=sources,data=dict(op=op,task=op,subjects=ids,value=value,**trail),unknown=none)
