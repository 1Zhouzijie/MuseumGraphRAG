"""Conversational presentation of the same read-only retriever as the fourth trial arm."""
from collections import defaultdict
import re
from .phase3 import PassageEngine,TEXT,CATALOG,RELATIONS
from .phase_plan import is_security_request,UNSUPPORTED,preprocess
from .study_search import StudySearch, LABEL, CREDIT, NARR, SHOW, CAT, ORD, LACK, PERIOD, THEME
from scripts.phase4_freeze import verify

def render(search,found):
    req=found['req']
    graph,edges={},{}
    warnings=[]
    facts=[]
    pool=search.pool
    rows=found['rows']
    ranked=[x['id'] for x in found['ranking']]
    focus=req.ids or ranked
    all_terms=defaultdict(list)
    def node(i):
        art=pool.data[i]
        key='Artwork:'+str(i)
        graph[key]=dict(id=key,label='Artwork',name=art['title'],accession_number=art['number'],url=art['url'])
        return key
    def title(i):
        a=pool.data[i]
        return f"《{a['title']}》（{a['number']}）"
    def source(i,field):
        return dict(id=i,field=field,title=pool.data[i]['title'],url=pool.data[i]['url'])
    def fact(text,sources,**data):
        facts.append(dict(text=text,sources=sources,data=data))
    for i in focus:
        for r in rows.get(i,[]):
            joined=req.common and r['rel'] in TEXT and not req.reverse
            all_terms[(r['rel'],r['key'],None if joined else i)].append(r)
    if req.reverse and not found.get('linked'):
        # Literal clues without a typed link are candidate material only.
        for c in found['cards']:
            i=c['id']
            node(i)
            d=pool.index.docs[i]
            excerpt=d['body'][:510]
            if not excerpt:continue
            fields=[source(i,k) for k,w in [('description','description'),('did_you_know','extra')] if d[w]]
            fact(f"待核候选 {title(i)}。馆方文本片段 “{excerpt}”",fields,excerpt=excerpt,artwork_id=i)
        warnings.append('仅按线索相似度列出候选，未核实所有条件，不能据此断言完整匹配。')
    elif req.reverse:
        for i in ranked:
            entries=rows.get(i,[])
            if not entries:continue
            terms='、'.join((r['zh']+'（'+r['surface']+'）') if r['zh'] else r['surface'] for r in entries)
            fact(f"{title(i)}的馆方文字提及{terms}。",[source(i,r['field']) for r in entries],
                 excerpt='\n'.join(r['quote'] for r in entries),artwork_id=i,evidence=entries)
        if len(ranked)<found['total']:warnings.append(f"匹配 {found['total']} 件，按融合排名列出 {len(ranked)} 件。")
    for (rel,key,solo),entries in all_terms.items():
        if len(facts)>=14:break
        r=entries[0]
        kind,name,zh=search.store.names[key]
        label='Text'+kind
        target=label+':'+key
        graph[target]=dict(id=target,label=label,name=zh or name,original_name=name)
        proof=[]
        for e in entries:
            i=e['artwork_id']
            root=node(i)
            edges[root,rel,target]=dict(source=root,target=target,label=rel,**{k:e[k] for k in ('field','surface','quote','start','method')})
            proof.append(dict(**source(i,e['field']),excerpt=e['quote'],surface=e['surface'],start=e['start']))
        if req.reverse:continue
        value=zh+'（'+r['surface']+'）' if zh else r['surface']
        if solo:
            text=f"{title(solo)}{LABEL[rel]}为{value}。"
        else:
            text=f"{'与'.join(title(i) for i in focus)}共同提及{value}。两端原词分别为"+'、'.join(e['surface'] for e in entries)+'。'
        fact(text,proof,evidence_kind='passage_relationship',relation=rel,key=key,name=name,zh=zh,kind=kind,
             excerpt=r['quote'],evidence=entries)
    if SHOW in req.rels:
        seen=set()
        for i in focus:
            for sid,e in sorted(found['shows'].get(i,{}).items()):
                if len(facts)>=16 or (sid in seen and req.common):continue
                seen.add(sid)
                target='Exhibition:'+sid
                graph[target]=dict(id=target,name=e['title'],label='Exhibition')
                members=focus if req.common else [i]
                proof=[]
                for aid in members:
                    root=node(aid)
                    field=found['shows'][aid][sid]['field']
                    edges[root,SHOW,target]=dict(source=root,label=SHOW,target=target,field=field)
                    proof.append(source(aid,field))
                what='共同参加' if req.common else '参加'
                fact('与'.join(title(a) for a in members)+what+f"《{e['title']}》（展览编号 {sid}）。",
                     proof,exhibition_id=e['id'],exhibition=e['title'])
        if not seen:warnings.append('未查到满足条件的正式展览编号，旧展史线索不计入共同参展。')
    if len(facts)>=14:warnings.append('本轮仅展示部分证据，请细化关系类型。')
    if any(r in TEXT for r in req.rels) and facts:
        warnings.append('文字提及不能说明作者、产地或创作时代，归属应另查编目。')
    if req.common and any(r in TEXT for r in req.rels) and not any(k[0] in TEXT for k in all_terms):
        warnings.append('未找到两端同时有依据的文字关联。')
    if req.common and SHOW in req.rels and found['shows']:
        warnings.append('共同展览按正式展览编号求交集，不表示同日同厅展出。')
    if not facts:graph.clear();edges.clear()
    weights={c['id']:c['reason'] for c in found['cards']}
    candidates=[dict(**a,title=pool.data[a['id']]['title'],accession=pool.data[a['id']]['number'],
        hits=[weights.get(a['id'],'无可引用关系')]) for a in found['ranking']]
    notes=['图、BM25、E5 三路倒数排名融合，权重为 2、1、1。明确编号优先，文本线索复查原词。']
    if req.context:notes.append('沿用上一轮作品顺序，指代已解析到 '+ '、'.join(pool.data[i]['number'] for i in req.ids)+'。')
    if req.common:notes.append('分别查询两端，保留共同关系。明确要求分别列出的编目字段分开呈现。')
    return dict(facts=facts,focus=focus,warnings=warnings,graph=dict(nodes=list(graph.values()),edges=list(edges.values())),
        reason=req.blocked or '在可用关系中未找到满足条件的证据，不能据此作肯定判断。',
        retrieval=dict(mode='hybrid',method='先定位作品与关系，再对照原文、检验交集' if req.common else '图实体约束、词项与向量融合、原文核对',
            channels=dict(graph=len(found['graph']),bm25=len(found['sparse']),vector=len(found['dense'])),
            filters=[LABEL.get(r,r) for r in req.rels],query=found['terms'],vector_query=' '.join([*req.history,req.question]),
            vector_model=search.engine.info['vector_model'],notes=notes,total=found['total'],candidates=candidates))

