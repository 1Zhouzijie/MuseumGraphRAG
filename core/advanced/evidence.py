"""Live graph reads and evidence assembly shared by the UI and the benchmarks."""
from collections import defaultdict
from .planning import RELS, NAMES, unique
from .setup import ROOT
from .cloud import read
from backend.phase3 import TEXT,CATALOG
from backend.study_search import show_rows
import json,re

def lines(p):return map(json.loads,p.read_bytes().splitlines())
class Sources:
    def __init__(self,store):
        self.data={x['id']:x for x in lines(ROOT/'data/curation/records/evidence.jsonl')}
        self.support=defaultdict(list)
        self.published={}
        for row in lines(ROOT/'data/retrieval/release/published.jsonl'):
            self.published[row['artwork_id'],row['rel'],row['key']]=row
        for obs in lines(ROOT/'data/knowledge/records/mentions.jsonl'):
            trip=obs['artwork_id'],obs['rel'],obs['key']
            if trip not in self.published:continue
            base=self.published[trip]
            if any(obs[k]!=base[k] for k in ('kind','name','zh')):raise ValueError('提及标识不一致')
            item=self.data[trip[0]]
            f=obs['field'];at=obs['start'];word=obs['surface']
            src=item['culture'][int(f[8:-1])] if f.startswith('culture[') else item[f]
            if src[at:at+len(word)]!=word or not word in obs['quote'] or not obs['quote'] in src:
                raise ValueError('提及来源不符')
            self.support[trip].append(obs)
        if set(self.published)!=set(self.support) or any(self.support[k][0]!=v for k,v in self.published.items()):
            raise ValueError('首证据未对齐')
        self.size=sum(map(len,self.support.values()))

class Pack:
    def __init__(self,engine,plan):
        self.engine=engine;self.p=plan;self.query_log=[]
        self.nodes={};self.edges={};self.facts=[];self.cards=[]
        self.meta=dict(mode='graph',method='有类型约束的图查询',channels={},filters=[],candidates=[],notes=[],rounds=[])
        self.warnings=list(plan['notes']);self.focus=list(plan['ids'])
        self.pool=engine.search.pool
        self.complete=True
        self.reason=''
    def query(self,s):
        rows=self.engine.db.query(s)
        self.query_log.append(dict(script=s,rows=len(rows)))
        return rows
    def guard(self,ids):
        ids=unique(ids)
        if not ids:return
        if not all(type(i) is int and i in self.pool.data for i in ids):raise ValueError('作品编号越界')
        for start in range(0,len(ids),80):
            part=ids[start:start+80]
            items=self.query(f"MATCH (a:Artwork) WHERE a.id IN {part} RETURN a.id,'CMA ' + a.accession_number,a.title")
            if {r[0] for r in items}!=set(part) or any(r[1]!='CMA '+self.pool.data[r[0]]['number'] for r in items):
                raise ValueError('馆藏号与冻结版不一致')
    def item(self,i):return self.pool.data[i]
    def label(self,i):
        a=self.item(i);return f"《{a['title']}》（{a['number']}）"
    def source(self,i,field,**extra):
        a=self.item(i);return dict(id=i,field=field,title=a['title'],url=a['url'],**extra)
    def art(self,i):
        a=self.item(i);node='Artwork:'+str(i)
        self.nodes[node]=dict(id=node,label='Artwork',name=a['title'],accession_number=a['number'],url=a['url'])
        return node
    def edge(self,i,rel,kind,k,name,**attrs):
        root=self.art(i);target=kind+':'+str(k)
        self.nodes.setdefault(target,dict(id=target,label=kind,name=name))
        self.edges[root,rel,target]=dict(source=root,target=target,label=rel,**attrs)
    def graph(self):return dict(nodes=list(self.nodes.values()),edges=list(self.edges.values()))
    def card(self,i,text,reason='',**extra):
        if not text.strip():return
        a=self.item(i)
        self.cards.append(dict(id=i,title=a['title'],num=a['number'],url=a['url'],text=text,reason=reason,**extra))
    def fact(self,text,sources,**data):
        f=dict(id='S'+str(len(self.facts)+1),text=text,sources=sources,data=data)
        self.facts.append(f);return f
    def candidate(self,i,hits=None,**scores):
        a=self.item(i)
        return dict(id=i,title=a['title'],accession=a['number'],hits=hits or [],**scores)
    def text_edges(self,ids,rels,keys=None,field=''):
        # The first edge must exist in TuGraph even when we cite a secondary occurrence.
        found=self.engine.passages.live(self.query,rels,ids,keys or set(),'')
        result=defaultdict(dict)
        for (rel,k),by in found.items():
            for i in by:
                ev=self.engine.sources.support[i,rel,k]
                if field and rel in TEXT:ev=[a for a in ev if a['field']==field]
                if ev:result[rel,k][i]=ev
        return result
    def attach(self,row):
        self.edge(row['artwork_id'],row['rel'],'Text'+row['kind'],row['key'],row['zh'] or row['name'],
                  **{k:row[k] for k in ('field','surface','quote','start','method')})
    def add_text(self,entries,kind,common=False):
        first=entries[0];ids=unique(x['artwork_id'] for x in entries)
        names='与'.join(self.label(a) for a in ids)
        by_subject={i:unique(x['surface'] for x in entries if x['artwork_id']==i) for i in ids}
        shared=[s for s in by_subject[ids[0]] if all(s in by_subject[i] for i in ids)]
        # A second mention is proof of the same entity, not a second answer.
        values=shared[:1] if shared else unique(by_subject[i][0] for i in ids)
        terms='、'.join(values)
        word=(first['zh']+'（'+terms+'）') if first['zh'] else terms
        if common and not shared:word+='，两端用词不同，按同一规范实体关联'
        q=('共同' if common else '')+NAMES[kind]
        for x in entries:self.attach(x)
        src=[self.source(r['artwork_id'],r['field'],surface=r['surface'],start=r['start'],excerpt=r['quote']) for r in entries]
        self.fact(f"{names}的{q}为{word}。",src,relation=first['rel'],evidence_kind='passage_relationship',evidence=entries,
                  key=first['key'],name=first['name'],zh=first['zh'],excerpt=first['quote'],values=values)
    def fail(self,why):
        self.reason=why;self.complete=False;return self

