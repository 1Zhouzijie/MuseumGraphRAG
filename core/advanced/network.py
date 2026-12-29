"""V7. Derive a weighted artwork projection, Leiden levels and source-linked reports."""
import csv,math,json,re,random,os
from collections import Counter,defaultdict,deque
from .setup import ROOT,CACHE,filehash
from .cloud import read,save,digest
from .evidence import lines
from backend.hybrid_index import np
from scipy import sparse
from .planning import unique
from backend.phase3 import TEXT
P=ROOT/'data/communities'
MATRIX=P/'network.npz';REPORT=P/'summaries.json'
GRAPH=ROOT/'data/knowledge/tugraph/graph'
FEATURES={'CREDITS_CREATOR':('Creator','共同署名',4.5),'EXHIBITED_IN':('Exhibition','共同参展',2.4),
 'USES_TECHNIQUE':('Technique','技法词项相同',1.65),'HAS_CONTEXT':('TextConcept','共同主题',2.1),
 'MENTIONS_PERSON':('TextPerson','共同提及人物',2.8),'MENTIONS_PLACE':('TextPlace','共同提及地点',1.3),
 'MENTIONS_STORY':('TextStory','共同典故',3.2),'PART_OF':('Artwork','组作关系',5.0)}
def table(k,typ='edges'):
    with (GRAPH/typ/(k+'.csv')).open(encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)

def create():
    from scripts.phase4_freeze import verify
    frame=verify()
    import igraph as ig,leidenalg
    ids=sorted(int(r['id']) for r in table('Artwork','vertices'));pos={a:j for j,a in enumerate(ids)}
    members=defaultdict(set);info={};records=defaultdict(dict)
    allow={(r['artwork_id'],r['rel'],r['key']) for r in lines(ROOT/'data/retrieval/release/published.jsonl')}
    labels={}
    for rel,(kind,desc,s) in FEATURES.items():
        labels[kind]={r['id']:r.get('zh') or r.get('name_simplified') or r.get('title_simplified') or r.get('name') or r.get('title') for r in table(kind,'vertices')}
        for row in table(rel):
            a=int(row['SRC_ID']);b=row['DST_ID']
            if rel in TEXT and (a,rel,b) not in allow:continue
            f=rel+'|'+b
            members[f].add(pos[a])
            info[f]=dict(rel=rel,target=b,kind=kind,label=labels[kind][b],weight=s)
            records[str(a)][f]=row.get('source_path') or row.get('field')
            if rel=='PART_OF':
                members[f].add(pos[int(b)]);records[b][f]='id'
    rr=[];cc=[];vals=[];used=[]
    for f,group in sorted(members.items()):
        n=len(group)
        if n<2 or n>240:continue
        ix=len(used);used.append(f)
        w=info[f]['weight']/math.sqrt(n-1)
        info[f].update(contribution=w,support=n)
        for v in sorted(group):rr.append(v);cc.append(ix);vals.append(math.sqrt(w))
    # Co-occurrence graph, positive edges only. Symmetric union of each row's top-18.
    B=sparse.csr_matrix((vals,(rr,cc)),shape=(len(ids),len(used)))
    M=(B@B.T).tocsr();M.setdiag(0);M.eliminate_zeros();M.sort_indices()
    for j in range(len(ids)):
        a,b=M.indptr[j:j+2]
        order=np.argsort(-M.data[a:b],kind='stable')
        M.data[a+order[18:]]=0
    M.eliminate_zeros();M=M.maximum(M.T).tocsr();M.sort_indices()
    sparse.save_npz(MATRIX,M,compressed=True)
    U=sparse.triu(M,k=1).tocoo()
    g=ig.Graph(n=len(ids),edges=list(zip(U.row.tolist(),U.col.tolist())),directed=False)
    g.es['weight']=U.data.tolist()
    def partition(graph,res):
        part=leidenalg.find_partition(graph,leidenalg.RBConfigurationVertexPartition,weights='weight',n_iterations=-1,resolution_parameter=res,seed=85127)
        return part
    part=partition(g,1.)
    degrees=np.asarray(M.sum(axis=1)).ravel()
    tags=defaultdict(list);types={int(r['SRC_ID']):r['DST_ID'] for r in table('HAS_TYPE')}
    kinds={r['id']:r['name_zh'] for r in table('ObjectType','vertices')}
    for r in lines(ROOT/'data/retrieval/release/published.jsonl'):
        if r['rel'] in ('HAS_CONTEXT','CATALOG_PERIOD'):tags[r['artwork_id']].append(r['zh'] or r['name'])
    def top(counter,n=3):return sorted(counter.items(),key=lambda x:(-x[1],x[0]))[:n]
    def summarize(indices):
        works=sorted(ids[i] for i in indices)
        main=top(Counter(kinds[types[i]] for i in works))
        themes=top(Counter(k for i in works for k in tags[i]),5)
        strength=np.asarray(M[indices,:][:,indices].sum(axis=1)).ravel()
        reps=[ids[indices[t]] for t in np.argsort(-strength,kind='stable')[:5]]
        return dict(count=len(works),members=works,types=main,tags=themes,seeds=reps,
                    text='、'.join(f'{v} {n} 条' for v,n in main)+('。常见著录或主题有'+'、'.join(f'{v} {n} 条' for v,n in themes[:3]) if themes else ''))
    groups=[]
    for group in sorted((sorted(c) for c in part if len(c)>1),key=lambda c:(-len(c),c[0])):
        row=summarize(group);row['id']=len(groups)+1
        row['children']=[]
        if len(group)>=30:
            sub=g.induced_subgraph(group)
            for child in sorted(partition(sub,1.3),key=lambda s:(-len(s),min(s))):
                row['children'].append(summarize(sorted(group[i] for i in child)))
        groups.append(row)
    isolated=[ids[i] for i,x in enumerate(degrees) if x==0]
    assert sum(r['count'] for r in groups)+len(isolated)==len(ids)
    assert all(not x['children'] or sum(q['count'] for q in x['children'])==x['count'] for x in groups)
    desc=dict(frozen=frame['fingerprint'],nodes=len(ids),edges=int(U.nnz),groups=len(groups),subgroups=sum(len(d['children']) for d in groups),
              isolated=len(isolated),modularity=round(g.modularity(part.membership,weights='weight'),7),seed=85127,top_neighbors=18,
              max_frequency=240,matrix_sha=filehash(MATRIX),ids=ids,orphans=isolated,communities=groups)
    save(REPORT,desc)
    save(P/'projection.json',dict(features={f:info[f] for f in used},records={a:{f:v for f,v in fs.items() if f in info and 'support' in info[f]} for a,fs in records.items()}))
    save(P/'fingerprint.json',{p.name:filehash(p) for p in (MATRIX,REPORT,P/'projection.json')})
    print({k:v for k,v in desc.items() if k not in ('ids','orphans','communities')})
