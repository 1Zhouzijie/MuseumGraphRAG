"""Small, read-only catalogue tools. Every graph traversal starts with checked IDs."""
import re
from collections import defaultdict,Counter
from .routing import FIELDS,OPS
from advanced.planning import RELS,unique
from advanced.evidence import Pack
from .data import digest
WORDS={'attributed to':'传为','copy after':'临仿','after':'仿作','follower of':'追随者','tradition of':'沿袭传统','imitator of':'仿效者','possibly by':'可能为','style of':'风格近似','assisted by':'协助','associated with':'相关'}
TEXTUAL=('person','place','story','region','period','theme')
def title(job):
    k,scope,op=job
    return ('取交集' if scope=='common' else '逐件')+' · '+FIELDS[k]+' · '+OPS[op]
def common_keys(rows,group):
    return sorted(set.intersection(*(set(rows.get(i,{})) for i in group)))
def groups(job,ids):
    return [ids] if job[1]=='common' else [[i] for i in ids]
def ready_numbers(xs):
    if not isinstance(xs,list) or not xs or len(xs)>200 or not all(type(x)==int and x>0 for x in xs):raise ValueError('非法查询范围')
    return sorted(set(xs))

class Tools:
    def __init__(self,engine,p):
        self.p=p;self.engine=engine;self.pack=Pack(engine,p)
        self.ids=p['ids'];self.jobs=p['jobs'];self.done=set()
        self.tables={};self.groups={};self.annotations={};self.cross={};self.rechecked=set()
        self.dates={};self.searched=set();self.raw_count={};self.skipped=[]
        self.scope=p['field'];self.profiles=[];self.align_seen=False
        if self.ids:
            self.pack.guard(self.ids)
            for i in self.ids:self.pack.art(i)
    def legal(self):
        actions={}
        for j,job in enumerate(self.jobs):
            if j in self.done:continue
            key,scope,fn=job;rows=self.tables.get(key)
            if rows is None:
                actions['read.'+key]='读取'+FIELDS[key]+'原始关系'
                continue
            if key in ('person','place','story') and scope=='common' and not self.align_seen and any(rows.values()):
                actions['link.entities']='查对齐图后再核对两端原文'
                continue
            if key=='show' and fn in ('first','last') and not self.searched:
                actions['expand.dates']='沿正式参展边查展览节点的开幕日期'
                continue
            if key=='show' and fn=='cohort' and 'cohort' not in self.tables:
                actions['expand.cohort']='从参展记录反向遍历同展作品和类别'
                continue
            if key=='credit' and not all(rows.get(i) for i in self.ids) and key not in self.rechecked:
                actions['check.credit']='查原始创作者字段，禁止用正文提及补署名'
                continue
            actions['apply.'+str(j+1)]=title(job)
        return actions
    def execute(self,act):
        if act not in self.legal():raise ValueError('未知、越权或重复操作')
        kind,param=act.split('.')
        if kind=='read':return self.fetch(param)
        if act=='check.credit':
            missing=[i for i in self.ids if not self.tables['credit'].get(i)]
            filled=sum(bool(self.engine.sources.data[i].get('creators')) for i in missing)
            self.rechecked.add('credit')
            self.pack.warnings.append('有 '+str(len(missing))+' 件未查到可引用的署名关系。'+('原始字段与关系需复核。' if filled else '原始创作者栏也没有可用署名。'))
            return f'重新核对 {len(missing)} 条缺署名记录，保留缺失状态'
        if act=='link.entities':return self.align()
        if act=='expand.dates':
            ids=ready_numbers(self.ids)
            q=f'MATCH (a:Artwork)-[r:EXHIBITED_IN]->(e:Exhibition) WHERE a.id IN {ids} RETURN a.id,e.id,e.opening_date'
            for i,k,date in self.pack.query(q):
                if str(k) not in self.tables['show'].get(i,{}):raise ValueError('展览端点变更')
                if date and re.fullmatch(r'\d{4}-\d{2}-\d{2}',date):self.dates[str(k)]=date
            self.searched.add('dates')
            return f'逐条核验开幕日期，{len(self.dates)} 个展览编号可用于排序'
        if act=='expand.cohort':
            ids=sorted({int(k) for job in self.jobs if job[2]=='cohort' for batch in groups(job,self.ids) for k in common_keys(self.tables['show'],batch)})
            rows=defaultdict(list)
            if len(ids)>18:
                self.pack.warnings.append('待汇总展览超过 18 场，请缩小范围。')
            elif ids:
                q=f'MATCH (e:Exhibition)<-[r:EXHIBITED_IN]-(b:Artwork)-[t:HAS_TYPE]->(k:ObjectType) WHERE e.id IN {ready_numbers(ids)} RETURN e.id,b.id,b.record_type,k.name_zh,r.source_path'
                for k,i,typ,label,field in self.pack.query(q):
                    if typ=='object':rows[str(k)].append((i,label,field))
            self.tables['cohort']=rows
            return f'反查 {len(rows)} 个展览中的独立藏品，按馆方类型统计'
        if kind=='apply':
            index=int(param)-1;job=self.jobs[index];before=len(self.pack.facts)
            for batch in groups(job,self.ids):
                self.render(job,batch)
            self.done.add(index)
            return f'新增 {len(self.pack.facts)-before} 条可引用结果，已完成 {len(self.done)}/{len(self.jobs)} 项'
        raise ValueError('未实现的工具')
    def fetch(self,k):
        p=self.pack;ids=ready_numbers(self.ids)
        by=defaultdict(dict)
        if k in TEXTUAL:
            typ=RELS[k]
            for (rel,key),works in p.text_edges(ids,[typ],field=self.scope if k not in ('period','region') else '').items():
                for i,rs in works.items():by[i][key]=rs
        elif k=='show':
            q=f'MATCH (a:Artwork)-[r:EXHIBITED_IN]->(s:Exhibition) WHERE a.id IN {ids} RETURN a.id,s.id,s.title,r.source_path'
            for i,n,title,src in p.query(q):by[i][str(n)]=dict(name=title,source=src)
        elif k=='credit':
            q=f'MATCH (a:Artwork)-[r:CREDITS_CREATOR]->(c:Creator) WHERE a.id IN {ids} RETURN a.id,c.id,c.name,c.name_simplified,r.role,r.qualifier,r.source_path'
            for i,n,name,zh,role,qual,src in p.query(q):
                if re.search('绘画作者|谁画|谁绘|画家是谁',self.p['original']) and role not in ('artist','painter'):continue
                by[i][str(n)]=dict(name=name,zh=zh,role=role,qual=qual or '',source=src)
        elif k=='category':
            q=f'MATCH (a:Artwork)-[r:HAS_TYPE]->(n:ObjectType) WHERE a.id IN {ids} RETURN a.id,n.id,n.name,n.name_zh'
            for i,n,en,zh in p.query(q):by[i][en]=dict(name=zh,n=n,source='type')
        elif k=='medium':
            q=f'MATCH (a:Artwork)-[r:USES_TECHNIQUE]->(n:Technique) WHERE a.id IN {ids} RETURN a.id,n.id,r.raw_term,r.source_path'
            for i,n,raw,src in p.query(q):by[i][str(n)]=dict(name=raw,source=src)
        elif k=='year':
            for i,v in p.query(f'MATCH (a:Artwork) WHERE a.id IN {ids} RETURN a.id,a.creation_date'):
                if v:by[i][str(v)]=dict(name=v,source='creation_date')
        elif k=='authority':
            q=f'MATCH (a:WorkRef)-[r:HAS_MENTION]->(t:TextAnchor)-[h:IDENTITY_LEAD]->(c:AuthorityName) WHERE a.artid IN {ids} RETURN a.artid,t.canonical,c.cid,c.zh,c.english'
            rows=self.engine.alignment.query(q)
            p.query_log.append(dict(script=q,graph=self.engine.alignment.graph,rows=len(rows)))
            real=p.text_edges(ids,[RELS['person']],field=self.scope)
            self.fetch('credit')
            for i,key,cid,zh,en in rows:
                obs=real.get((RELS['person'],key),{}).get(i,[])
                if obs:by[i][str(cid)]=dict(name=zh+' / '+en,key=key,ev=obs)
        else:raise ValueError('字段不在允许列表')
        self.tables[k]=by
        self.raw_count[k]=[len(by[i]) for i in self.ids]
        return '按当前顺序，分别查到 '+'、'.join(str(v) for v in self.raw_count[k])+' 条'+FIELDS[k]
    def align(self):
        self.align_seen=True
        for i,k,g,title in self.engine.alignment.lookup(self.pack,self.ids):
            if self.engine.mapping.get(k)!=g:raise ValueError('实体对齐索引与数据库冲突')
            self.groups[i,k]=g;self.annotations[g]=title
        return f'查到 {len(set(self.groups.values()))} 个候选对齐组，只保留各端均有可定位原句的共同项'
    def render(self,job,batch):
        k,op,fn=job;p=self.pack;tab=self.tables[k]
        head='、'.join(p.item(i)['number'] for i in batch)
        prefix=head+(' 共同' if op=='common' else ' ')
        merged=op=='common' and k in ('person','place','story') and self.align_seen
        by={i:defaultdict(list) for i in batch}
        for i in batch:
            for v in tab.get(i,{}):
                x=self.groups.get((i,v),v) if merged else v
                by[i][x].append(v)
        keys=common_keys(by,batch)
        if not keys:
            self.skipped.append(title(job)+' '+head)
            p.warnings.append(prefix+FIELDS[k]+'缺少可核验的记录，不能作肯定判断。');return
        if fn in ('first','last'):
            if not all(v in self.dates for v in keys):
                self.skipped.append(title(job));p.warnings.append('存在未记录开幕日期的展览，无法比较。');return
            extreme=(min if fn=='first' else max)(self.dates[v] for v in keys)
            keys=[v for v in keys if self.dates[v]==extreme]
        def fact(text,src,val,**kw):
            if len(p.facts)>=24:
                if '超出展示范围' not in self.skipped:self.skipped.append('超出展示范围');p.warnings.append('只显示前 24 项证据，请缩小范围。')
                return
            p.fact(text,src,task=k,op=op,fn=fn,subjects=batch,values=[str(val)],**kw)
        def allsrc(x):
            return [p.source(i,tab[i][raw]['source']) for i in batch for raw in by[i][x]]
        def source_text(x):
            return [r for i in batch for raw in by[i][x] for r in tab[i][raw]]
        def evidence(rs):
            return [p.source(r['artwork_id'],r['field'],surface=r['surface'],start=r['start'],excerpt=r['quote']) for r in rs]
        if fn=='count':
            src=[]
            for x in keys:
                if k in TEXTUAL:
                    obs=source_text(x);src+=evidence(obs)
                    for r in obs:p.attach(r)
                elif k=='authority':
                    for i in batch:src+=evidence(tab[i][x]['ev'])
                else:
                    src+=allsrc(x)
                    if k=='show':
                        for i in batch:p.edge(i,'EXHIBITED_IN','Exhibition',int(x),tab[i][x]['name'],field=tab[i][x]['source'])
            fact(prefix+FIELDS[k]+f'去重后共 {len(keys)} 项。',src,len(keys),members=keys,excerpt='去重依据 · '+'、'.join(map(str,keys)))
            return
        for x in keys:
            v=tab[batch[0]][by[batch[0]][x][0]]
            if k in TEXTUAL:
                rs=source_text(x);rawkeys=unique(r['key'] for r in rs);first=rs[0]
                for r in rs:p.attach(r)
                linked=len(rawkeys)>1
                name=self.annotations[x] if linked else first['zh'] or first['name']
                forms=' / '.join(unique(r['surface'] for r in rs))
                display=name if name==forms else name+'（'+forms+'）'
                if linked:
                    root='EntityGroup:'+x
                    p.nodes[root]=dict(id=root,label='EntityGroup',name=name+' · 对齐')
                    for raw in rawkeys:
                        source='Text'+first['kind']+':'+raw
                        p.edges[source,'GROUP_MEMBER',root]=dict(source=source,target=root,label='GROUP_MEMBER',field='对齐线索')
                    self.profiles.append(dict(group=x,keys=rawkeys,name=name,art=batch))
                label='同指候选' if linked else FIELDS[k]
                statement=(head+' 的'+FIELDS[k]+'经对齐后可能同指 '+forms+'。') if linked else (prefix+label+'为'+display+'。')
                fact(statement,evidence(rs),x if linked else first['key'],relation=RELS[k],key=first['key'],name=first['name'],
                    evidence_kind='passage_relationship',evidence=rs,excerpt=first['quote'],aligned=linked,zh=first['zh'])
            elif k=='show':
                extra=[]
                for i in batch:p.edge(i,'EXHIBITED_IN','Exhibition',int(x),tab[i][x]['name'],field=tab[i][x]['source'])
                name='《'+v['name']+'》（编号 '+x+'）';date=self.dates.get(x,'')
                if fn=='cohort':
                    records=self.tables['cohort'].get(x,[])
                    if not records:self.skipped.append('参展构成');continue
                    record={i:(a,b) for i,a,b in records}
                    cnt=Counter(a for a,b in record.values())
                    stat='、'.join(a+' '+str(n)+' 件' for a,n in cnt.most_common())
                    extra=[p.source(i,b) for i,(a,b) in sorted(record.items()) if i not in batch]
                    for label in sorted(cnt):
                        example=next(i for i,(a,b) in sorted(record.items()) if a==label)
                        if example not in batch:p.edge(example,'EXHIBITED_IN','Exhibition',int(x),v['name'],field=record[example][1])
                    p.warnings.append('仅统计本数据集 record_type 为 object 的独立藏品，图上每类展示一件代表记录。')
                    fact(prefix+'参加'+name+'。按独立藏品统计，'+stat+'。',allsrc(x)+extra,x,exhibition_id=x,breakdown=dict(cnt))
                else:
                    dated=fn in ('first','last')
                    text=prefix+('参加的展览中，'+OPS[fn]+'的是' if dated else '参加了')+name+('，开幕日为 '+date if dated else '')+'。'
                    fact(text,allsrc(x),x+('@'+date if dated else ''),exhibition_id=x,exhibition=v['name'],relation='EXHIBITED_IN',opening_date=date if dated else '')
            elif k=='credit':
                terms=[];qs=[]
                for i in batch:
                    u=tab[i][x];name=(u['zh']+' / ' if u['zh'] else '')+u['name'];qual=u['qual'];qs.append(qual)
                    modifier=(WORDS.get(qual,'')+'（'+qual+'）') if qual else ''
                    terms.append(p.item(i)['number']+' 署名为'+modifier+name+'（'+str(u['role'])+'）')
                    p.edge(i,'CREDITS_CREATOR','Creator',int(x),u['zh'] or u['name'],field=u['source'],role=u['role'],qualifier=qual)
                fact('，'.join(terms)+'。',allsrc(x),x,relation='CREDITS_CREATOR',creator=v['name'],qualifier='、'.join(unique(filter(None,qs))))
            elif k=='authority':
                rs=[];parts=[];creditrefs=[]
                for i in batch:
                    u=tab[i][x];rs+=u['ev']
                    c=self.tables['credit'][i].get(x)
                    if c:
                        creditrefs.append(p.source(i,c['source']))
                        p.edge(i,'CREDITS_CREATOR','Creator',int(x),c['zh'] or c['name'],field=c['source'],role=c['role'],qualifier=c['qual'])
                    parts.append(p.item(i)['number']+(' 署名栏有同名记录'+('，限定为 '+c['qual'] if c['qual'] else '') if c else ' 署名栏无此编号'))
                    anchor='TextPerson:'+u['key'];node='AuthorityName:'+x
                    p.nodes[node]=dict(id=node,name=u['name'],label='AuthorityName')
                    p.edges[anchor,'IDENTITY_LEAD',node]=dict(source=anchor,target=node,label='IDENTITY_LEAD',field='姓名检索线索')
                for r in rs:p.attach(r)
                fact('正文提及与 '+v['name']+'（规范人名编号 '+x+'）同名。'+'，'.join(parts)+'。',evidence(rs)+creditrefs,x,excerpt=rs[0]['quote'])
            else:
                if k in ('category','medium'):
                    for i in batch:p.edge(i,'HAS_TYPE' if k=='category' else 'USES_TECHNIQUE','ObjectType' if k=='category' else 'Technique',v.get('n',x),v['name'],field=v['source'])
                fact(prefix+FIELDS[k]+'为'+v['name']+'。',allsrc(x),x)
