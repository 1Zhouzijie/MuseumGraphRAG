"""Reproducible phase 1 graph. Rebuild with manage.py rebuild."""
import csv
import fcntl
import gzip
import hashlib
import json
import re
import tempfile
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from . import validate_graph as base
from .clean_text import clean, plain_text
from .validate_graph import ROOT, SNAPSHOT, require, normalized
from .fusion import creator_review, technique_map
from .history_extraction import extract

PHASE = ROOT / "data/curation"
OUT = PHASE / "records"
DC = ("title", "venue", "year", "year_basis", "tour_risk", "date_conflict", "status", "reason", "rule")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def lines(path, values):
    with path.open("w",encoding="utf-8") as f:
        for record in values:
            f.write(json.dumps(record, ensure_ascii=False, separators=(",",":"))+"\n")


def table(path, rows):
    rows = list(rows)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def form(s):
    return " ".join(unicodedata.normalize("NFKC",s or "").split()).casefold()


def history_id(text, date):
    # Identity of a literal evidence record only. Never assign an official exhibition ID.
    return "h_" + hashlib.sha256((text+"\0"+date).encode()).hexdigest()[:24]


def schema():
    cfg = load(ROOT / "schema.json")
    def fields(names):
        return [dict(name=n.rstrip("?"),type="STRING",**({"optional":True} if n.endswith("?") else {}))
                for n in names.split()]
    def vertex(label,names):
        cfg["schema"].append(dict(label=label,type="VERTEX",primary="id",properties=fields("id "+names)))
    def edge(label,src,dst,names):
        cfg["schema"].append(dict(label=label,type="EDGE",constraints=[[src,dst]],
                                  properties=fields("source_path "+names)))
    for spec in cfg["schema"]:
        if spec["label"]=="Technique":
            spec["properties"]+=fields("tags?")
        if spec["label"]=="USES_TECHNIQUE":
            spec["properties"]+=fields("raw_term fusion_rule")
    vertex("TitleAlias","name")
    vertex("HistoryMention","text date_value? title? venue? year? year_basis? tour_risk date_conflict status reason rule")
    vertex("VenueName","name")
    edge("HAS_ALIAS","Artwork","TitleAlias","raw_title")
    edge("HAS_HISTORY","Artwork","HistoryMention","")
    edge("NAMES_VENUE","HistoryMention","VenueName","raw_venue")
    cfg["schema"].sort(key=lambda s:s["type"]=="EDGE")
    cfg["files"]=[]
    for spec in cfg["schema"]:
        label=spec["label"]
        folder="vertices" if spec["type"]=="VERTEX" else "edges"
        extra={}
        if folder=="edges":
            a,b=spec["constraints"][0]
            extra={"SRC_ID":a,"DST_ID":b}
        cfg["files"].append(dict(path=f"graph/{folder}/{label}.csv",label=label,format="CSV",header=1,
                                **extra,columns=list(extra)+[p["name"] for p in spec["properties"]]))
    return cfg


def read_source():
    with gzip.open(SNAPSHOT,"rt",encoding="utf-8") as f:
        return {str(a["id"]):a for a in map(json.loads,f)}
    