class Network:
    def __init__(self):
        sig=read(P/'fingerprint.json')
        if not all(filehash(P/k)==v for k,v in sig.items()):raise ValueError('社区版本错误')
        self.spec=read(REPORT);self.ids=self.spec['ids'];self.pos={x:i for i,x in enumerate(self.ids)}
        self.matrix=sparse.load_npz(MATRIX)
        assert self.matrix.shape==(len(self.ids),len(self.ids)) and (self.matrix-self.matrix.T).nnz==0
        degree=np.asarray(self.matrix.sum(axis=1)).ravel()
        self.dangling=degree==0
        self.trans=(sparse.diags(1/np.where(degree==0,1,degree))@self.matrix).T.tocsr()
        evidence=read(P/'projection.json');self.features=evidence['features']
        self.links={int(k):v for k,v in evidence['records'].items()}
        self.groups=self.spec['communities']
        self.membership={i:c['id'] for c in self.groups for i in c['members']}
    def ppr(self,weights,alpha=.85):
        seed=np.zeros(len(self.ids))
        for i,value in weights.items():
            if i in self.pos and value>0:seed[self.pos[i]]=value
        if not seed.sum():return {},0,0.
        seed/=seed.sum();prior=seed.copy()
        for step in range(1,151):
            nxt=(1-alpha)*seed+alpha*(self.trans@prior+prior[self.dangling].sum()*seed)
            err=float(np.abs(nxt-prior).sum());prior=nxt
            if err<1e-9:break
        assert np.isclose(prior.sum(),1.) and (prior>=0).all()
        return {self.ids[j]:float(prior[j]) for j in np.argsort(-prior,kind='stable') if prior[j]>0},step,err
    def path(self,src,dst):
        todo=deque([src]);prev={src:None}
        while todo:
            i=todo.popleft()
            if i==dst:break
            j=self.pos[i];a,b=self.matrix.indptr[j:j+2]
            for k in self.matrix.indices[a:b]:
                target=self.ids[k]
                if target not in prev:todo.append(target);prev[target]=i
        rev=[dst]
        while rev[-1]!=src:rev.append(prev[rev[-1]])
        return rev[::-1]
    def display_edge(self,pack,a,b):
        share=set(self.links.get(a,{}))&set(self.links.get(b,{}))
        f=min(share,key=lambda t:(-self.features[t]['contribution'],t))
        data=self.features[f];rel=data['rel'];target=data['target'];kind=data['kind']
        for i in (a,b):
            if rel=='PART_OF' and str(i)==target:pack.art(i);continue
            pack.edge(i,rel,kind,target,data['label'],field=self.links[i][f])
        return (FEATURES[rel][1]+' · '+data['label'],[pack.source(i,self.links[i][f]) for i in (a,b)],data)
    def verify_edges(self,pack,triples):
        wanted=defaultdict(set)
        for a,b,info in triples:
            for i in (a,b):
                if info['rel']=='PART_OF' and str(i)==info['target']:continue
                wanted[info['rel']].add((i,info['target']))
        for rel,t in wanted.items():
            kind=FEATURES[rel][0]
            ids=sorted(set(a for a,k in t))
            rows=pack.query(f'MATCH (a:Artwork)-[r:{rel}]->(n:{kind}) WHERE a.id IN {ids} RETURN a.id,n.id')
            if not t<={(i,str(k)) for i,k in rows}:raise ValueError('投影关系与实库不符')
    def related(self,pack):
        seeds=pack.p['ids'];scores,n,residual=self.ppr({i:1 for i in seeds})
        same='同社区' in pack.p['original']
        groups={self.membership[i] for i in seeds if i in self.membership}
        eligible=[i for i in scores if i not in seeds and pack.engine.sources.data[i]['record_type']=='object'
                  and (not same or self.membership.get(i) in groups)]
        ids=eligible[:pack.p['take'] or 5]
        if not ids:return pack.fail('指定作品在投影网络中没有可推荐的关联作品。')
        triples=[]
        pack.guard(seeds+ids)
        report=[]
        for j,i in enumerate(ids):
            path=min((self.path(a,i) for a in seeds if a in self.pos and self.ppr_reachable(a,i)),key=len)
            paths=[];src=[]
            for a,b in zip(path,path[1:]):
                label,fields,trip=self.display_edge(pack,a,b)
                triples.append((a,b,trip));paths.append(label);src.extend(fields)
            proof=' → '.join(paths)
            s=f"{j+1}. {pack.label(i)}，PPR 得分 {scores[i]:.5f}。关联依据为{proof}。"
            pack.fact(s,src,excerpt=' → '.join(pack.label(a) for a in path),artwork_id=i,path_ids=path,ppr=scores[i])
            report.append(pack.candidate(i,['PPR '+str(round(scores[i],6)),proof],graph_rank=j+1))
        self.verify_edges(pack,triples)
        pack.focus=ids
        pack.meta.update(method='个性化 PageRank · 按图上关联强度推荐独立藏品',channels=dict(graph=len(scores)),total=len(eligible),filters=['与起点同社区'] if same else [],
            candidates=report,ppr=dict(steps=n,residual=residual,damping=.85,seed=seeds),notes=['仅表示图结构上的接近程度。推荐路径为可回查的关联依据，不能推断作者影响。'])
        pack.warnings.append('图上接近不代表艺术史上的直接影响。')
        return pack
    def ppr_reachable(self,a,b):
        if not hasattr(self,'cc'):self.cc=sparse.csgraph.connected_components(self.matrix,directed=False)[1]
        return self.cc[self.pos[a]]==self.cc[self.pos[b]]
    def global_view(self,pack):
        q=pack.p['original'];spec=self.spec
        m=re.search(r'(?:社区|社群|主题群)(?:编号|第|号)?\s*(\d+)(?:\.(\d+))?',q)
        if m and not 1<=int(m[1])<=len(self.groups):return pack.fail('没有该社区编号，请先打开全局概览。')
        home=self.groups[int(m[1])-1] if m else None
        terms=unique(t for c in self.groups for t,_ in c['types']+c['tags'] if t in q)
        detail=None
        if m and m[2]:
            if not 1<=int(m[2])<=len(home['children']):return pack.fail('没有该子社区编号，请先查看上一级社区。')
            detail=home['children'][int(m[2])-1]
            blocks=[detail]
        elif home:
            blocks=home['children'] or [home]
        else:
            blocks=sorted(self.groups,key=lambda g:-sum(n for t,n in g['tags']+g['types'] if t in terms))
            if terms:blocks=[c for c in blocks if any(t in terms for t,_ in c['tags']+c['types'])]
        if not blocks:return pack.fail('社区摘要中没有命中的主题，请改用具体作品或原文检索。')
        chosen=blocks[:pack.p['take'] or 4]
        reps=unique(i for c in chosen for i in c['seeds'][:2]);pack.guard(reps)
        if home:
            head=f"社区 {home['id']} 共 {home['count']} 条记录。{home['text']}。包含 {len(home['children'])} 个细分社区。"
        else:
            head=f"在 {spec['nodes']:,} 条编目中，{spec['nodes']-spec['isolated']:,} 条形成 {spec['groups']} 个社区，另有 {spec['isolated']} 条在投影后孤立。"
        # Types counted directly across all matching catalogue records, never inferred from the top tags.
        req=re.search(r'多少|总量|总数|数量|占比|几件|几条|统计|类别分布|类型分布',q)
        if req:
            scope=set((detail or home or {}).get('members',self.ids))
            pairs=pack.query('MATCH (a:Artwork)-[r:HAS_TYPE]->(t:ObjectType) RETURN a.id,t.name_zh')
            counter=Counter(label for i,label in pairs if i in scope)
            if sum(counter.values())!=len(scope):raise ValueError('类别汇总未对齐实库')
            chosen_types=[k for k in counter if k in q]
            if chosen_types or re.search('类型|类别',q):
                counts=sorted(counter.items(),key=lambda x:(-x[1],x[0]))
                visible=[(t,n) for t,n in counts if t in chosen_types] if chosen_types else counts[:6]
                head+=('按所查范围计，' if chosen_types else '数量前六类为')+'、'.join(f'{t} {n} 条（{n/len(scope):.1%}）' for t,n in visible)+'。'
                pack.meta.update(type_totals=counts,scope_count=len(scope))
        pack.fact(head,[pack.source(i,'id') for i in reps[:2]],scope='冻结作品网络 · 含部件，按编目记录计',count=home['count'] if home else spec['nodes'],
                  excerpt='冻结指纹 '+spec['frozen'][:12]+' · Leiden · 作品级汇总，所附页面仅为样本。')
        summary=[];triples=[]
        for n,c in enumerate(chosen):
            idx=str(c['id']) if 'id' in c else str(home['id'])+'.'+(m[2] if detail else str(n+1))
            ids=c['seeds'][:5 if detail else 2]
            for a in ids:pack.art(a)
            for j,b in enumerate(ids[1:]):
                for a in ids[:j+1]:
                    if self.matrix[self.pos[a],self.pos[b]]>0:
                        _,_,feature=self.display_edge(pack,a,b);triples.append((a,b,feature));break
            txt=f"社区 {idx} · {c['count']} 条。{c['text']}。代表记录为"+'、'.join(pack.label(a) for a in ids)+'。'
            pack.fact(txt,[pack.source(i,'type, culture') for i in ids],scope='社区 '+idx,count=c['count'],excerpt='样本馆藏号 '+'、'.join(pack.item(i)['number'] for i in ids))
            summary.append(dict(id=idx,count=c['count'],tags=c['tags'],types=c['types'],seeds=ids,text=c['text']))
        if detail:
            reps=detail['seeds'];pack.guard(reps)
        self.verify_edges(pack,triples)
        pack.focus=reps
        pack.meta.update(method='Leiden 社区发现 · 作品、子社区、社区与全局分层汇总',channels=dict(graph=len(self.ids)),communities=summary,
            level='子社区' if detail else '社区' if home else '全局',parent=home['id'] if home else None,
            total=len(blocks),candidates=[pack.candidate(i,['社区代表记录']) for i in reps],
            notes=['仅展示摘要排名靠前的社区。分类和主题分别统计，标签可重叠。'])
        pack.warnings.append('摘要使用冻结图全量计数，含部件与组作。下方作品为代表记录。')
        return pack
if __name__=='__main__':create()

