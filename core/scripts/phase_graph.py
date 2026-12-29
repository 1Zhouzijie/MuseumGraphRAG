"""Manage the fixed phase-one graph. Default execution is read-only in TuGraph."""
import argparse
import fcntl
import json
import re
import shutil
import tempfile
from pathlib import Path

from backend.graph import Database
from .enrich import PHASE, OUT, check_release, dump, load, sha
from .validate_graph import require, read_csv
from .verify_persistent import post
from .import_persistent import graph_counts, import_files
from .verify_tugraph import verify_cases, verify_tables

NAME="cma_curated"
DESC="Museum-Curation"
REPORT=PHASE/"TuGraph.json"


def model(query,schema,create=False):
    found=set()
    for group,proc in (("VERTEX","db.vertexLabels"),("EDGE","db.edgeLabels")):
        existing={row[0] for row in query(f"CALL {proc}()")}
        expected={s["label"] for s in schema if s["type"]==group}
        require(existing<=expected,"该图含其他标签，停止")
        found.update(existing)
    for spec in schema:
        label=spec["label"]
        kind=spec["type"].lower()
        if label not in found:
            require(create,"缺少定义 "+label)
            third=spec.get("primary") or json.dumps(spec["constraints"],separators=(",",":"))
            fields=",".join("['%s','%s',%s]"%(p["name"],p["type"].lower(),str(bool(p.get("optional"))).lower())
                            for p in spec["properties"])
            query(f"CALL db.createLabel('{kind}','{label}','{third}',{fields})")
            print("创建模型",label,flush=True)
        props=query(f"CALL db.getLabelSchema('{kind}','{label}')")
        require({f:(t.upper(),str(o).lower() in ("true","1")) for f,t,o in props}==
                {p["name"]:(p["type"],p.get("optional",False)) for p in spec["properties"]},label+" 属性不一致")


def queries(run):
    result=[]
    blocks=(PHASE/"checks.cypher").read_text(encoding="utf-8").split(";\n")
    for block in blocks:
        if not block.strip():continue
        title,script=block.strip().split("\n",1)
        require(script.startswith("MATCH ") and not re.search(r"\b(?:CREATE|DROP|SET|CALL|DELETE|MERGE|REMOVE)\b",script,re.I),"仅允许只读查询")
        rows=run(script)
        result.append(dict(case=title[3:],query=script,rows=rows))
    a,b,c,d,e,f,g,h=[item["rows"] for item in result]
    checks=[len(a)==1 and a[0][:2]==[75575,"2020.179"],[item[0] for item in b]==[83457,83458,83459],
            {x[1]:x[-1] for x in c}=={"Hanging scroll; ink on paper":11,"hanging scroll, ink on paper":5,
                                     "hanging scroll; ink on paper":23},
            len(d)==1 and d[0][3:]==["1983","The Mansfield Art Center","candidate"],
            len(e)==1 and e[0][2]=="1983" and e[0][3].startswith("2010") and e[0][4:]==["yes","review"],
            [x[0] for x in f]==[6269,31494] and f[0][3]=="after",g==[[0]],h==[[0]]]
    for q,ok in zip(result,checks):
        require(ok,str(q))
    return result


def check_indexes(run,cfg,create):
    wanted={(item["label"],prop["name"]) for item in cfg["schema"] for prop in item["properties"]
            if prop.get("index")}
    def indexes():
        return {(r[0],r[1]) for r in run("CALL db.indexes()") if r[2]=="vertex"}
    have=indexes()
    require(all((s["label"],s["primary"]) in have for s in cfg["schema"] if s["type"]=="VERTEX"),
            "顶点 ID 索引不全")
    if create:
        for label,field in sorted(wanted-have):
            run(f"CALL db.addIndex('{label}','{field}',false)")
    require(wanted<=indexes(),"缺少辅助索引，可执行 --ensure-indexes")
    return sorted(".".join(x) for x in wanted)