def materialize(out):
    verify = base.validate(ROOT/"graph")
    require(verify==load(ROOT/"graph/quality.json"),"基线校验报告不匹配")
    data,_=base.read_tables(ROOT/"graph")
    raw=read_source()
    with (ROOT/"graph/evidence.jsonl").open(encoding="utf-8") as f:
        evidence={str(a["id"]):a for a in map(json.loads,f)}
    cfg=schema()
    dump(out/"schema.json", cfg)
    for k in ("TitleAlias","HistoryMention","VenueName","HAS_ALIAS","HAS_HISTORY","NAMES_VENUE"):
        data[k]={}
    terms=technique_map()
    require(set(terms)==set(data["Technique"]),"词典漏项")
    old_tech=data["Technique"]
    tstats=Counter(t for _,t in data["USES_TECHNIQUE"])
    data["Technique"]={}
    data["USES_TECHNIQUE"]={}
    for name,p in terms.items():
        key=p["id"]
        require(key in terms and terms[key]["id"]==key and p["name"]==old_tech[key]["name"], name)
        data["Technique"][key]=dict(id=key,name=p["name"],tags=terms[key].get("tags",""))
    table(out/"technique_map.csv", (dict(original_id=k,original_name=old_tech[k]["name"],works=tstats[k],
          canonical_id=v["id"],canonical_name=v["name"],rule=v["rule"],tags=terms[v["id"]].get("tags",""))
          for k,v in sorted(terms.items())))
    dump(out/"creator_review.json",creator_review())
    audit=[]
    aliases=[]
    lookup=defaultdict(set)
    for key,a in data["Artwork"].items():
        for field in ("title_original","title_simplified","title","accession_number"):
            if a[field]:
                lookup[form(a[field])].add(key)
    for key,r in raw.items():
        ev=evidence[key]
        ev["provenance"]=r["provenance"]  # Keep all subfields, including notes, ordering and citations.
        p=terms[normalized(r["technique"])]
        data["USES_TECHNIQUE"][key,p["id"]]=dict(SRC_ID=key,DST_ID=p["id"],source_path="technique",
                                                 raw_term=clean(r["technique"]),fusion_rule=p["rule"])
        for i,alias in enumerate(r["alternate_titles"]):
            title=clean(alias)
            k=form(title)
            path=f"alternate_titles[{i}]"
            state="new" if key not in lookup[k] else "existing"
            require(k, f"空别名 {key}")
            if state=="new":
                data["TitleAlias"].setdefault(k,dict(id=k,name=title))
                data["HAS_ALIAS"][key,k]=dict(SRC_ID=key,DST_ID=k,source_path=path,raw_title=title)
            lookup[k].add(key)
            aliases.append(dict(artwork_id=key,number=r["accession_number"],source_path=path,
                                title=title,lookup=k,state=state))
        for i,mention in enumerate(ev["exhibitions"]["legacy"]):
            text=mention["description"] or ""
            date=mention.get("opening_date") or ""
            path=f"exhibitions.legacy[{i}]"
            ext=extract(text, date or None)
            h=history_id(text,date) if text else ""
            fields={k:ext.get(k,"") or "" for k in DC}
            audit.append(dict(artwork_id=key,number=r["accession_number"],source_path=path,
                              history_id=h,text=text,date_value=date,**fields,url=r["url"]))
            if not text:
                continue
            record=dict(id=h,text=text,date_value=date,**fields)
            require(data["HistoryMention"].setdefault(h,record)==record, "展史文本键冲突")
            require((key,h) not in data["HAS_HISTORY"],"相同展史重复，需保留多条证据路径")
            data["HAS_HISTORY"][key,h]=dict(SRC_ID=key,DST_ID=h,source_path=path)
            if fields["status"]=="candidate" and fields["venue"]:
                v=form(fields["venue"])
                data["VenueName"].setdefault(v,dict(id=v,name=fields["venue"]))
                data["NAMES_VENUE"][h,v]=dict(SRC_ID=h,DST_ID=v,source_path="description",
                                               raw_venue=fields["venue"])
    for row in aliases:
        row["candidates"]=len(lookup[row["lookup"]])
    table(out/"aliases.csv",aliases)
    table(out/"history.csv",audit)
    table(out/"history_review.csv",[r for r in audit if r["status"]!="candidate"])
    lines(out/"evidence.jsonl",evidence.values())
    dump(out/"lookup.json",{k:sorted(v) for k,v in sorted(lookup.items())})
    for spec in cfg["files"]:
        path=out/spec["path"]
        path.parent.mkdir(exist_ok=True,parents=True)
        if spec["label"] not in {"Technique","USES_TECHNIQUE","TitleAlias","HistoryMention","VenueName",
                                 "HAS_ALIAS","HAS_HISTORY","NAMES_VENUE"}:
            path.write_bytes((ROOT/spec["path"]).read_bytes())
            continue
        items=data[spec["label"]]
        table(path,({k:items[i][k] for k in spec["columns"]} for i in sorted(items)))
    return cfg


def audit_names(tables, raw):
    counts=Counter()
    for key,r in raw.items():
        def check(label,idx,expected):
            row=tables[label][str(idx)]
            for k,val in expected.items():
                require(row[k]==val,f"{label} {idx} {k} 与快照不符")
            counts[label]+=1
        check("Artwork",key,dict(title=clean(r["title"]),title_original=clean(r.get("title_in_original_language")),
                            url=r["url"],accession_number=r["accession_number"],creation_date=clean(r["creation_date"]),
                            description=plain_text(r.get("description"))))
        for p in r["creators"]:
            if p["id"]==64411:continue
            check("Creator",p["id"],dict(name=clean(p["description"]).split(" (")[0],
                name_original=clean(p.get("name_in_original_language")),description=clean(p["description"]),
                birth_year=str(p.get("birth_year") or ""),death_year=str(p.get("death_year") or "")))
        for s in r["exhibitions"]["current"]:
            check("Exhibition",s["id"],dict(title=clean(s["title"]),opening_date=s["opening_date"][:10]))
            require(tables["EXHIBITED_IN"][key,str(s["id"])]["description"]==plain_text(s.get("description")),"正式展览原文 "+key)
    return dict(counts)


