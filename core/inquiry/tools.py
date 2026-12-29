"""Read-only family queries. All edges and attribute payloads are checked against the public source."""
from collections import defaultdict
from scripts.clean_text import clean
from frontier.investigation import Investigation, Conflict, displays, ensure, index_path
from frontier.critic import Reviewer
from studio.tools import ready_numbers
from .plan import label

def inspect_catalog(e):
    index={r['accession_number']:i for i,r in e.records.items() if r['accession_number']}
    e.parent={i:index[r['cover_accession_number']] for i,r in e.records.items() if r['cover_accession_number'] in index}
    e.children=defaultdict(list)
    for i,j in e.parent.items():e.children[j].append(i)
    for ids in e.children.values():ids.sort(key=lambda i:e.records[i]['accession_number'].casefold())
    e.children=dict(e.children)

def distinct(sources):
    return list({(s['id'],s['field']):s for s in sources}.values())

class RelationTools(Investigation):
    def __init__(self,e,p,budget):
        super().__init__(e,p,budget)
        self.control=p['control'];self.dynamic=self.control['phase']>=16
        self.parents={};self.parts={};self.next_ids=[];self.next_parent=None
        self.agenda=set();self.proved=set()
    def related(self,ids,reverse=False):
        cache=self.parts if reverse else self.parents
        pick=sorted(set(ids)-cache.keys())
        if not pick:return cache
        scope=ready_numbers(pick);side='p' if reverse else 'c'
        cypher=('MATCH (c:Artwork)-[r:PART_OF]->(p:Artwork) WHERE '+side+'.id IN '+str(scope)+
                ' RETURN c.id,p.id,c.accession_number,p.accession_number,c.cover_accession_number,r.source_path')
        rows=self.pack.query(cypher)
        buckets={j:[] for j in scope}
        for c,p,n,m,cover,field in rows:
            key=p if reverse else c;dest=c if reverse else p
            ensure(key in buckets and self.e.parent.get(c)==p and c!=p,'从属边端点不符')
            ensure(n==self.number(c) and m==self.number(p)==cover and field=='cover_accession_number','整套馆藏号或原始字段不符')
            ensure(dest not in buckets[key],'从属边出现重复')
            buckets[key].append(dest)
        for i,ls in buckets.items():
            ls.sort(key=lambda x:self.number(x).casefold())
            expected=self.e.children.get(i,[]) if reverse else ([self.e.parent[i]] if i in self.e.parent else [])
            ensure(ls==expected,'整套或部件的记录未完全匹配')
            ensure(len(ls)<=24,'本轮部件数达到展示上限')
            cache[i]=ls;self.live.add(('parts' if reverse else 'parent',i))
        self.scopes.append(dict(field='children' if reverse else 'parent',subjects=scope))
        self.mark('检索','parts' if reverse else 'parent','从整套反查直属部件' if reverse else '核对部件所属整套',
                  displays(self.number(i)+' 查到 '+str(len(ls))+' 项' for i,ls in buckets.items()),'TuGraph')
        return cache
    def connect(self,i,j):
        ensure(j in self.parents.get(i,[]) or i in self.parts.get(j,[]),'从属关系未经图查询')
        a=self.pack.art(i);b=self.pack.art(j)
        self.pack.edges[a,'PART_OF',b]=dict(source=a,target=b,label='PART_OF',field='cover_accession_number')
        return [self.source(i,'cover_accession_number',excerpt=self.number(j)),self.source(j,'accession_number',excerpt=self.number(j))]
    def show_sources(self,ids):
        docs=self.documents('show',ids)
        return docs+[self.source(j,'exhibitions.current',excerpt='当前数据快照未列正式展号') for j in ids if not self.tables['show'][j]]
    def family(self,op,ids):
        ensure(len(ids)==(2 if op=='family.path' else 1),'对象数不符')
        i=ids[0];num=self.number(i)
        if op=='family.path':return self.search(ids)
        if op in ('family.scope','family.siblings'):
            parents=self.related([i])[i]
            if not parents:self.reason='no_parent';return ids
            p=parents[0];src=self.connect(i,p);pn=self.number(p)
            if op=='family.scope':
                tab=self.load('show',[i,p]);own=sorted(tab[i]);full=sorted(tab[p])
                def describe(v):return '记录的展号为 '+displays(v) if v else '未列正式展号'
                self.fact('scope',ids,[p,own,full,False],f'部件 {num} {describe(own)}。整套 {pn} {describe(full)}。整套记录不能直接证明部件参展，需看部件自己的记录。',
                          src+self.show_sources([i,p]))
                self.mark('分析','boundary','独立核查两个参展主体','保留各自的展号，不从整套继承。')
                return []
            group=self.related([p],True)[p];rest=[j for j in group if j!=i]
            if not rest:self.reason='no_sibling';return ids
            src+=sum((self.connect(j,p) for j in rest),[])
            self.mark('分析','exclude','从同套清单排除起点','整套 '+pn+' 共有 '+str(len(group))+' 个部件，保留 '+str(len(rest))+' 个。')
            self.feedback('family.siblings','show.each',rest,'从实查的同套清单中去掉原部件和整套，只对余项合并展号。')
            tab=self.load('show',rest);values=sorted(set().union(*(set(tab[j]) for j in rest)))
            empty=[j for j in rest if not tab[j]]
            msg=(f'整套 {pn} 中，排除 {num} 后还有 {len(rest)} 个部件，分别是 '+self.head(rest)+'。')
            msg+=('这些部件的正式展号去重后有 '+str(len(values))+' 个，为 '+displays(values)+'。') if values else '其余部件均未见正式展号，无法核实参展场数。'
            if empty and values:msg+=self.head(empty)+' 未列展号，合计只覆盖查到的记录。'
            self.fact('siblings',ids,[p,rest,values],msg,distinct(src+self.show_sources(rest)))
            return []
        parts=self.related(ids,True)[i]
        if not parts:self.reason='no_parts';return ids
        docs=distinct(sum((self.connect(j,i) for j in parts),[]))
        if op in ('family.list','family.verify'):
            self.next_ids=parts[:];self.next_parent=i
            msg=f'整套 {num} 下有 {len(parts)} 个直属部件。按馆藏号字典序排列为 '+self.head(parts)+'。'
            self.fact('roster',ids,parts,msg,docs)
            if op=='family.verify':
                n=self.p['claim'];ok=len(parts)==n
                msg=f'整套 {num} 核实为 {len(parts)} 件，与提问中“{n} 件”的说法'+('一致。' if ok else '冲突。')
                self.fact('quantity',ids,[n,ok],msg,docs)
            return []
        if op=='family.group':
            self.feedback(op,'medium.each',parts,'按新发现的部件编号重建检索范围，组内按馆方原词统计。')
            tab=self.load('medium',parts);groups=defaultdict(list)
            for j in parts:
                ensure(bool(tab[j]),'部件技法缺失，无法完整统计')
                term=clean(next(iter(tab[j].values()))['name'])
                groups[term].append(j)
                docs.extend(self.support('medium',j,v) for v in tab[j])
            bins=[[k,groups[k]] for k in sorted(groups)]
            msg=f'整套 {num} 的 {len(parts)} 个部件按技法原文分成 {len(bins)} 组。'
            msg+=' '.join(f'{k} 共 {len(group)} 件（{self.head(group)}）。' for k,group in bins)
            self.fact('materials',ids,bins,msg,distinct(docs))
            return []
        raise Conflict('未登记的部件操作')
    def execute_op(self,op,ids):
        if not op.startswith('family.'):return self.solve(op,ids)
        start=len(self.pack.facts);self.reason=''
        left=self.family(op,ids);added=len(self.pack.facts)-start
        self.mark('分析','apply.'+op,label(op),('得到 '+str(added)+' 条可定位结论。') if not left else '可用证据不足。')
        self.branches.append(dict(op=op,scope=ids,left=left,status='empty' if left else 'complete',new=added,reason=self.reason))
        return left

