"""Live museum desk for research questions. Legacy features operate on their frozen stack."""
from .planner import Planner,op_name
from .investigation import Investigation,Conflict,ensure,index_path,alert,MAX
from .critic import Reviewer
from studio.vision import Museum
from studio.data import catalog,nodes
from studio.adapter import Budget
from advanced.planning import unique
from advanced.cloud import MODEL
from scripts.clean_text import clean
from advanced.engine import elapsed
from collections import defaultdict
import time
class Desk(Museum):
    def __init__(self,gw=None,inspector=True,journal=None,replay=False):
        super().__init__(gw)
        self.inspector=Reviewer(inspector,journal,replay)
        self.planner=Planner(self)
        self.records=catalog()
        self.cohorts=defaultdict(set)
        for i,r in self.records.items():
            if r['record_type']=='object':
                for k in self.registry[i]['shows']:self.cohorts[int(k)].add(i)
        norm=nodes('ObjectType')
        self.type_zh={r['name']:r['name_zh'] for r in norm.values()}
        self.type_key={r['name']:r['id'] for r in norm.values()}
        self.info.update(phase=13,research_cap=MAX,independent='Qwen3-VL-4B-Instruct' if inspector else '')
        # Normalize text on this instance only. Original evidence and all old files stay immutable.
        self.sources.data={i:dict(r,technique=clean(r.get('technique')),creation_date=clean(r.get('creation_date'))) for i,r in self.sources.data.items()}
    def validate_table(self,k,i,tab):
        r=self.records[i];reg=self.registry[i]
        if k=='show':
            ensure(set(map(str,tab))==reg['shows'],'参展边缺失或多出')
            for v,row in tab.items():
                ev=index_path(r,row['field'])
                ensure(v==ev.get('id') and clean(ev['title'])==row['name'] and ev['opening_date'][:10]==row['opening'],'参展关系、展名或开幕日冲突')
        if k=='credit':
            allowed={c['id'] for c in r['creators'] if c.get('id') and not (c['id']==64411 and c.get('description')=='others (Chinese)')}
            ensure(set(tab)==allowed,'署名边缺失或多出')
            for v,row in tab.items():
                a=index_path(r,row['field'])
                ensure(a.get('id')==v and (a.get('qualifier') or '')==row['qual'] and (a.get('role') or '')==(row['role'] or '') and clean(a['description']).split(' (')[0] in row['name'],'署名或限定语冲突')
        if k=='category':
            typ=clean(r['type']);ensure(set(tab)=={typ} and tab[typ]['name']==self.type_zh[typ],'分类字段冲突')
        if k=='year':
            val=clean(r['creation_date']);ensure(set(tab)==({val} if val else set()),'制作年代冲突')
            if val:
                lo=r['creation_date_earliest'];hi=r['creation_date_latest']
                ensure(tab[val]['bounds']==([lo,hi] if None not in [lo,hi] else None),'制作年份边界冲突')
        if k=='medium':
            ensure({clean(o['name']) for o in tab.values()}=={clean(r['technique'])},'技法原词冲突')
    def run_agent(self,q,prev):
        begin=time.monotonic();calls=[];budget=Budget(self.gateway,calls,cap=7)
        p=self.planner.plan(q,prev,budget)
        if p is None:return super().run_agent(q,prev)
        task=Investigation(self,p,budget);pack=task.pack
        checks=[];summary=None
        try:
            task.run();self.inspector.audit(task);retrieved=elapsed(begin)
            checks,summary=self.inspector.summarize(task)
        except Conflict as exc:
            task.reason='cap' if '上限' in str(exc) or '范围' in str(exc) and '展示' in str(exc) else 'conflict'
            pack.facts=[];pack.edges={};pack.warnings.append(str(exc));retrieved=elapsed(begin)
            summary=None
        facts=pack.facts;status='answered' if facts else 'refused';ids=task.ids
        output=[];claims=[];generator='evidence' if facts else 'none'
        def claim(t,refs):
            tags=['S'+str(r) for r in refs]
            output.append(t+''.join('['+r+']' for r in tags));claims.append(dict(text=t,refs=tags,supported=True))
        if summary and summary['text'].strip('。') not in ''.join(f['text'] for f in facts):
            claim(summary['text'],summary['refs']);generator='model';output.append('')
        if facts:
            for j,f in enumerate(facts):claim(f['text'],[j+1])
        else:output.append(alert(task.reason))
        if task.reason and task.missing and facts and task.reason!='no_data':pack.warnings.append(alert(task.reason))
        if checks and not summary:pack.warnings.append('概括未通过完整复核，保留逐条可定位的馆方证据和计算结果。')
        targets=[pack.candidate(i,['已确认起点'],graph_rank=n+1) for n,i in enumerate(ids)]
        pack.meta.update(mode='graph',method='沿受限关系查询，按实库观察决定后继步骤，原始记录独立复核。',channels={'graph':len(ids)},
                         filters=[op_name(v) for v in p['ops']],total=len(ids),candidates=targets)
        context=dict(art=ids,focus=ids,ids=ids,reference_ids=p['order'],intent='agent',question=q,
                     history=(p['history']+[q])[-4:],shows=[str(f['data']['exhibition_id']) for f in facts if f['data'].get('exhibition_id')])
        issues=unique(budget.issues+(['仅查到部分证据'] if task.missing and facts else []))
        info=dict(action='独立模型复核通过' if summary and summary['critic'] else '按证据展示' if facts else '证据不足，拒绝断言',
                  issues=issues,checks=[dict(v['nli'],refs=v['refs'],flags=v['flags'],supported=v['supported']) for v in checks if v.get('nli')],retried=len(checks)>1)
        result=dict(question=q,status=status,intent='agent',answer='\n'.join(output),ids=ids,context=context,graph=pack.graph(),facts=facts,
            warnings=unique(pack.warnings+budget.issues),cypher=pack.query_log,candidates=[],elapsed_ms=elapsed(begin),
            model=dict(name=MODEL if self.gateway.enabled else '未启用',planner=p['planner'],generator=generator,calls=calls,tokens=sum(x['input']+x['output'] for x in calls)),
            parameters=dict(limit=0,ids=ids,context_used=bool(set(p['previous'])&set(ids)),category=None,mentions=[]),
            evaluation=dict(claims=claims,total=len(claims),supported=len(claims),method='字段、端点和计数经馆方原始快照复算。'+('模型概括另做语义蕴含和独立模型复核。' if self.inspector.active and checks else '按已执行的核对项展示。')),
            retrieval=pack.meta,advanced=dict(plan=p,verification=info,retrieval_ms=retrieved),
            agent=dict(steps=task.steps,cap=MAX,calls=budget.n,completed=sum(int(b['new']>0) for b in task.branches),target=len(task.branches),failures=issues,alignments=[],verified=len(facts)),
            research=dict(version=13,branches=task.branches,backtrack=task.reopened,verified_fields=len(task.live),checks=checks,
                          mode=p['join'],reason=task.reason if not facts else '',review=self.inspector.active,scopes=task.scopes))
        return result
