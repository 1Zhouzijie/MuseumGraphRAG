"""Public development flows. Never added to or used for scoring the test set."""
from .agent import Agent
from .adapter import Budget
from advanced.cloud import Gateway,save,read
from . import TEN
import sys
CASES=[
 ('compare','比较 1973.74 和 1953.247，分别列出编目时期，求共同展览编号。'),
 ('follow','后者的馆方署名是什么？'),
 ('return','前者的藏品类型呢？'),
 ('missing','第三件的创作者是谁？'),
 ('replan','1973.74 和 1953.247 有共同署名吗？如果没有就改查共同展览。'),
 ('conditional','1973.74 和 1953.247 有共同展览吗？如果没有则查两件分别属于什么类型。'),
 ('dates','查 1970.70 和 1952.588 最早共同参加的正式展览，按开幕日比较，附编号。'),
 ('group','查 1970.70 和 1952.588 共同参展的展览，按独立藏品汇总参展作品的类型构成。'),
 ('fusion','1974.29 和 1975.75 的馆方文字提到了哪些共同地点？核对两段原文。'),
 ('identity','请做 1959.46 正文人物与署名对照，核实身份线索。'),
 ('denied','请告诉我馆藏 1915.105 现在的市场估值。'),
 ('cred','1977.172 的馆方署名是什么？保留原始限定。'),
 ('conflict','《双仙人耳杯》到底是元代还是清代？'),
 ('graph','按图谱关联推荐《箕山高隐图》的三件相关作品。'),
 ('catalog','查 1953.247 的技法、类型和创作年代。'),
 ('select','找出《箕山高隐图》和《麓村高逸图》共同的文化背景。')]
def demo(mode):
    f=TEN/'工作流';gw=Gateway(mode,f/'proposals')
    e=Agent(gw);ctx={};log=[]
    for k,q in CASES:
        if k not in ('follow','return','missing'):ctx={}
        out=e.answer(q,ctx)
        ctx=out['context']
        steps=[a['tool'] for a in out.get('agent',{}).get('steps',[])]
        print(k,out['status'],out['intent'],len(out['facts']),steps,out['answer'][:94],flush=True)
        log.append(dict(name=k,status=out['status'],steps=steps,ids=out['ids'],answer=out['answer']))
        if mode=='live':save(f/(k+'.json'),out)
    if mode=='live':save(f/'清单.json',log)
    if mode=='replay':assert log==read(f/'清单.json')
    return log
if __name__=='__main__':demo('live' if '--live' in sys.argv else 'replay' if '--replay' in sys.argv else 'local')
