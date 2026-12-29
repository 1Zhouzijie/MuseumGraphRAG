"""The release and the trials call the same entry point. Image requests retain the frozen engine."""
from .library import Library
from .interpret import Frame,PERSONAL
from .dispatch import Turn
from . import ARMS
from inquiry.engine import Workbench
from inquiry.server import ReadingRoom
from backend.phase_plan import is_security_request

class Autonomy:
    def channel(self,arm='Agent18',check_dir=None,replay=False,library=None):
        if arm not in ARMS:raise ValueError('未知实验组')
        self.arm=arm;self.check_dir=check_dir;self.replay=replay
        self.lib=library or Library(self.records,self.index)
        self.info.update(phase=18,dispatch=arm)
    def answer(self,question,prev=None,photo=None,caption=None):
        prev=prev or {}
        if photo is None and not caption:
            q=question.strip()
            frame=Frame(q,prev,self.lib)
            if frame.unsafe or is_security_request(q) and not frame.terms:
                t=Turn(frame,self.db,self.gateway,self.arm)
                t.stop='incomplete';t.t['blocked']=True
                response=t.render()
                response['answer']='这里只能查询公开馆藏资料。请勿提供个人信息或要求执行系统操作。'
                response['context']=dict(prev)
                return response
            if frame.eligible():
                return Turn(frame,self.db,self.gateway,self.arm,self.check_dir,self.replay).finish()
        # A previous image or multi-entity list is still handled by its original scoped tools.
        return super().answer(question,prev,photo,caption)

class Bench(Autonomy,Workbench):
    def __init__(self,gw,arm='Agent18',journal=None,replay=False,library=None):
        super().__init__(gw,inspector=gw.enabled,journal=journal,replay=replay)
        self.channel(arm,journal,replay,library)
class Service(Autonomy,ReadingRoom):
    def __init__(self,gw,journal=None,replay=False):
        super().__init__(gw);self.channel('Agent18',journal,replay)
        self.inspector.folder=journal;self.inspector.replay=replay
