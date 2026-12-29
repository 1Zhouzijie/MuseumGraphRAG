"""Integrated C/E/F service and the label-blind runner used for progressive ablations."""
import re,time
from .core import Base
from .cloud import Gateway,Unavailable,MODEL
from .planning import plan,unique,GLOSSARY,RELS,NAMES
from .models import VisualIndex
from .network import Network
from .evidence import Pack,structured
from .search import search
from .verification import generate,direct,zero,review,resolve_review
from .visual import visual

def elapsed(start):return round((time.monotonic()-start)*1000)
def cite(ids):return ''.join('[S'+str(i)+']' for i in ids)

def decisions(pack,gw,trace,strict):
    try:
        ans=generate(pack,gw,trace)
        if not gw.enabled:return ans,dict(action='本地摘录' if ans['answer'] else '拒答',checks=[],issues=[])
        audit=review(pack,ans,gw,trace)
        return ans,audit
    except (Unavailable,ValueError,TypeError,KeyError,AttributeError) as err:
        if strict:raise
        pack.warnings.append('本轮模型不可用或回复格式异常，仅保留已核实的原字段。')
        return direct(pack),dict(action='逐字段回退',checks=[],issues=['模型未给出有效输出'])

def verify_or_correct(pack,gw,trace,strict=False):
    """Retry only ambiguous text lookups. Keep the two ranks and original evidence distinct."""
    p=pack.p
    proposal,audit=decisions(pack,gw,trace,strict)
    first=None
    if audit['action']=='补查':
        if p['route']=='find' and not pack.meta.get('exact'):
            initial=pack
            first=dict(report=audit,proposal=proposal,meta=pack.meta,cards=pack.cards,queries=pack.query_log)
            pack=search(Pack(pack.engine,p),8,retry=True)
            pack.query_log=initial.query_log+pack.query_log
            pack.meta['rounds']=initial.meta['rounds']+[dict(step='核验未通过，重读原文',pool=len(initial.cards))]+pack.meta['rounds']
            proposal,audit=decisions(pack,gw,trace,strict)
            if audit['action']=='补查':audit['action']='拒答'
            pack.meta['notes'].append('首轮未通过核验，已扩大候选并复核，保留原始限制。')
        else:
            audit['action']='逐字段回退' if pack.facts else '拒答'
    ans=resolve_review(pack,proposal,audit)
    if not ans['answer']:audit['action']='拒答'
    audit.update(proposal=proposal,retried=bool(first))
    if first:audit['initial']=first
    return pack,ans,audit

