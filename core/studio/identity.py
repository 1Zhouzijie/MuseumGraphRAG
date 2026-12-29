"""Align names without treating an alias as authorship."""
from .fusion import *
from collections import Counter
import math
ALIAS_PROMPT="""任务是跨语言艺术人名匹配。仅依据每一对中文姓名与英文或拼音姓名判断能否互为译名。允许繁简、次序差异、传统转写和可靠别号，不要仅凭同姓、同朝代认同。用 yes、no、unknown 之一。输入没有人物编号、来源与参考答案。逐行输出 JSON {"rows":[[序号,"yes|no|unknown"]]}，不准漏行。"""
def bilingual(views,gw):
    names=sorted({n for view in views for n in view})
    vecs=dict(zip(names,embed(['artist name: '+n for n in names])))
    def block(v):
        query=[[j+1]+pair for j,pair in enumerate(v)]
        ans=gw.call('name9',ALIAS_PROMPT,dict(pairs=query),580,[])
        verified={x[0]:x[1] for x in ans.get('rows',[]) if isinstance(x,list) and len(x)==2 and type(x[0])==int and x[1] in ('yes','no','unknown')}
        return [verified.get(row[0],'unknown') for row in query]
    pred=[]
    with ThreadPoolExecutor(4) as pool:
        for vs in pool.map(block,[views[i:i+18] for i in range(0,len(views),18)]):pred.extend(vs)
    result=[]
    for (a,b),decision in zip(views,pred):
        sim=round(float((vecs[a]*vecs[b]).sum()),6)
        result.append(dict(embedding=sim,decision=decision))
    return result
def authority_alignment(mode):
    creators=nodes('Creator');pr=read(PROFILES)
    options=defaultdict(list)
    for k,c in creators.items():options[bases(c['name'])].append(c)
    keys=[];views=[];profiles=[]
    for k,r in pr.items():
        cand=options.get(bases(r['name']),[])
        if r['kind']!='Person' or len(cand)!=1:continue
        c=cand[0]
        if not (c['name_original'] or c['name_simplified']):continue
        view=[c['name_original'] or c['name_simplified'],r['name']]
        if view not in views:views.append(view)
        keys.append((k,c,view))
    gw=Gateway(mode,FOLDER/'proposals')
    results=bilingual(views,gw)
    for k,c,view in keys:
        prf=pr[k];r=results[views.index(view)]
        exact=bool(prf['zh'] and prf['zh'] in (c['name_original'],c['name_simplified']))
        years=[int(c[z]) if c[z].isdigit() else None for z in ('birth_year','death_year')]
        conflict_date=all(years) and prf['lifespan'] and not any(max(a,years[0])<=min(b,years[1]) for a,b in prf['lifespan'])
        quoted=any(any(n and n in v['quote'] for n in [c['name_original'],c['name_simplified']]) for v in prf['examples'])
        # Lookup bridge only. An identity candidate never creates an authorship.
        eligible=bool(r['decision']=='yes' and not conflict_date and (exact or quoted))
        profiles.append(dict(key=k,creator=int(c['id']),zh=view[0],name=view[1],eligible=eligible,agree=exact,quoted=quoted,**r))
    if mode=='replay':assert read(FOLDER/'authority.json')==profiles
    else:save(FOLDER/'authority.json',profiles)
    print('已对齐的署名检索线索',sum(x['eligible'] for x in profiles),'/',len(profiles))
