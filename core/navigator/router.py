"""Runtime routing. No dataset, grader, question ID or registered result is imported."""
import re
from dataclasses import dataclass
from conductor.autonomous import Slots
from conductor.interpret import (QUOTE,PERSONAL,OLD,FAM,UNSUPPORTED,GLOBAL,RELATED,VISUAL,
    BRIDGE,SHARED,EARLY,MEDIA,TYPE,SHOW,YEAR,NUMBER,NEG,ELSE,FIRST,SECOND,LAST,OTHER,
    count_arg,source_label,match)
from inquiry.plan import BOTH,RX,SOFT,numerals
from backend.phase_plan import ACCESSION,is_security_request
from advanced.planning import norm,unique

FIELDS={'type':TYPE+'|门别|属何类|归入.{0,3}类|藏品种类|哪个类别',
        'year':YEAR+'|断代|何时|什么时候|制作时[段期]|制作年份|创作时间',
        'medium':MEDIA+'|'+SOFT['medium']+'|怎么做|由什么制|所用材|如何制作|怎样制',
        'shows':SHOW+'|展的?编号|展项'}
PAIRTIME=re.compile(EARLY.pattern+'|早[了的制]|哪.{0,2}更早|先制|谁在先|制作顺序|早晚|先于|最早制')
EQUALITY=re.compile(r'同类|同属|同一(?:个|种|大)?(?:类|门|品)|同样的?(?:类|门)|是否.{0,6}(?:相同|一样|一致)|(?:类|别).{0,6}(?:相同|一样|不同|相异|一致|有别)|相同与否|归类对比')
EXHIBIT=re.compile(SHOW+'|(?:展|展览)的?编号|展次|展链')
COMBINE=re.compile(SHARED.pattern+'|共展|展号交|重合|公共展|共享|两件都参|同时参加|同一个展')
CONDITION=re.compile(ELSE.pattern+'|若|缺|空白|空的|未列|无.{0,5}才|才.{0,5}(?:补|替|用|给|填|查)|未记|没记|不通|没.{0,4}到|改用|不然|分别.{0,6}没有')
SLOT_A=r'(?:'+FIRST+r'|排头|排在前|前一件|第一个|首个|先列的)'
SLOT_B=r'(?:'+SECOND+'|'+LAST+r'|后一件|排在后|后面那|第二个)'
REMAIN=re.compile(OTHER+r'|余下|其余|剩余|另那|剩下|没查|没提|没看|另一个|另外的')
COLUMNS=re.compile(r'栏目|哪.{0,3}栏|哪.{0,3}字段|哪.{0,3}项|所在栏|原文位置|真实出处|来源字段|出处栏目')
BOTH_STRICT=re.compile(BOTH.pattern+'|两者|各填|分列|都列|都属于|各写|都[有需]|逐个|分头')
VERIFY=re.compile('是否|一致|原词|原值|是不|准确|正确|字面|逐字|相符|对吗|核|写作|确实|真是|抄|记为|填成')
class Frame(Slots):
    """Distinguish source clues, quoted claims, stable order and active focus."""
    def __init__(self,q,ctx,lib):
        super().__init__(q,ctx,lib)
        self.unsafe=bool(PERSONAL.search(q) or is_security_request(QUOTE.sub(' ',q)))
        # Number-like substrings in quoted text have no authority as subject identifiers.
        spans=list(QUOTE.finditer(q));ids=[m for m in ACCESSION.finditer(q) if not any(z.start()<=m.start()<z.end() for z in spans)]
        for k in [x for x in self.handles if x.startswith('n')]:
            self.handles.pop(k);self.bound.pop(k,None)
        self.unknown=False;self.nums=[];positions=[]
        for j,hit in enumerate(ids,1):
            h='n'+str(j);self.nums.append(h);i=lib.numbers.get(hit[0].lower())
            self.handles[h]=('馆藏号',hit[0]);positions.append((hit.start(),h))
            if i is None:self.unknown=True
            else:self.bound[h]=i
        self.quotes=['x'+str(i+1) for i in range(len(spans))]
        positions.extend((hit.start(),h)for hit,h in zip(spans,self.quotes))
        self.fresh=[h for _,h in sorted(positions)]
        self.order=list(self.fresh or self.old);self.clues=self.quotes[:]
        self.text=t=norm(ACCESSION.sub(' ',QUOTE.sub(' ',q)))
        self.column=source_label(t)
        self.origin=bool(self.quotes and (COLUMNS.search(t) or
                    (self.column and match(t,'记|抄|核|查证|错|对吗|是|属于|列[入在]|归|在|写|确实|标|出自|来自|算|声称|放|摘|原句|正确'))))
        self.matches=bool(len(self.quotes)==1 and (self.nums or self.old)and
                   match(t,FIELDS['medium'])and VERIFY.search(t) and not self.origin and
                   not match(t,'定位|哪件|那段|哪[个一]号|摘句|线索|一段|根据|引文|反查|笔记中|档案|对应|找出|摘录'))
        self.fields=unique(k for _,k in sorted((v.start(),k)for k,pat in FIELDS.items()for v in re.finditer(pat,t)
                        if not NEG.search(t[max(0,v.start()-20):v.start()])))
        self.path=bool(BRIDGE.search(t) and (EXHIBIT.search(t)or match(t,'参展关系|共同展|连接|路径')))
        # Bind a shared-exhibit predicate to an exhibit clause, never to a later category comparison.
        clauses=re.split(r'[，,;；。？！!?]|(?:然后|再说|并且|同时查|另外|以及|并比较)',t)
        self.shared=any(COMBINE.search(chunk) and EXHIBIT.search(chunk) for chunk in clauses)
        if not self.shared and EXHIBIT.search(t) and re.search(r'交集|共展|重合的?展|共同的?展|都参加过|同时参展',t):
            self.shared=True
        self.early=bool(PAIRTIME.search(t))
        self.compare=bool(EQUALITY.search(t) and (match(t,FIELDS['type'])or match(t,'同类|同属|同一.{0,3}类')))
        self.conditional=bool(CONDITION.search(t.replace('有没有','是否有').replace('有无','是否有')) and EXHIBIT.search(t))
        self.count=count_arg(t) if EXHIBIT.search(t) else None
        if self.count is None and EXHIBIT.search(t):
            hit=re.search(r'(?:填|写|次数|场数|共计|等于|总数|为|是否|记)(?:成|为|是|了|可|以|确认|恰好|\s)*([零一二两三四五六七八九十\d]{1,4})(?![年月.个件])',t)
            if hit:
                try:self.count=numerals(hit[1])
                except ValueError:pass
        self.include_date=bool(re.search(r'(?:年[代份]|制作时间|断代).{0,6}(?:原[文词值]|照录|怎么写|如何写)|(?:抄出|照抄|原样|抄录|原词|原文).{0,9}(?:年|断代)|(?:两[件边方]|各自|分别|还要|另列|同时).{0,4}(?:制作|创作)?年[代份](?:各|均|也|都|[？?，。,]|$)',t))
        self.new_old=bool(len(self.fresh)==1 and self.old and not self.matches and
                          (self.compare or self.early or self.shared or self.path or match(t,'刚才|前面|原来|之前|先前|前文|上[一轮次]|前一件|第一件|和它|两者|二者|这两')))
        if self.matches:self.clues=[]
        self.scope=list(self.nums if self.matches else self.fresh) or self.old[:]
        if self.new_old:self.scope=[(self.focus or self.old)[-1]]+self.fresh
        self.order=self.scope[:]
        self.risk=[];self.explicit_focus=[];self.selector_conflict=False
        if not self.fresh and len(self.old)>=2:
            a,b=bool(re.search(SLOT_A,t)),bool(re.search(SLOT_B,t))
            if a!=b and not (self.compare or self.early or self.shared or self.path):
                if not (a and REMAIN.search(t)and len(self.fields)>1):self.explicit_focus=[self.old[0 if a else -1]]
            elif not a and not b and REMAIN.search(t)and not self.conditional and not BOTH_STRICT.search(t):
                if len(self.focus)==1 and len(self.old)==2:self.explicit_focus=[z for z in self.old if z not in self.focus]
                else:self.selector_conflict=True
        self.description=bool(not self.fresh and 'd'in self.handles and (not self.old or
            match(t,'似乎|依稀|记得|描述|按印象|反查|印象中|最接近|可能的|最可能|模糊|大致|似[乎是]|最符合')))
        if self.description:self.scope=['d'];self.order=['d']
        elif 'd'in self.handles:self.handles.pop('d')
    def target(self):
        if self.explicit_focus:return self.explicit_focus
        if not self.fresh and not self.description and len(self.old)>1 and len(self.focus)==1 and not (BOTH_STRICT.search(self.text)
             or self.compare or self.early or self.path or self.shared or self.conditional or
             re.search(SLOT_A+'|'+SLOT_B,self.text)):
            return self.focus
        return self.scope
    def specialist(self):
        t=self.text
        if (self.ctx.get('pending') or self.ctx.get('passage_pending')) and not self.fresh:return '继续此前的消歧'
        if self.ctx.get('roster_parent')and not self.fresh:return '清单与部件范围'
        if re.search(RX['credit']+'|'+SOFT['credit'],t):return '署名及作者限定'
        if len(self.nums)>2 or len(self.fresh)>4 or len(self.scope)>2:return '多人或清单运算'
        # Annual statistics and date comparisons are different capabilities.
        topic=re.sub(r'按年(?=代|份|限|区间|[份代]范围)','依年',t)
        topic=re.sub(r'所属(?=的?(?:类|门|品|大类|分[类组]))','归入',topic)
        if any(x.search(topic) for x in (OLD,FAM,GLOBAL,RELATED,VISUAL,UNSUPPORTED)):return '已有专门查询'
        if re.search(r'交叉展|展览顺序|先开展|举办地|展览的(?:地点|时间)|展览时间|留下|作者|画家|曾用名|署名|亲笔|作品归属|师承|制作人|拍卖价|展览权限|展览总和|展出总数|同场展出',t):return '专题及署名约束'
        if not self.scope or (not self.nums and not self.quotes and not self.description and not self.old):return '非单件检索'
        # Shared attributes must preserve the older operation's empty-intersection semantics.
        if self.shared and self.conditional and not self.quotes and not self.path:
            if re.search(r'共同的?(?:技法|用料|材料|材质)|相同的?(?:技法|用料|材料|材质)',t):return '共同材料运算'
        if self.shared and 'type'in self.fields and self.conditional and not self.compare and not self.quotes and not self.path:
            if match(t,r'(?:相同|共同|共有|共享|相同的藏品|同一).{0,5}(?:分类|类型|门类|品类|类别)'):return '只允许共同属性'
        if self.ctx.get('tentative') and not self.fresh and (self.path or self.conditional):return '候选待确认'
        return ''
