"""Phase two routing. Historical text is kept out of formal co-exhibition paths."""
import json
import re
from .engine import Engine
from .hybrid import discovery, rank
from .hybrid_index import Index, NAME, ROOT
from .phase_facts import retrieve_enhanced
from .phase_plan import (EnhancedCatalog, is_security_request, parse_enhanced,
                         preprocess, remember_references, UNSUPPORTED)
from .planner import BLOCK

class HybridEngine(Engine):
    hybrid=True
    def __init__(self,database,flash):
        self.db=database
        self.flash=flash
        dbspec=json.loads((ROOT/"data/curation"/"TuGraph.json").read_text(encoding="utf-8"))
        self.verify_database(dbspec)
        self.catalog=EnhancedCatalog(database.query)
        self.index=Index()
        if dbspec["release"]!=self.index.spec["manifest"]:
            raise ValueError("需要在核验过的增强图上重建检索索引")
        self.info=dict(vector_model=NAME,chunks=self.index.spec["chunks"],dimensions=384,
                       release=dbspec["release"],approved_history=dbspec["history_gate"]["kept"])

    def verify_database(self, dbspec):
        if self.db.graph!=dbspec["database"] or self.db.totals()!=[dbspec["nodes"],dbspec["relations"]]:
            raise ValueError("增强图版本不一致")

    def plan(self,question,prev,calls,warnings):
        q,warning=preprocess(question)
        if warning:warnings.append(warning)
        plan=None
        if not (is_security_request(question) or UNSUPPORTED.search(q) or BLOCK.search(q)
                or re.search("下周|今日在展|当前在展|今天.*在展|明天.*在展",q)):
            plan=discovery(q,prev,self.catalog,self.flash,calls,warnings)
        if not plan:
            plan=parse_enhanced(question,prev,self.catalog,self.flash,calls,warnings)
        plan.update(enhanced=True,original=q)
        return plan

    def lookup(self,query,plan,calls):
        intent=plan["intent"]
        if intent in {"hybrid_search","facet_search"}:
            return rank(self.index,query,plan,self.flash,calls)
        if intent=="shows" and re.search("结构化|带编号|展览编号|有编号|正式参展|展览ID",plan["original"],re.I):
            intent="formal_shows"
        pack=retrieve_enhanced(query,intent,plan["ids"],plan["limit"],plan["category"])
        for f in pack["facts"]:
            data=f["data"]
            if data.get("raw_text"):data["excerpt"]=data["raw_text"]
            if data.get("evidence_kind")=="provenance":data["excerpt"]=f["text"]
        return pack

    def decorate(self,prev,context,plan,status,pack):
        if status=="answered" and plan["intent"] in {"hybrid_search","facet_search"}:
            context["art"]=list(context.get("focus",[]))
        context=remember_references(prev,context,plan,status)
        report=pack.get("retrieval")
        if not report:
            used=bool(pack["facts"] or pack.get("reason"))
            mode="精确实体与关系查询" if used else "未执行检索"
            if plan.get("intent")=="shortest_path":mode="图谱路径 · 无向广度优先搜索"
            elif plan.get("intent")=="legacy":mode="旧展史 · 增强图与复核清单联合核对"
            report=dict(mode="graph",method=mode,vector_model=NAME,query=plan["original"],
                        channels=dict(graph=len(pack["facts"]),bm25=0,vector=0),candidates=[],
                        filters=[],notes=["精确问题以已核实的图谱事实作答，未使用相似度改写实体或数字。"] if used else [])
        return context,dict(retrieval=report,graph_name=self.db.graph)
