"""The HTTP server and experiments call the same text controller."""
import time,re
from advanced.engine import elapsed
from advanced.cloud import MODEL
from advanced.planning import unique
from studio.adapter import Budget
from frontier.research import Desk
from frontier.investigation import MAX,Conflict,alert
from .plan import outline,label
from .tools import inspect_catalog,snapshot_check
from .route import Executor
EXPLAIN={'no_parent':'这件藏品没有经过核实的整套归属，不能由相似馆藏号推定。',
    'no_parts':'本次没有查到直属部件记录，不能把空白当作件数为零。',
    'no_sibling':'这套的当前记录里没有其他可核实的直属部件。',
    'no_route':'在获准检查的范围内，未找到由同一展号连接两端的路径。不能据此断定历史上没有关联。'}
def failure(reason):return EXPLAIN.get(reason,alert(reason))

class Joint:
    def configure(self,phase):
        if phase not in (15,16):raise ValueError('未知阶段')
        inspect_catalog(self);self.phase=phase
        self.info.update(phase=phase,collaboration=True,visual_frozen=14)
    def run_agent(self,q,prev):
        begin=time.monotonic();calls=[];budget=Budget(self.gateway,calls,cap=7)
        p=outline(q,prev,self,budget,self.phase)
        if p is None:return super().run_agent(q,prev)
        task=Executor(self,p,budget);pack=task.pack;c=p['control'];ids=p['ids']
        checks=[];summary=None
        if not p.get('clarify'):
            try:
                task.run()
                snapshot_check(task)
                took=elapsed(begin)
                checks,summary=self.inspector.summarize(task)
                # Retain exact quotations when a summarizer merges disjoint subjects or inherits evidence.
                if summary:
                    rows=[pack.facts[j-1] for j in summary['refs']]
                    different=len({tuple(t['data']['subjects']) for t in rows})>1
                    danger=any(x['data']['task'] in ('scope','path','siblings') for x in rows) and re.search('均参|都参|同展|同场|共展|共同参|曾参|没有参|都没|未参|可见|推测',summary['text'])
                    if different and any(t['data']['task'] in ('credit','show','medium','year') for t in rows) or danger:
                        summary['flags'].append('按主体分别展示，防止合并范围')
                        summary['supported']=False;summary=None
            except Conflict as exc:
                task.reason='cap' if '上限' in str(exc) or '展示范围' in str(exc) else 'conflict'
                pack.facts=[];pack.edges={};pack.warnings.append(str(exc));task.next_ids=[];checks=[];summary=None
                for cell in c['ledger']:cell['state']='blocked'
                took=elapsed(begin)
        else:
            took=elapsed(begin);task.reason='clarify';p.pop('_guard',None)
        facts=pack.facts;status='answered' if facts else 'clarify' if task.reason=='clarify' else 'refused'
        output=[];claims=[];generator='evidence' if facts else 'none'
        def claim(t,refs):
            tags=['S'+str(r) for r in refs]
            output.append(t+''.join('['+r+']' for r in tags));claims.append(dict(text=t,refs=tags,supported=True))
        if summary and summary['text'].strip('。') not in ''.join(f['text'] for f in facts):
            claim(summary['text'],summary['refs']);generator='model';output.append('')
        if facts:
            for j,f in enumerate(facts):claim(f['text'],[j+1])
        else:output.append(p.get('clarify') or failure(task.reason))
        if task.reason and task.missing and facts and task.reason!='no_data':pack.warnings.append(failure(task.reason))
        if checks and not summary:pack.warnings.append('概括未通过完整复核，保留逐条可定位的馆方证据和计算结果。')
        targets=[pack.candidate(i,['已确认对象'],graph_rank=n+1) for n,i in enumerate(ids)]
        pack.meta.update(mode='graph',method='任务分解后逐项查图，核对原始字段。'+('按观察结果重排分支。' if self.phase>=16 else '固定次序。'),
            channels={'graph':len(ids)},filters=[label(v) for v in p['ops']],total=len(ids),candidates=targets)
        context=dict(art=ids if ids else prev.get('art',[]),focus=ids,ids=ids,reference_ids=task.next_ids or p['order'],intent='agent',question=q,
             history=(p['history']+[q])[-4:],shows=[str(f['data']['exhibition_id']) for f in facts if f['data'].get('exhibition_id')])
        if task.next_ids:context.update(roster_parent=task.next_parent)
        elif prev.get('roster_parent') and p['order']==prev.get('reference_ids'):context['roster_parent']=prev['roster_parent']
        if task.reason=='clarify':context=dict(prev,history=context['history'])
        issues=unique(budget.issues+(['仅查到部分证据'] if task.missing and facts else []))
        info=dict(action='独立文本核验通过' if summary and summary['critic'] else '按证据展示' if facts else '待澄清' if status=='clarify' else '证据不足，拒绝断言',
                  issues=issues,checks=[dict(v['nli'],refs=v['refs'],flags=v['flags'],supported=v['supported']) for v in checks if v.get('nli')],retried=len(checks)>1)
        c['numbers']={str(i):task.number(i) for i in unique(ids+p['order']+task.next_ids+[x for k,x in task.live])}
        c['fallback']=len(task.reopened);c['complete']=sum(z['state']=='complete' for z in c['ledger'])
        c['status']=status
        plan={k:v for k,v in p.items() if k not in ('control','_guard')}
        return dict(question=q,status=status,intent='agent',answer='\n'.join(output),ids=ids,context=context,graph=pack.graph(),facts=facts,
            warnings=unique(pack.warnings+budget.issues),cypher=pack.query_log,candidates=[],elapsed_ms=elapsed(begin),
            model=dict(name=MODEL if self.gateway.enabled else '未启用',planner=p['planner'],generator=generator,calls=calls,tokens=sum(x['input']+x['output'] for x in calls)),
            parameters=dict(limit=0,ids=ids,context_used=bool(set(p['previous'])&set(ids)),category=None,mentions=[]),
            evaluation=dict(claims=claims,total=len(claims),supported=len(claims),method='字段、端点和计数经馆方原始快照复算。'+('模型概括另做语义蕴含和独立文本复核。' if self.inspector.active and checks else '')),
            retrieval=pack.meta,advanced=dict(plan=plan,verification=info,retrieval_ms=took),
            agent=dict(steps=task.steps,cap=MAX,calls=budget.n,completed=c['complete'],target=len(c['ledger']),failures=issues,alignments=[],verified=len(facts)),
            research=dict(version=self.phase,branches=task.branches,backtrack=task.reopened,verified_fields=len(task.live),checks=checks,
                          mode=p['join'],reason=task.reason if not facts else '',review=self.inspector.active,scopes=task.scopes),collaboration=c)
class Workbench(Joint,Desk):
    def __init__(self,gw=None,phase=16,**kw):
        super().__init__(gw,**kw)
        self.configure(phase)
