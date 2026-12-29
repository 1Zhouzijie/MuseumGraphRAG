"""Acyclic goal ledger and best-first search over authorized, observed endpoints."""
from itertools import product
from advanced.planning import unique
from frontier.investigation import ensure,Conflict,displays,MAX
from .plan import label
from .tools import RelationTools,distinct

SELECT="""你是只读检索调度员。根据本轮问题和已经观察到的事实，在并列且仍有可能的路径中选择下一条优先检查。不能改变给定选项、扩展权限或结束任务。只输出 JSON {"next":"候选的键"}，不要输出解释或思考过程。"""
CONTINUE="""你是馆藏研究助手。只核对各件是否仍有未完成的任务。从待办列表里选择一个还须补查的字段并给出待办序号，从1起。不得加入未授权对象。已完成的同类对象不能取消别的待办。有合法任务时不可停止。只返回 JSON {"index":1}，全部完成则返回 {"index":0}。"""

class Executor(RelationTools):
    def feedback(self,old,new,ids,reason):
        if not self.dynamic:return
        self.control['replans'].append(dict(previous=old,next=new,scope=list(ids),reason=reason))
        self.mark('规划','revise','根据实查结果更新范围',reason,'执行反馈',[new])
    def select(self,tied):
        key=next(iter(tied));name='最少跳数优先'
        if len(tied)>1 and self.budget.gw.enabled and self.budget.n<self.budget.cap-2:
            raw=self.budget.invoke('queue',SELECT,dict(问题=self.p['original'],已检查路径=[x['name'] for x in self.control['expanded']],同代价候选=tied),50)
            if type(raw.get('next'))==str and raw['next'] in tied:
                key=raw['next'];name='DeepSeek 同层调度'
            else:self.control['repairs'].append('同层路径调度无效，保持确定性顺序。')
        if len(tied)>1:
            self.mark('规划','queue','选择等长候选',tied[key],name,list(tied))
            self.control['decisions'].append(dict(action=key,options=list(tied),by=name))
        return key
    def search(self,ids):
        """Cost = 2 shared exhibition edges + 0/1 member-to-set edge on each side.

        Static runs enumerate the complete induced subgraph in batches. Dynamic
        runs materialize new endpoints on demand and stop at the first optimum.
        """
        a,b=ids;allow=self.control['permissions']
        allowed=[j for j,s in zip(ids,('left','right')) if allow in ('both',s)]
        source=self.load('show',ids);log=self.control
        def name(x,y):
            return ('部件' if x==a else '整套')+' → 展览 ← '+('部件' if y==b else '整套')
        def check(x,y):
            ensure((x,y) not in self.agenda and len(self.agenda)<4,'路径重复或超出分支上限')
            self.agenda.add((x,y));fields=self.load('show',[x,y])
            common=sorted(set(fields[x])&set(fields[y])) if x!=y and x!=b and y!=a else []
            depth=2+int(x!=a)+int(y!=b)
            log['expanded'].append(dict(pair=[x,y],name=name(x,y),cost=depth,hits=len(common),fields=[len(fields[x]),len(fields[y])]))
            self.mark('分析','intersection',str(depth)+' 跳 · '+name(x,y),self.head([x,y])+'，找到 '+str(len(common))+' 个共同展号。')
            if common:
                self.proved.update((x,y,k,depth) for k in common)
                return True
            return False
        def prune(row,why):
            c,x,y=row
            log['pruned'].append(dict(name=name(x,y),cost=c,pair=[x,y],reason=why))
        def parent_options():
            parents=self.related(allowed) if allowed else {}
            left=[a]+list(parents.get(a,[])) if a in allowed else [a]
            right=[b]+list(parents.get(b,[])) if b in allowed else [b]
            return sorted([(2+int(x!=a)+int(y!=b),x,y) for x,y in product(left,right) if (x,y)!=(a,b)],
                           key=lambda u:(u[0],u[1]==a,u[1],u[2]))
        if not self.dynamic:
            queue=parent_options()
            if queue:self.load('show',unique([j for _,x,y in queue for j in (x,y)]))
            for _,x,y in [(2,a,b)]+queue:check(x,y)
        elif check(a,b):
            # No extra graph read is allowed once the direct optimum is proven.
            if allowed:log['pruned'].append(dict(name='整套方向',cost=3,pair=[],reason='已找到两跳最优证据，停止上溯。'))
        elif allowed:
            self.feedback('family.path','parent',allowed,'本件没有共同展号。仅对允许上溯的端点查整套。')
            queue=parent_options()
            while queue:
                # A known empty end cannot create an intersection. Keep a last check for an auditable negative answer.
                viable=[]
                for row in queue:
                    _,x,y=row
                    if x==y or x==b or y==a:prune(row,'重复中间端点不能作为两方参展的证据。')
                    elif any(j in source and not source[j] for j in (x,y)):
                        prune(row,'一端已查实缺少展号，交集必为空。')
                    else:viable.append(row)
                queue=viable
                if not queue:break
                cost=queue[0][0];tied={};cands={}
                for row in queue:
                    c,x,y=row
                    if c!=cost:break
                    key='left' if x!=a and y==b else 'right' if x==a and y!=b else 'both'
                    tied[key]=name(x,y);cands[key]=row
                key=self.select(tied);row=cands[key];_,x,y=row;queue.remove(row)
                if check(x,y):
                    for step in queue:prune(step,'已取得最短合规证据，其他候选不会更短。')
                    break
                if queue:self.feedback('intersection','intersection',ids,'本次交集为空，继续检查尚未走过的授权组合。')
            if not self.proved:
                missing=[v for j in allowed for v in self.parents.get(j,[]) if v not in source]
                if missing:
                    self.load('show',missing)
                    self.mark('复核','negative','核准拒答范围','已核对未展开端点的参展栏，仍缺可行路径。')
        if not self.proved:
            self.reason='no_route'
            return ids
        x,y,k,n=min(self.proved,key=lambda z:(z[-1],z[2],z[0],z[1]))
        docs=[]
        for i,j in zip(ids,(x,y)):
            if i!=j:docs+=self.connect(i,j)
            docs.append(self.support('show',j,k))
        route=self.number(a)+(' → 整套 '+self.number(x) if x!=a else '')+' → 展号 '+str(k)+ ' ← '+('整套 '+self.number(y)+' ← ' if y!=b else '')+self.number(b)
        title=self.tables['show'][x][k]['name']
        msg=f'最短联系有 {n} 跳。{route}。实际参展记录属于 {self.head([x,y])}，对应《{title}》。'
        if n>2:msg+='涉及整套的展号不能直接归给部件。'
        self.fact('path',ids,[x,y,k,n],msg,distinct(docs),exhibition_id=str(k))
        return []

    def advance(self,wait):
        """Optional model scheduling among already authorized unresolved branches only."""
        if not self.dynamic or not self.budget.gw.enabled or self.budget.n>=self.budget.cap-2:return 0
        if not wait or not any(r['step'] for r in wait):return 0
        choices=[dict(目标=label(x['chain'][x['step']]),范围=self.head(x['scope'])) for x in wait]
        raw=self.budget.invoke('obligations',CONTINUE,dict(本轮问题=self.p['original'],图中观察=self.signals[-2:],待办=choices),45)
        n=raw.get('index')
        valid=type(n)==int and 1<=n<=len(wait)
        if not valid:
            self.control['repairs'].append('仍有未结任务，拒绝提前停止或越界的建议。')
            n=1
        self.control['decisions'].append(dict(action=n,options=list(range(1,len(wait)+1)),by='DeepSeek 排序' if valid else '完整性校验'))
        return n-1

    def run(self):
        ensure(0<len(self.ids)<=8 and len(self.ids)==len(set(self.ids)),'起点数量无效')
        self.pack.guard(self.ids)
        for i in self.ids:self.pack.art(i)
        self.mark('规划','ground',self.control['binding'],self.head(self.ids),'对象校验')
        goals=self.p['goals'];book=self.control['ledger']
        self.mark('规划','goals','登记必须完成的目标','。'.join(' 缺证再查 '.join(g) for g in self.control['groups']),self.p['planner'])
        wait=[]
        for j,chain in enumerate(goals):
            subset=self.p['goal_ids'][j] if self.p.get('goal_ids') else self.ids[:]
            ensure(bool(subset) and set(subset)<=set(self.ids),'未经绑定的任务对象')
            wait.append(dict(goal=j,chain=chain,scope=subset,step=0))
            book.append(dict(number=j+1,required=subset,resolved=[],missing=[],history=[],state='pending'))
        visited=set();reasons=[]
        while wait:
            work=wait.pop(self.advance(wait));j=work['goal'];chain=work['chain'];slot=work['step'];ids=work['scope']
            entry=book[j];op=chain[slot];identity=(j,op,tuple(ids))
            ensure(identity not in visited and len(visited)<8 and len(self.steps)<=MAX-6,'达到工具动作上限')
            visited.add(identity)
            count=len(self.pack.facts);left=self.execute_op(op,ids)
            ensure(set(left)<=set(ids),'工具返回了目标之外的缺项')
            resolved=[i for i in ids if i not in left]
            entry['resolved'].extend(resolved)
            new=self.pack.facts[count:]
            entry['history'].append(dict(op=op,asked=list(ids),present=resolved,absent=list(left),refs=[f['id'] for f in new]))
            if left and slot+1<len(chain):
                next_op=chain[slot+1]
                self.reopened.append(dict(previous=op,scope=left,options=[next_op]))
                note=self.head(left)+' 仍缺证，只对这些对象继续。'
                self.feedback(op,next_op,left,note)
                if not self.dynamic:self.mark('规划','branch','执行约定的缺证分支',note)
                follow=dict(goal=j,chain=chain,scope=left,step=slot+1)
                if self.dynamic:wait.append(follow)
                else:wait.insert(0,follow)
            else:
                entry['missing']=left;entry['state']=('partial' if entry['resolved'] else 'unavailable') if left else 'complete'
                if left:self.missing+=left;reasons.append(self.reason or 'no_data')
        self.missing=unique(self.missing)
        self.reason=next(iter(reasons),'')
        for goal,target in zip(goals,book):
            ensure(target['state']!='pending','用户目标仍未处理')
            done=target['resolved'];gap=target['missing']
            ensure(sorted(done+gap)==sorted(target["required"]) and len(done)==len(set(done)),'目标集合未闭合')
            before=target["required"]
            for n,trace in enumerate(target['history']):
                ensure(trace['asked']==before and trace['op']==goal[n],'转查改变了授权范围')
                if trace['present']:ensure(trace['refs'],'查到的目标缺证据')
                before=trace['absent']
            ensure(not before or len(target['history'])==len(goal),'存在尚未尝试的合法备选')
        if self.missing and self.pack.facts:self.warn.append(self.head(self.missing)+' 尚有部分目标缺证，未作推断。')
        self.mark('复核','complete','逐项检查覆盖情况',str(len(book))+' 个目标已检查，'+str(sum(len(z['missing']) for z in book))+' 项对象缺证。','完整性校验')
