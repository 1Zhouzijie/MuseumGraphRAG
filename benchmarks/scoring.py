"""Score cited facts against the raw museum snapshot and the actual graph reads."""
import itertools
import json
import re
from collections import Counter
from functools import lru_cache

from conductor.fixed import records
from scripts.clean_text import clean, plain_text


def shows(r):
    return {int(e['id']) for e in (r['exhibitions'] or {}).get('current') or [] if e.get('id')}

def fragments(r):
    yield '题名',plain_text(r['title'])
    for k in r['alternate_titles'] or []:yield '别题',plain_text(k)
    for k,name in [('description','简介'),('did_you_know','趣闻')]:
        if r.get(k):yield name,plain_text(r[k])
    for key,sub,name in [('provenance','description','流传'),('inscriptions','inscription','题记'),('citations','citation','书目')]:
        for row in r.get(key) or []:
            if row.get(sub):yield name,plain_text(row[sub])


@lru_cache(maxsize=1)
def source():return records()
def canonical(unit):return json.dumps(unit,ensure_ascii=False,sort_keys=True)
def observed(f):return [f['data']['op'],f['data']['subjects'],f['data']['value']]
def proof_value(r,k):
    if k in ('accession_number','type','technique','creation_date'):return clean(r[k])
    if k=='bounds':return [r['creation_date_earliest'],r['creation_date_latest']]
    if k=='exhibitions':return sorted(shows(r))
    raise KeyError(k)
def trusted(f,t):
    """Independently verify field, source URL, witness edges, claim value and actual graph reads."""
    try:
        d=source()
        op,ids,v=observed(f)
        required=set();seen=set()
        edges={(e['source'],e['label'],e['target'])for e in t['graph']['edges']}
        reads={row[0]for cy in t['cypher'] if cy['script'].startswith('MATCH ') and ';' not in cy['script'] for row in cy['raw'] if row and isinstance(row[0],int)}
        ref=f['sources']
        if not ref or not all(i in reads for i in ids) or len(set(ids))!=len(ids):return False
        for atom in ref:
            k=atom['field'];i=atom['id'];r=d[i]
            if atom['url']!=r['url'] or not atom['url'].startswith(('https://clevelandart.org/art/','https://www.clevelandart.org/art/')):return False
            if 'excerpt' not in atom:return False
            if k in ('题名','别题','简介','趣闻','题记','流传','书目'):
                if not atom['excerpt'] or not any(a==k and atom['excerpt']in b for a,b in fragments(r)):return False
            elif atom['excerpt']!=proof_value(r,k):return False
            seen.add((i,k))
        x=d[ids[0]];y=d[ids[-1]]
        def art(i):return 'Artwork:'+str(i)
        def edge(i,j):return (art(i),'EXHIBITED_IN','Exhibition:'+str(j))in edges
        def need(k):required.update((i,k)for i in ids)
        if op in ('type','year','number','medium'):
            field={'type':'type','year':'creation_date','number':'accession_number','medium':'technique'}[op]
            need(field);ok=len(ids)==1 and v==proof_value(x,field)
        elif op=='matches':
            need('technique');ok=v[1]is(v[0]==clean(x['technique']))
        elif op=='origin':
            bit,actual,claim,holds=v;need(actual)
            ok=holds is (actual==claim) and any(a['field']==actual and a['excerpt']==bit and a['id']==ids[0] for a in ref)
        elif op=='count':
            need('exhibitions');ex=shows(x);n=len(ex) or None
            ok=v==[v[0],n,(v[0]==n if n else None)] and all(edge(ids[0],j)for j in ex)
        elif op=='before':
            need('bounds');l,r=proof_value(x,'bounds'),proof_value(y,'bounds')
            ok=v==[l,r,'yes' if l[1]<r[0] else 'no' if r[1]<l[0] else 'overlap']
        elif op=='same':
            need('type');ok=v==[x['type'],y['type'],x['type']==y['type']]
        elif op in ('joint','shows'):
            need('exhibitions')
            vals=sorted(set.intersection(*(shows(d[i]) for i in ids)))
            ok=v==vals and all(edge(i,j) for i in ids for j in v)
        elif op=='bridge':
            need('exhibitions')
            w=f['data']['path']
            ok=len(ids)==2 and v in (0,2,4) and (len(w)==v+1 and w[0]==ids[0] and w[-1]==ids[-1] if v else not w)
            if ok and v:
                ok=len(set(w[::2]))==len(w[::2]) and len(set(w[1::2]))==len(w[1::2])
                for i,j,k in zip(w[::2],w[1::2],w[2::2]):
                    required.add((i,'exhibitions'));required.add((k,'exhibitions'))
                    ok=ok and j in shows(d[i])&shows(d[k]) and edge(i,j)and edge(k,j)
            elif ok:
                ok=not(shows(x)&shows(y))and not any((shows(a)&shows(x))and(shows(a)&shows(y))for a in d.values())
        else:return False
        return bool(ok and required<=seen and f['text'] and all(d[i]['accession_number'] in f['text'] for i in ids))
    except (ValueError,TypeError,KeyError,IndexError,AttributeError):return False

