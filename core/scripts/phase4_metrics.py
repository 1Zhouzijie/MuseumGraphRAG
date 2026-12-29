"""No judge calls. Closed-set answer matching and source-ID retrieval metrics."""
import re, unicodedata, statistics, random
from collections import Counter

def clean(x):
    return ' '.join(unicodedata.normalize('NFKC',str(x)).replace('’',"'").split()).casefold()

def ratio(x,y):
    return round(x/y,6) if y else None

def support(word,kind,card):
    # A necessary literal check; not a claim of semantic entailment.
    if kind=='reverse':return clean(card['num'])==word
    if kind=='show':
        return any(word in segment.split()[1:] for segment in clean(card['text']).split('|') if segment.strip().startswith('展览id'))
    return re.search(r'(?<![a-z0-9])'+re.escape(word)+r'(?![a-z0-9])',clean(card['text'])) is not None

def grade(row,key,run):
    gold={clean(v) for v in row['gold']}
    answers={clean(v) for v in run['answer']}
    hit=gold&answers
    result=dict(run,exact=gold==answers,hits=sorted(hit),extra=sorted(answers-gold),missing=sorted(gold-answers))
    cards=run['cards'];source=set(row['sources'])
    got=[x['id'] for x in cards]
    cites={n:cards[n-1] for n in run['refs'] if 0<n<=len(cards)}
    paired=len(source)>1 and row['kind']!='reverse'
    def proving(word,selected):
        matching={card['id'] for card in selected if support(word,row['kind'],card)}
        return source.issubset(matching) if paired else bool(matching)
    proofs=sum(proving(v,cites.values()) for v in answers)
    full=sum(proving(v,cards) for v in answers)
    correct=sum(card['id'] in source and any(support(v,row['kind'],card) and proving(v,cites.values()) for v in hit) for card in cites.values())
    overlap=len(set(got)&source)
    retrieval=bool(gold) and key!='A'
    result.update(recall=ratio(overlap,len(source)) if retrieval else None,
                  precision=ratio(overlap,3) if retrieval else None,
                  mrr=next((1/i for i,v in enumerate(got,1) if v in source),0) if retrieval else None,
                  faith=ratio(full,len(answers)) if key!='A' else None,
                  cite=ratio(correct,len(run['refs'])) if key!='A' else None,
                  proof_count=proofs,matched_count=full,valid_refs=correct,
                  complete=bool(answers) and proofs==len(answers) and gold==answers)
    return result

def aggregate(cases,mode):
    runs=[c['runs'][mode] for c in cases]
    positive=[r for c,r in zip(cases,runs) if c['gold']]
    negative=[r for c,r in zip(cases,runs) if not c['gold']]
    def avg(data):return round(statistics.mean(data),6) if data else None
    def mean(name,items):return avg([r[name] for r in items if r[name] is not None])
    tp,fp,fn=[sum(len(r[k]) for r in positive) for k in ('hits','extra','missing')]
    n=len(runs)
    count=sum(r['exact'] for r in runs)
    return dict(n=n,positive=len(positive),negative=len(negative),correct=count,exact=ratio(count,n),
        positive_exact=mean('exact',positive),tp=tp,fp=fp,fn=fn,f1=ratio(2*tp,2*tp+fp+fn),
        recall=mean('recall',positive),precision=mean('precision',positive),mrr=mean('mrr',positive),
        faith=None if mode=='A' else ratio(sum(r['matched_count'] for r in runs),sum(len(r['answer']) for r in runs)),
        cite=None if mode=='A' else ratio(sum(r['valid_refs'] for r in runs),sum(len(r['refs']) for r in runs)),
        grounded=None if mode=='A' else mean('complete',positive),
        refusal=ratio(sum(not r['answer'] for r in negative),len(negative)),
        false_refusal=ratio(sum(not r['answer'] for r in positive),len(positive)),
        ms=mean('ms',runs),retrieval_ms=mean('retrieval_ms',runs),cost=round(sum(r['cost'] for r in runs),6))
def summary(cases):
    return {scene:{k:aggregate([c for c in cases if scene=='all' or c['scene']==scene],k) for k in 'ABCD'} for scene in ('all','C','E','F')}
def paired(cases):
    rng=random.Random(44007)
    data={}
    for k in 'ABC':
        deltas=[int(c['runs']['D']['exact'])-int(c['runs'][k]['exact']) for c in cases]
        boots=sorted(sum(rng.choices(deltas,k=len(cases)))/len(cases) for _ in range(4000))
        data['D-'+k]=dict(win=deltas.count(1),loss=deltas.count(-1),tie=deltas.count(0),
                          diff=ratio(sum(deltas),len(deltas)),lo=round(boots[99],6),hi=round(boots[3899],6))
    return data