def snapshot_check(task):
    """Second pass on the raw record, independently of candidates, before an answer can be released."""
    src=task.e.records;table=task.e
    def shows(i):
        return {r['id'] for r in (src[i].get('exhibitions') or {}).get('current') or [] if r.get('id')}
    for f in task.pack.facts:
        tags=f['data'];k=tags['task'];ids=tags['subjects'];i=ids[0];val=tags['value']
        ev={(s['id'],s['field']) for s in f['sources']}
        if k in ('roster','materials','quantity','siblings','path','scope'):
            for j,key in ev:
                if key=='cover_accession_number':
                    p=table.parent.get(j)
                    ensure(p and src[j][key]==src[p]['accession_number'] and (p,'accession_number') in ev and
                        ('Artwork:'+str(j),'PART_OF','Artwork:'+str(p)) in task.pack.edges,'从属边与引文没有对齐')
            if k in ('roster','materials','quantity'):
                members=table.children.get(i,[])
                ensure(members and all((j,'cover_accession_number') in ev for j in members),'清单未完整覆盖')
                if k=='roster':ensure(val==members,'部件顺序错误')
                if k=='quantity':ensure(val==[task.p['claim'],len(members)==task.p['claim']],'数量结论错误')
                if k=='materials':
                    counts=defaultdict(list)
                    for j in members:counts[clean(src[j]['technique'])].append(j)
                    ensure(val==[[v,counts[v]] for v in sorted(counts)],'分组或组内清单不符')
            if k=='scope':
                p=table.parent[i]
                ensure(val==[p,sorted(shows(i)),sorted(shows(p)),False],'整套与部件发生混用')
            if k=='siblings':
                p=table.parent[i];others=[j for j in table.children[p] if j!=i]
                ensure(val==[p,others,sorted(set().union(*(shows(j) for j in others)))],'排除范围或并集不完整')
            if k=='path':
                x,y,e,n=val
                ensure(task.proved and (x,y,e,n) in task.proved and e in shows(x)&shows(y),'路径未核实')
                ensure(n==2+int(x!=i)+int(y!=ids[1]),'路径长度错误')
                for side,a,v in zip(('left','right'),ids,(x,y)):
                    if a!=v:ensure(task.control['permissions'] in ('both',side) and table.parent.get(a)==v,'路径越过授权范围')
                ensure(all(z['cost']>=n or not z['hits'] for z in task.control['expanded']),'未选择最短可行路径')
        if k=='medium':
            vals=[clean(src[j]['technique']) for j in ids]
            ensure((len(ids)==1 and clean(val)==vals[0]) or (len(ids)>1 and [clean(x) for x in val]==vals),'技法与端点未对齐')
        if k=='category':ensure(all(src[j]['type']==val for j in ids),'类别与端点未对齐')
        if k=='year':ensure(clean(src[i]['creation_date'])==val,'年代文本不符')
        if k=='bounds':ensure(val==[src[i]['creation_date_earliest'],src[i]['creation_date_latest']],'年份上下限不符')
    task.e.inspector.audit(task)
