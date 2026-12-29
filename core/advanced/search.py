"""V6. Typed lookup, multilingual expansion, adaptive retrieval, feedback and reranking."""
from collections import defaultdict
import re,math
from .models import pairs
from .planning import key,unique,GLOSSARY
from backend.phase3 import TEXT
from backend.study_search import ranked
from backend.model import Unavailable

def raw_text(pack,i):
    a=pack.engine.sources.data[i];field=pack.p['field']
    return ' '.join((a[k] or '') for k in ('description','did_you_know') if not field or k==field).strip()
def best_chunk(s,query,limit=800):
    if len(s)<=limit:return s
    targets={t for t in re.findall('[a-z]+',query.lower()) if len(t)>3}
    steps=list(range(0,len(s)-limit,limit//2))+[len(s)-limit]
    return max((s[t:t+limit] for t in steps),key=lambda x:len(set(re.findall('[a-z]+',x.lower()))&targets))
def match_terms(s):
    return {t for t in re.findall(r'[a-z0-9]+',s.casefold()) if len(t)>=3}
def coverage(text,groups):
    if not groups:return 0.
    words=match_terms(text)
    subset=[match_terms(x) for x in groups if match_terms(x)]
    return sum(len(terms&words)/len(terms) for terms in subset)/max(1,len(subset))
def lookup_groups(pack):
    sets=[];store=pack.engine.passages
    for g in pack.p['groups']:
        sets.append(set().union(*(store.by_key.get(k,set()) for k in g['keys'])))
    if not sets:return None
    ids=sorted(set.intersection(*sets))
    pool=set()
    for i in ids:
        if all(any((i,r,k) in pack.engine.sources.support and any(not pack.p['field'] or x['field']==pack.p['field']
                for x in pack.engine.sources.support[i,r,k]) for r in TEXT for k in g['keys']) for g in pack.p['groups']):pool.add(i)
    return pool

def stage5(pack):
    """Fixed RRF baseline with the same plan, no pair encoder or feedback."""
    return search(pack,5)
def search(pack,level=6,retry=False):
    p=pack.p;meta=pack.meta
    q=p['original'];pool=pack.pool
    groups=p['groups'];terms=[v for a,v in p['clues']]
    hints=unique([v for k,v in GLOSSARY.items() if k in q]+terms)
    missing=p.get('missing',[])
    must=lookup_groups(pack)
    hard=must is not None and (not missing or re.search('明确提到|文字.*提[到及]|提[到及].*同时|简介[里中]?提|原词|同时提',q))
    if must is not None and not must and hard:
        return pack.fail('指定实体在所限来源中没有共同的已发布关系。')
    exact=bool(hard and groups and not missing)
    if hard and missing and not p['clues']:return pack.fail('仍有未解析的条件，请将它们分开列出再查。')
    meta.update(filters=[g['term'] for g in groups]+([p['field']] if p['field'] else []),
        method='按规范实体分组求交，回读每个条件的原文。' if exact else '词项与 E5 召回，按需补查，跨编码器联合阅读问题与原文。')
    meta['notes'].append('检索提示词只用于召回，不能充当已核验关系。')
    if missing:meta['notes'].append('需回原文核实的条件：'+'、'.join(missing))
    query=' '.join(unique([q,p['rewrite'],*hints]))
    meta.update(query=query,vector_query=p['rewrite'] or q,vector_model='multilingual-e5-small · INT8')
    gorder=sorted(must or [],key=lambda i:(-len(raw_text(pack,i)),i))
    if exact:
        # Exact set operations require no semantic ranking, even when many records match.
        rank=[dict(id=i,graph_rank=n+1) for n,i in enumerate(sorted(gorder,key=lambda i:pack.item(i)['number']))]
        meta.update(channels={'graph':len(rank)},exact=True)
        meta['rounds'].append(dict(step='实体交集',pool=len(rank)))
        limit=min(len(rank),p['take'] or 12)
    else:
        meta['mode']='hybrid'
        bm=ranked(pool.bm.scores(query))[:72]
        e5=ranked(pool.dense(q))[:72]
        windows=[('原问词项',bm,1.),('原问语义',e5,1.)]
        depth=15 if level==5 else 26
        candidates=unique(bm[:depth]+e5[:depth]+gorder[:depth])
        meta['rounds'].append(dict(step='初查',pool=len(candidates)))
        if level>=6:
            # First feedback round. Low lexical agreement or composite queries get independent probes.
            agreement=len(set(bm[:8])&set(e5[:8]))
            if agreement<4 or len(terms)>1 or retry:
                if p['rewrite']:windows.append(('英文复查',ranked(pool.dense(p['rewrite']))[:72],1.2))
                for part in unique(terms)[:4]:
                    windows.append(('线索 '+part,ranked(pool.bm.scores(part))[:72],.55))
                candidates=unique(candidates+[i for _,order,_ in windows[2:] for i in order[:12]])
                if len(windows)>2:meta['rounds'].append(dict(step='跨语言与分条件补查',pool=len(candidates),agreement=agreement))
            if retry:
                # The correction pass revisits original raw fields. Relax semantic ranking, never hard predicates.
                windows.append(('描述复查',ranked(pool.dense(' '.join(terms) or query))[:90],1.3))
                candidates=unique(candidates+[i for _,a,_ in windows for i in a[:40]])
                meta['rounds'].append(dict(step='证据不足后扩大召回',pool=len(candidates)))
        walk={}
        if level>=7 and not hard:
            seeds=defaultdict(float)
            for _,lst,weight in windows[:3]:
                for j,i in enumerate(lst[:6]):seeds[i]+=weight/(j+1)
            walk,n,err=pack.engine.net.ppr(seeds)
            extra=[i for i in walk if i not in seeds and raw_text(pack,i)][:10]
            candidates=unique(candidates+extra)
            meta.update(ppr=dict(steps=n,residual=err,damping=.85,seed=list(seeds)))
            meta['rounds'].append(dict(step='PPR 局部扩展',pool=len(candidates)))
        if hard:candidates=[i for i in candidates if i in must] or gorder
        candidates=[i for i in candidates if raw_text(pack,i)]
        if not candidates:return pack.fail('没有可用于本次文字检索的馆藏原句。')
        graphs=pack.text_edges(candidates,list(TEXT),field=p['field'])
        freq=defaultdict(set)
        for (rel,k),by in graphs.items():
            for i in by:freq[i].add(rel)
        if not gorder:gorder=sorted(freq,key=lambda i:(-len(freq[i]),i))
        idx=[{i:j+1 for j,i in enumerate(t)} for t in (gorder,bm,e5)]
        allranks=[({i:j+1 for j,i in enumerate(t)},w) for _,t,w in windows]
        rank=[]
        for i in candidates:
            text=raw_text(pack,i)
            g,b,d=(a.get(i) for a in idx)
            rrf=sum(w/(60+m[i]) for m,w in allranks if i in m)+((2 if level==5 or hard else .40)/(60+g) if g else 0)
            cov=coverage(text,terms or hints)
            ppr=walk.get(i,0)
            rank.append(dict(id=i,graph_rank=g,bm25_rank=b,vector_rank=d,ppr=round(ppr,7),rrf=round(rrf,8),coverage=round(cov,5),score=round(rrf+.08*cov+.04*math.sqrt(ppr),7)))
        rank.sort(key=lambda r:(-r['score'],r['id']))
        meta.update(channels=dict(graph=len(gorder),bm25=len(bm),vector=len(e5)),pool_ids=[r['id'] for r in rank])
        if level>=6:
            # Include channel heads to prevent fused recall from silently deleting a unique semantic hit.
            shortlist=unique([r['id'] for r in rank[:(24 if retry else 12)]]+[i for _,l,_ in windows for i in l[:3] if i in candidates])
            if walk:shortlist=unique(shortlist+extra[:3])
            byid={r['id']:r for r in rank}
            cross_query=p['rewrite'] or q
            ce=pairs('rank').predict([(cross_query,pack.item(i)['title']+' '+best_chunk(raw_text(pack,i),query,720)) for i in shortlist])
            for i,v in zip(shortlist,ce):
                r=byid[i];r.update(cross=round(v,5),score=round(r['score']+.10/(1+math.exp(-max(-30.,min(30.,v)))),7))
            rank=[byid[i] for i in shortlist]
            rank.sort(key=lambda x:(-x['score'],x['id']))
            meta['rounds'].append(dict(step='Cross-Encoder 精排',pool=len(rank)))
            meta['reranked']=len(rank);meta['cross_model']='mmarco-mMiniLMv2-L12-H384-v1'
            margin=rank[0]['score']-rank[1]['score'] if len(rank)>1 else 1.
            limit=3 if margin>=.035 else 5 if margin>=.012 else 7
            limit=max(limit,min(10,p['take']))
            if retry:limit=max(8,limit)
            meta['margin']=round(margin,5)
        else:
            limit=3;meta['method']='固定候选数的 RRF 排序'
        limit=min(len(rank),limit)
        meta['notes'].append('当轮保留 '+str(limit)+' 张卡。排序分数不是匹配概率。')
    chosen=rank[:limit]
    ids=[r['id'] for r in chosen];pack.focus=ids
    pack.guard(ids)
    links=pack.text_edges(ids,list(TEXT),field=p['field'])
    meta.update(total=len(rank) if exact else len(meta['pool_ids']),topk=limit,ranked=rank)
    if exact and len(rank)>limit:pack.warnings.append(f"共 {len(rank)} 件满足已发布的实体约束，仅展示前 {limit} 件。")
    if not exact and re.search('所有|全部|列全',q):pack.warnings.append('语义召回只提供候选，不能保证穷尽全部馆藏。')
    for r in chosen:
        i=r['id'];terms_seen=[];sources=[];quotes=[];evid=[]
        for (rel,k),by in links.items():
            if i not in by:continue
            if exact and not any(k in g['keys'] for g in groups):continue
            v=by[i][0];terms_seen.append(v['surface']);evid.append(v)
            if len(evid)<=5:pack.attach(v)
            sources.append(pack.source(i,v['field'],surface=v['surface'],start=v['start'],excerpt=v['quote']))
            quotes.append(v['quote'])
        if hard and any(not any(v['key'] in g['keys'] for v in evid) for g in groups):raise ValueError('实体条件与实库不符')
        pack.art(i)
        hits=[]
        if 'cross' in r:hits.append('Cross-Encoder '+str(r['cross']))
        if 'coverage' in r:hits.append('词项覆盖 '+str(round(r['coverage']*100))+'%')
        meta['candidates'].append(pack.candidate(i,hits,**{k:v for k,v in r.items() if k!='id'}))
        if exact:
            text='馆方文字提及 '+'、'.join(terms_seen)+' | '+' | '.join(unique(quotes))
            shown=unique(x['zh']+'（'+x['surface']+'）' if x['zh'] else x['surface'] for x in evid)
            lead=pack.label(i)+'的文字提及'+'、'.join(shown)+'。'
        else:
            doc=pack.engine.sources.data[i]
            included=[t for t in ('description','did_you_know') if doc[t] and (not p['field'] or p['field']==t)]
            excerpt=best_chunk(raw_text(pack,i),query,1150 if retry else 740)
            text=excerpt+(' | 提及 '+'、'.join(terms_seen[:8]) if terms_seen else '')
            sources=[pack.source(i,t) for t in included];lead=pack.label(i)+'为文字候选，需核对所列条件。'
        pack.card(i,text[:1550],' / '.join(hits) or '实体交集')
        pack.fact(lead,sources,artwork_id=i,excerpt=text,values=[pack.item(i)['number']],evidence=evid,
                  evidence_kind='passage_relationship' if exact else 'candidate',name=pack.item(i)['title'])
    return pack