def verify(root):
    cfg=load(root/"schema.json")
    require(cfg==schema(),"增强版 Schema 发生漂移")
    check=base.validate(ROOT/"graph")
    require(check==load(ROOT/"graph/quality.json"),"基线发生变化")
    data,labels=base.read_tables(root/"graph", cfg)
    for spec in load(ROOT/"schema.json")["files"]:
        if spec["label"] not in ("Technique","USES_TECHNIQUE"):
            require(sha(ROOT/spec["path"])==sha(root/spec["path"]),spec["label"]+" 基线表改动")
    raw=read_source()
    fields=audit_names(data,raw)
    alias=load(root/"lookup.json")
    with (root/"evidence.jsonl").open(encoding="utf-8") as f:
        evidence=list(map(json.loads,f))
    ev={str(a["id"]):a for a in evidence}
    require(len(ev)==len(evidence) and set(ev)==set(raw),"证据不全")
    with (ROOT/"graph/evidence.jsonl").open(encoding="utf-8") as f:
        for record in map(json.loads,f):
            k=str(record["id"])
            record["provenance"]=raw[k]["provenance"]
            require(record==ev[k],"原始流传脚注或其他证据不一致 "+k)
    terms=technique_map()
    require(load(root/"creator_review.json")==creator_review(),"同名审核结果不一致")
    hist=base.read_csv(root/"history.csv")
    hist_index={(r["artwork_id"],r["source_path"]):r for r in hist}
    aliasrows=base.read_csv(root/"aliases.csv")
    aidx={(a["artwork_id"],a["source_path"]):a for a in aliasrows}
    official={i for i,j in data["EXHIBITED_IN"]}
    baseline=defaultdict(set)
    target=defaultdict(set)
    counts=Counter()
    for k,r in raw.items():
        art=data["Artwork"][k]
        for field in ("title_original","title_simplified","title","accession_number"):
            if art[field]:
                baseline[form(art[field])].add(k)
                target[form(art[field])].add(k)
        term=terms[normalized(r["technique"])]
        edge=data["USES_TECHNIQUE"][k,term["id"]]
        node=data["Technique"][term["id"]]
        require(edge["source_path"]=="technique" and edge["raw_term"]==clean(r["technique"]) and
                edge["fusion_rule"]==term["rule"] and node["name"]==term["name"] and
                node["tags"]==terms[term["id"]].get("tags",""),"技法追溯 "+k)
        counts["terms"]+=1
        counts["tagged"]+=bool(node["tags"])
        counts["remapped"]+=normalized(r["technique"])!=term["id"]
        for i,s in enumerate(r["alternate_titles"]):
            title=form(s)
            path=f"alternate_titles[{i}]"
            a=aidx[k,path]
            require(a["lookup"]==title and a["title"]==clean(s) and a["number"]==art["accession_number"]
                    and int(a["candidates"])==len(alias[title]), "别名审计 "+k)
            counts["aliases"]+=1
            if k not in target[title]:
                e=data["HAS_ALIAS"][k,title]
                require(e["source_path"]==path and e["raw_title"]==clean(s) and a["state"]=="new"
                        and form(data["TitleAlias"][title]["name"])==title,"别名回查 "+k)
                counts["new"]+=1
            else:
                require(a["state"]=="existing","已有别名 "+k)
            target[title].add(k)
        legacy=r["exhibitions"]["legacy"]
        if legacy and k not in official:
            counts["only_legacy"]+=1
            counts["only_legacy_rows"]+=len(legacy)
        usable=False
        for i,s in enumerate(legacy):
            path=f"exhibitions.legacy[{i}]"
            row=hist_index[k,path]
            counts["all"]+=1
            text=plain_text(s.get("description"))
            require(text==(ev[k]["exhibitions"]["legacy"][i]["description"] or ""),"展史原文 "+k)
            date=s.get("opening_date") or ""
            require((text,date,k,r["accession_number"],r["url"])==
                    (row["text"],row["date_value"],row["artwork_id"],row["number"],row["url"]), "原始路径 "+k)
            fields2=extract(text, date or None)
            require(all(row[f]==(fields2.get(f) or "") for f in DC),"抽取字段与规则结果不一致 "+k)
            if not text:
                require(row["status"]=="empty" and not row["history_id"],"空证据入图")
                continue
            h=history_id(text,date)
            rec=data["HistoryMention"][h]
            require(data["HAS_HISTORY"][k,h]["source_path"]==path and row["history_id"]==h and
                    all(rec[f]==row[f] for f in DC+("text","date_value")),"展史回查 "+k)
            counts["nonempty"]+=1
            if rec["status"]=="candidate":
                require(rec["tour_risk"]=="no" and rec["date_conflict"]!="yes" and
                        bool(rec["year"] and rec["venue"] and rec["title"]), "有风险的文本被升级")
                v=form(rec["venue"])
                require(data["NAMES_VENUE"][h,v]==dict(SRC_ID=h,DST_ID=v,raw_venue=rec["venue"],
                        source_path="description") and form(data["VenueName"][v]["name"])==v,"场馆证据 "+h)
                usable=True
        if k not in official and usable:counts["legacy_candidate_only"]+=1
    require(len(data["NAMES_VENUE"])==sum(h["status"]=="candidate" for h in data["HistoryMention"].values()),
            "场馆关系存在额外记录")
    require(len(aliasrows)==len(aidx)==counts["aliases"] and counts["new"]==len(data["HAS_ALIAS"]),"别名错位")
    require(alias=={k:sorted(v) for k,v in target.items()},"别名候选丢失")
    require(len(hist_index)==len(hist)==counts["all"] and counts["nonempty"]==len(data["HAS_HISTORY"]),
            "展史错位")
    require(base.read_csv(root/"history_review.csv")==[a for a in hist if a["status"]!="candidate"],"复核清单")
    require(len(data["USES_TECHNIQUE"])==len(raw),"技法关系缺漏")
    termrows=base.read_csv(root/"technique_map.csv")
    freq=Counter(normalized(r["technique"]) for r in raw.values())
    require(len(termrows)==len(terms) and set(x["original_id"] for x in termrows)==set(terms),"词表覆盖")
    for x in termrows:
        t=terms[x["original_id"]]
        require(t["id"]==x["canonical_id"] and t["rule"]==x["rule"] and x["canonical_name"]==t["name"]
                and normalized(x["original_name"])==x["original_id"] and int(x["works"])==freq[x["original_id"]]
                and x["tags"]==terms[t["id"]].get("tags",""),"词表审核")
    long_checks=base.check_samples({**data,"USES_TECHNIQUE":base.read_tables(ROOT/"graph")[0]["USES_TECHNIQUE"]},ev)
    vs={k:len(data[k]) for k in data if labels[k]["type"]=="VERTEX"}
    es={k:len(data[k]) for k in data if labels[k]["type"]=="EDGE"}
    return dict(records=len(raw),snapshot_sha256=sha(SNAPSHOT),vertices=vs,edges=es,
        nodes=sum(vs.values()),relations=sum(es.values()),base_checks_on_original_terms=long_checks,
        creator_groups=len(creator_review()),source_checks=fields,counts=dict(counts),
        history_status=dict(Counter(h["status"] for h in hist)),
        conflicts=sum(h["date_conflict"]=="yes" for h in hist),tours=sum(h["tour_risk"]=="yes" for h in hist),
        legacy_unique_nonempty=len({h["text"] for h in hist if h["text"]}),
        provenance_rows=sum(len(r["provenance"]) for r in raw.values()),
        with_footnotes=sum(bool(p.get("footnotes")) for r in raw.values() for p in r["provenance"]),
        baseline_forms=len(baseline),forms=len(alias),ambiguous_alias_forms=len({a["lookup"] for a in aliasrows
        if len(alias[a["lookup"]])>1}),alias_works=len({a["artwork_id"] for a in aliasrows}),
        labels_verified=len(labels),original_unchanged_tables=10)


def manifest(root):
    return {p.relative_to(root).as_posix():sha(p) for p in sorted(root.rglob("*"))
            if p.is_file() and p.name not in (".DS_Store","manifest.json")}


def check_release(root=OUT):
    require(manifest(root)==load(root/"manifest.json"),"导出文件与清单不一致")
    report=verify(root)
    require(report==load(root/"quality.json"),"结构校验结果已过期")
    return report