@dataclass
class Route:
    mode:str
    confidence:float
    signals:list
    jobs:list
    def public_log(self):
        return dict(route=self.mode,confidence=self.confidence,reasons=self.signals,changes=[],checks=[],actions=[])
def route(f):
    """Confidence is a conservative heuristic, not a trained probability."""
    if f.unsafe:return Route('limit',0,['请求超过公开馆藏范围'],[])
    if f.unknown or f.selector_conflict:return Route('clarify',0,['未知编号或指代不唯一'],[])
    specialty=f.specialist()
    if specialty:return Route('specialist',1,[specialty],[])
    parts=[];risk=0
    def add(reason,cost):
        nonlocal risk
        parts.append(reason);risk+=cost
    if f.old and not f.fresh:add('使用会话对象',.10 if len(f.old)==1 else .27)
    if f.new_old:add('上文与新对象混合',.32)
    if f.quotes or f.description:add('原句或语义线索',.35)
    if f.matches or f.origin or f.count is not None:add('需要核对断言',.28)
    if f.conditional:add('有条件执行',.4)
    if f.nums and VERIFY.search(f.text) and not (f.matches or f.origin or f.count is not None):
        add('可能包含待核说法',.22)
    if f.nums and len(f.scope)>1 and re.search(SLOT_A+'|'+SLOT_B,f.text):add('单独分配对象',.35)
    if f.path or f.shared or f.early or f.compare:add('关系运算',.32)
    if len(f.fields)>1:add('多目标分配',.3)
    if re.search(r'不要|不需|不用|不许|禁止|只限|除外|之外|并非|别再|取消|不准',f.text):add('排除范围',.4)
    if not f.fields:add('字段需要解释',.3)
    if len(f.scope)>1 and not (BOTH_STRICT.search(f.text) or f.explicit_focus):add('双对象范围待核',.24)
    if f.ctx.get('tentative'):add('未确认的候选',.4)
    confidence=round(max(.05,1-risk),2)
    if confidence>=.85 and len(f.fields)==1 and f.fields[0]in ('year','type','medium') and all(h in f.bound for h in f.scope) and not f.new_old:
        return Route('direct',confidence,parts+['对象确定且只有一个明示字段'],[[f.fields[0],h]for h in f.scope])
    mode='retrieval'if f.description or (f.quotes and not f.matches)else 'plan'
    return Route(mode,confidence,parts or ['需要语义分解'],[])
