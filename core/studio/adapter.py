"""One ledger and replay format for all model paths, including inherited specialized queries."""
from advanced.cloud import Gateway,Unavailable
class LedgerAdapter:
    def __init__(self,gw):self.gw=gw
    @property
    def key(self):return self.gw.enabled
    def budget(self):return self.gw.flash.budget()
    def call(self,kind,system,job,limit,trace):
        return self.gw.call('legacy_'+kind,system,job,limit,trace)
class Budget:
    """Bound time and tool decisions in one dialog turn. No LLM receives attachments."""
    def __init__(self,gw,trace,cap=7):
        self.gw=gw;self.trace=trace;self.cap=cap;self.n=0;self.issues=[]
    def invoke(self,kind,prompt,data,limit):
        if not self.gw.enabled:return {}
        if self.n>=self.cap:
            self.issues.append('本轮模型次数已达上限')
            return {}
        self.n+=1
        try:return self.gw.call('agent_'+kind,prompt,data,limit,self.trace)
        except (Unavailable,TypeError,KeyError,ValueError,IndexError):
            if self.gw.mode=='replay':raise
            self.issues.append('模型不可用或回复格式异常，切换到固定字段')
            return {}