def structured(pack):
    p=pack.p;ids=p['ids']
    if not ids or len(ids)>12:return pack.fail('请提供 1 到 12 条明确的馆藏记录。')
    pack.guard(ids)
    rels=unique(RELS[k] for k,_ in p['tasks'] if RELS[k] in TEXT+CATALOG)
    found=pack.text_edges(ids,rels,field=p['field'])
    shows=show_rows(pack.query,ids) if any(k=='show' for k,_ in p['tasks']) else {}
    credits=defaultdict(dict)
    if any(k=='credit' for k,_ in p['tasks']):
        qry=f'MATCH (a:Artwork)-[r:CREDITS_CREATOR]->(n:Creator) WHERE a.id IN {ids} RETURN a.id,n.id,n.name,n.name_simplified,r.role,r.qualifier,r.source_path'
        for i,k,en,zh,role,qual,field in pack.query(qry):
            if re.search('绘画作者|谁画|谁绘|画家是谁',p['original']) and role not in ('artist','painter'):continue
            credits[i][k]=dict(name=en,zh=zh or '',role=role or '',qual=qual or '',field=field)
    values=defaultdict(list)
    def item(i,x):
        if x not in values[i]:values[i].append(x)
    for name,op in p['tasks']:
        rel=RELS[name]
        sets=[ids] if op=='common' else [[i] for i in ids]
        pack.meta['filters'].append(('求交集 · ' if op=='common' else '逐件 · ')+NAMES[name])
        for group in sets:
            before=len(pack.facts)
            label='与'.join(pack.label(i) for i in group)
            action='共同' if op=='common' else ''
            if name=='show':
                joint=set.intersection(*(set(shows.get(i,{})) for i in group))
                for k in sorted(joint):
                    e=shows[group[0]][k];src=[]
                    for i in group:
                        d=shows[i][k]
                        pack.edge(i,rel,'Exhibition',k,d['title'],field=d['field'])
                        src.append(pack.source(i,d['field']));item(i,'展览ID '+k)
                    pack.fact(f"{label}{action}参加《{e['title']}》（展览编号 {k}）。",src,exhibition_id=k,exhibition=e['title'],relation=rel,values=[k])
            elif name=='credit':
                joint=set.intersection(*(set(credits[i]) for i in group))
                for k in sorted(joint):
                    src=[];labels=[];quals=[]
                    for i in group:
                        d=credits[i][k];n=d['zh'] or d['name'];qual=d['qual']
                        pack.edge(i,rel,'Creator',k,n,field=d['field'],qualifier=qual,role=d['role'])
                        src.append(pack.source(i,d['field']));pref='传为／attributed to ' if qual=='attributed to' else ((qual+' ') if qual else '')
                        labels.append(f"{pack.label(i)}署名为{pref}{n}（{d['name']}，{d['role']}）")
                        item(i,'署名 '+pref+d['name']+' '+d['role']);quals.append(qual)
                    pack.fact('，'.join(labels)+'。',src,creator=n,qualifier='、'.join(unique(filter(None,quals))),relation=rel,values=[d['name']])
            else:
                for (typ,k),by in sorted(found.items()):
                    if rel!=typ or not set(group)<=by.keys():continue
                    rows=[]
                    for i in group:
                        # Keep all supports, with one canonical answer per subject where possible.
                        rr=by[i]
                        rows.extend(rr)
                        item(i,NAMES[name]+' '+rr[0]['surface'])
                        for obs in rr:item(i,obs['field']+' '+obs['quote'])
                    pack.add_text(rows,name,op=='common')
            if before==len(pack.facts):
                pack.complete=False
                pack.warnings.append(label+'未查到'+action+NAMES[name]+'的可用依据。')
    if not pack.facts:return pack.fail('没有可核验的记录，无法确认所问内容。')
    # Large results are explicitly marked. Do not truncate a common pair to one side.
    if len(pack.facts)>18:
        pack.warnings.append('仅列出前 18 条依据，请缩小范围。')
        pack.facts=pack.facts[:18];pack.complete=False
    for i in ids:
        if values[i]:pack.card(i,' | '.join(values[i])[:1800],'对象与关系已逐项核对')
    pack.meta.update(channels={'graph':len(ids)},total=len(ids),candidates=[pack.candidate(i,['确认对象'],graph_rank=n+1) for n,i in enumerate(ids)])
    return pack