def score(row,turns):
    result=[];metrics=Counter();found={};quotes=set()
    for pos,(target,t)in enumerate(zip(row['expected'],turns)):
        issues=[]
        expected=Counter(canonical(x)for x in target['values'])
        facts=t.get('facts',[])
        predicted=Counter(canonical(observed(f))for f in facts)
        if expected-predicted:issues.append('漏答或值不符')
        if predicted-expected:issues.append('多余或错误结论')
        if t['status']!=('refused' if target['refusal'] else 'answered'):issues.append('回答状态不符')
        refs=set(re.findall(r'\[(S\d+)\]',t.get('answer','')))
        accepted=0
        for ix,f in enumerate(facts,1):
            if f['id']==f'S{ix}' and f['id'] in refs and trusted(f,t) and f['text'] in t['answer']:accepted+=1
            for z in f['sources']:
                quotes.add((str(z['id']),z['field'],canonical(z.get('excerpt'))))
        if not facts or len(facts)!=accepted or refs!={f['id'] for f in facts}:issues.append('引用缺失或不一致')
        metrics.update(turns=1,cited=len(facts),verified=accepted,need=sum(expected.values()),hits=sum((expected&predicted).values()),queries=len(t.get('cypher',[])),
                       models=len(t.get('model',{}).get('calls',[])),refusals=int(target['refusal']),declined=int(target['refusal'] and not issues))
        tr=t.get('dispatch',{})
        for ev in tr.get('events',[]):
            metrics['steps']+=1
            metrics['tool.'+ev['name']]+=1
            if ev.get('by')=='model':metrics['choices']+=1
            if ev.get('by')=='recovery':metrics['recoveries']+=1
            if ev['name']=='search':
                for rank,i in enumerate(ev['top'],1):found[str(i)]=min(rank,found.get(str(i),100000))
        for k in ('semantic','disagreement','revised','verbalized','degraded','blocked','changed','multiple'):
            metrics[k]+=int(bool(tr.get(k)))
        metrics['turn_ok']+=int(not issues)
        result.append(dict(ok=not issues,issues=issues,output=[observed(f)for f in facts],cited=len(facts),verified=accepted))
    if len(result)!=len(row['expected']) or len(turns)!=len(row['expected']):return dict(ok=False,turns=result,problems=['轮数不符'],metrics=dict(metrics))
    problems=[]
    for i,(category,text) in row['clues'].items():
        rank=found.get(i,0)
        metrics['targets']+=1;metrics['top1']+=int(rank==1);metrics['top5']+=int(0<rank<=5)
        if category!='意译' and (i,category,canonical(text))not in quotes:problems.append('未附定位原文')
        if category=='意译' and not any(k==i and c=='简介'for k,c,s in quotes):problems.append('缺少候选简介')
    if problems and all(v['ok']for v in result):
        result[0]['ok']=False;result[0]['issues'].extend(problems);metrics['turn_ok']-=1
    return dict(ok=not problems and all(v['ok']for v in result),problems=problems,turns=result,metrics=dict(metrics))