class Research(Base):
    def __init__(self,gw=None,db=None):
        super().__init__(db)
        self.gateway=gw or Gateway()
        self.flash=self.gateway.flash
        self.net=Network()
        self.vision=VisualIndex()
        self.info.update(communities=len(self.net.groups),images=len(self.vision.idx),projected=self.net.spec['edges'],
                         reranker='mMARCO MiniLM L12',nli='MiniLM L6 MNLI-XNLI',vision='CLIP ViT-B/32')

    def retrieve(self,q,history,ctx,gw,trace,level,photo=None,caption=None):
        if level==4:
            pack=Pack(self,dict(route='v4',ids=[],notes=[],original=q,history=history))
            out=self.search.search('D',q,history,pack.query,limit=3)
            pack.cards=out['cards'];pack.meta.update(ranked=out['ranking'],method='第四阶段 D 组',topk=len(pack.cards))
            return pack
        if photo is not None:
            # No LLM receives the image or upload caption, including on a later turn.
            p=dict(route='visual',ids=[],order=[],notes=[],original=q,history=[],planner='rule',field='',groups=[],
                   tasks=[],clues=[],rewrite='',take=0,previous=[])
        else:
            p=plan(q,ctx,self,gw,trace,history)
        pack=Pack(self,p)
        route=p['route']
        if route=='facts':return structured(pack)
        if route=='find':return search(pack,level)
        if route=='global' and level>=7:return self.net.global_view(pack)
        if route=='related' and level>=7:return self.net.related(pack)
        if route=='visual' and level>=8:return visual(pack,self.vision,photo,caption)
        return pack.fail(p.get('reason') or '这一版本没有可用的对应证据。')

    def run(self,q,history=(),ctx=None,gw=None,level=8,strict=False,photo=None,caption=None):
        if level not in range(4,9):raise ValueError('未知实验版本')
        gw=gw or self.gateway
        start=time.monotonic();trace=[]
        pack=self.retrieve(q,list(history),ctx or {},gw,trace,level,photo,caption)
        ms=elapsed(start)
        if strict and pack.p.get('offline'):raise Unavailable('实验规划服务暂不可用')
        route=pack.p['route']
        if route in ('global','related','visual'):
            ans=zero(pack.reason)
            audit=dict(action='实库复核' if pack.facts else '拒答',checks=[],issues=[],retried=False)
        elif level<8:
            ans=generate(pack,gw,trace);audit=dict(action='未启用',retried=False)
        else:
            pack,ans,audit=verify_or_correct(pack,gw,trace,strict)
        return pack,ans,audit,trace,ms,elapsed(start)

    def answer(self,question,prev=None,photo=None,caption=None):
        prev=prev or {};started=time.monotonic()
        hist=prev.get('history',[]) or ([prev['question']] if prev.get('question') else [])
        if photo is not None:hist=[]
        if photo is None and (prev.get('pending') or prev.get('passage_pending')):
            return super().answer(question,prev)
        pack,ans,audit,trace,ms,total=self.run(question,hist,prev,photo=photo,caption=caption)
        p=pack.p;route=p['route']
        if route=='other':
            out=super().answer(question,prev)
            out['model']['calls']=trace+out['model']['calls']
            out['model']['tokens']=sum(c['input']+c['output'] for c in out['model']['calls'])
            out['context']['history']=(hist+[question])[-4:]
            if out['status']=='answered' and p['ids'] and p['order']:
                out['context']['reference_ids']=p['order']
            out['elapsed_ms']=elapsed(started)
            out['advanced']=dict(plan=p,verification=dict(action='沿用专用查询',checks=[],issues=[]))
            return out
        valid=bool(ans['answer']) or route in ('global','related','visual') and bool(pack.facts)
        status='answered' if valid else 'clarify' if route=='clarify' else 'refused'
        claims=[];gen='none'
        def add(text,refids):
            claims.append(dict(text=text,refs=['S'+str(i) for i in refids],supported=True))
            return text+cite(refids)
        focus=pack.focus
        if not valid:
            answer=p.get('reason') or pack.reason or ans['explain'] or '没有足够的馆方证据，无法确认。'
        else:
            gen='evidence';sent=[]
            if route=='find' and not pack.meta.get('exact'):
                focus=[pack.cards[i-1]['id'] for i in ans['refs']]
                checks={a['id']:a for a in audit.get('evidence_checks',[])}
                for n in ans['refs']:
                    a=pack.cards[n-1]
                    spans=checks.get(a['id'],{}).get('critique',{}).get('spans',[])
                    fact=pack.facts[n-1]
                    fact['text']=pack.label(a['id'])+'的文字与所给线索相符。'
                    fact['data'].update(verified_spans=spans,evidence_kind='verified_match')
                    anchors=checks.get(a['id'],{}).get('anchors',[])
                    if anchors:
                        fact['sources']=[pack.source(a['id'],**hit) for hit in anchors]
                        fact['data']['excerpt']='\n'.join(hit['excerpt'] for hit in anchors)
                    sent.append(add('与所给线索相符的是'+pack.label(a['id'])+'。',[n]))
                if audit['action']=='接受' and ans['explain']:
                    sent.append(add(ans['explain'],ans['refs']));gen='model'
                else:
                    for n in ans['refs']:
                        spans=pack.facts[n-1]['data'].get('verified_spans',[])
                        if spans:sent.append(add('馆方原文 “'+spans[0]+'”',[n]))
            else:
                if route=='facts' and audit['action']=='接受' and ans['explain'] and len(pack.facts)>1 and pack.complete:
                    sent.append(add(ans['explain'],list(range(1,len(pack.facts)+1))));gen='model'
                for n,f in enumerate(pack.facts,1):sent.append(add(f['text'],[n]))
            answer='\n'.join(sent)
        if route=='facts':
            if any(k in ('person','place','theme','story') for k,op in p['tasks']):
                pack.warnings.append('文字提及仅说明原文记载，作者与产地须另查编目。')
            if ['show','common'] in p['tasks']:pack.warnings.append('编号相同表示参加同一展览，不能据此推断同厅或同时展出。')
        if route=='find' and not pack.meta.get('exact') and pack.cards:
            pack.warnings.append('仅答案中引用的作品通过核验，其他结果为检索候选。' if valid else '下方仅为待核候选，现有文字不足以逐项证实。')
        if valid or route=='facts' and p['ids']:
            order=p['order'] if route=='facts' else focus
            context=dict(art=focus,focus=focus,reference_ids=order,intent=route,ids=focus,question=question,
                history=(hist+[question])[-4:],shows=[f['data']['exhibition_id'] for f in pack.facts if f['data'].get('exhibition_id')])
        else:context=dict(prev)
        if photo is not None:
            context['history']=['按图片检索相似的馆藏'];context['question']='按图片检索相似的馆藏'
        model=dict(name=MODEL if self.gateway.enabled else '未启用',planner=p['planner'],generator=gen,calls=trace,
                   tokens=sum(r['input']+r['output'] for r in trace))
        method='逐条回指已核对的图关系、字段或原文。' if valid else '未生成肯定陈述。'
        # Candidate cards are not the same thing as claims in a displayed answer.
        return dict(question=question,status=status,intent=route,answer=answer,ids=focus if valid else p['ids'],
            facts=pack.facts,graph=pack.graph(),cypher=pack.query_log,warnings=unique(pack.warnings),context=context,
            candidates=[],model=model,evaluation=dict(method=method,total=len(claims),supported=len(claims),claims=claims),
            parameters=dict(ids=p['ids'],limit=p['take'],context_used=bool(p['previous'] and set(p['previous'])&set(p['ids'])),category=None,mentions=[g['term'] for g in p['groups']]),
            retrieval=pack.meta,elapsed_ms=total,advanced=dict(plan=p,verification=audit,answer=ans,retrieval_ms=ms))