class Studio(PassageEngine):
    def __init__(self,db,flash):
        locked=verify()
        super().__init__(db,flash)
        self.search=StudySearch(self)
        self.info.update(phase=4,frozen=locked['fingerprint'],metadata=len(self.search.pool.data))

    def plan(self,question,prev,calls,warnings):
        q,warning=preprocess(question)
        if is_security_request(question) or prev.get('pending') or prev.get('passage_pending'):
            return super().plan(question,prev,calls,warnings)
        previous=prev.get('reference_ids') or prev.get('art') or []
        history=[prev['question']] if prev.get('question') else []
        req=self.search.request(q,history,previous)
        def make(**extra):
            return dict(intent='study',planner='rule',enhanced=True,original=q,ids=req.ids,mentions=[],limit=6,
                        category=None,context_used=req.context,status='answered',history=history,previous=previous,**extra)
        if req.blocked and (LACK.search(q) or UNSUPPORTED.search(q)):
            return dict(make(),status='refused',reason=req.blocked)
        if len(req.ids)==1 and not req.blocked and re.search(r'能确定是|确定是|确为|是否为|真是|是由',q) and re.search(r'的作品|所[绘制作]|创作[的吗]|画的|真迹',q):
            return dict(make(),intent='credits')
        if CREDIT.search(q) and not re.search('原文提及|简介提及',q):
            return super().plan(question,prev,calls,warnings)
        if re.search('最短|旧展史|出处|原句依据|证据来源|给出原句|引用来源|共同作者|共同署名|技法|材质|按参展次数|流传记录|断代|改定|改订|到底是|传为|真实作者',q):
            return super().plan(question,prev,calls,warnings)
        if prev.get('intent')=='study' and re.search('原句|证据|来源|依据',q) and not re.search('哪|什么|提及|提到',q):
            state=prev.get('study_query')
            if state:return dict(make(),**{**state,'context_used':True})
        wanted=(req.reverse and (NARR.search(q) or req.groups)) or (req.ids and (
            CAT.search(q) or NARR.search(q) or
            (req.rels and (req.context or len(req.ids)>1 or re.search('故事|文化背景|主题|时期|朝代',q)))))
        if wanted and not req.blocked and not (len(req.ids)>2 or re.search('是否提到|是否提及|有没有提|共同展览.*日期',q)):
            if warning:warnings.append(warning)
            return make()
        return super().plan(question,prev,calls,warnings)

    def lookup(self,query,plan,calls):
        if plan['intent']!='study':return super().lookup(query,plan,calls)
        found=self.search.search('D',plan['original'],plan['history'],query,plan['previous'],limit=plan['limit'])
        return render(self.search,found)

    def decorate(self,prev,context,plan,status,pack):
        ctx,extra=super().decorate(prev,context,plan,status,pack)
        if plan['intent']=='study' and status=='answered':
            ctx['study_query']={k:plan[k] for k in ('original','history','previous','ids')}
            ctx['art']=pack['focus']
            ctx['reference_ids']=plan['previous'] if plan['context_used'] and len(plan['ids'])==1 and plan['previous'] else pack['focus']
        return ctx,extra
