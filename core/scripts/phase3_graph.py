"""Create the complete import tables and verify each text span."""

import argparse
import csv
import fcntl
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

from backend.graph import Database
from . import phase_graph as phase1
from .enrich import OUT as BASE, check_release, dump, load, manifest, sha
from .import_persistent import graph_counts, import_files
from .validate_graph import ROOT, read_csv, require
from .verify_tugraph import verify_cases, verify_tables


PHASE = ROOT / "data/knowledge"
FACTS = PHASE / "records" / "facts.jsonl"
OUT = PHASE / "tugraph"
REPORT = PHASE / "TuGraph.json"
NAME = "cma_catalogue"
DESC = "Museum-Catalogue"
KINDS = ("Person", "Place", "Concept", "Story")
RELATIONS = {
    "MENTIONS_PERSON": "Person", "MENTIONS_PLACE": "Place", "HAS_CONTEXT": "Concept",
    "MENTIONS_STORY": "Story", "CATALOG_PLACE": "Place", "CATALOG_PERIOD": "Concept",
}
EVIDENCE = ("field", "surface", "quote", "method", "start")


def schema():
    cfg = load(BASE / "schema.json")
    for label in ["Text" + kind for kind in KINDS] + list(RELATIONS):
        vertex = label not in RELATIONS
        fields = ["id", "name", "zh"] if vertex else list(EVIDENCE)
        props = []
        for field in fields:
            prop = {"name": field, "type": "INT64" if field == "start" else "STRING"}
            if field == "zh":
                prop["optional"] = True
            props.append(prop)
        definition = dict(label=label, type="VERTEX" if vertex else "EDGE", properties=props)
        folder = "vertices" if vertex else "edges"
        file = dict(label=label, path=f"graph/{folder}/{label}.csv", format="CSV", header=1, columns=fields)
        if vertex:
            definition["primary"] = "id"
        else:
            target = "Text" + RELATIONS[label]
            definition["constraints"] = [["Artwork", target]]
            file.update(SRC_ID="Artwork", DST_ID=target, columns=["SRC_ID", "DST_ID"] + fields)
        cfg["schema"].append(definition)
        cfg["files"].append(file)
    cfg["schema"].sort(key=lambda s: s["type"] == "EDGE")
    cfg["files"].sort(key=lambda s: "SRC_ID" in s)
    return cfg


def read_facts(facts_path, artwork_ids):
    nodes = {kind: {} for kind in KINDS}
    edges = {rel: {} for rel in RELATIONS}
    owners = {}
    digest = hashlib.sha256()
    count = 0
    with facts_path.open("rb") as stream:
        for count, line in enumerate(stream, 1):
            digest.update(line)
            try:
                r = json.loads(line)
                aid, kind, rel, key = (r[k] for k in ("artwork_id", "kind", "rel", "key"))
                require(type(aid) is int and aid in artwork_ids, "作品编号缺失或无效")
                require(kind in KINDS and RELATIONS.get(rel) == kind, "关系端点类型不匹配")
                require(type(r["start"]) is int and -(2**63) <= r["start"] < 2**63, "start 超出 INT64 范围")
                for prop in ("key", "name", "field", "surface", "quote", "method"):
                    value = r[prop]
                    require(isinstance(value, str) and value.strip() and not any(c in value for c in "\0\r\n"),
                            prop + " 必须为非空单行文本")
                zh = r["zh"]
                require(zh is None or isinstance(zh, str) and not any(c in zh for c in "\0\r\n"), "zh 类型或内容无效")
                require(len(key.encode("utf-8")) <= 480, "实体键超过 TuGraph 主键限制")
                require(owners.setdefault(key, kind) == kind, "同一 key 出现在多个实体类型")
                entity = nodes[kind].setdefault(key, {"id": key, "name": r["name"], "zh": zh or ""})
                require(entity["name"] == r["name"] and (not entity["zh"] or not zh or entity["zh"] == zh),
                        "同一实体键的代表名或中文标签矛盾")
                if zh:
                    entity["zh"] = zh
                fact = {"SRC_ID": aid, "DST_ID": key, **{p: r[p] for p in EVIDENCE}}
                edges[rel].setdefault((aid, key), fact)
            except (KeyError, ValueError, TypeError) as exc:
                raise ValueError(f"{facts_path.name} 第 {count} 行：{exc}") from exc
    return nodes, edges, count, digest.hexdigest()


def write_rows(path, cols, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=cols, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def query_cases(edges):
    """每种关系都可检查，空类应返回零；有多个作品共享词项时还验证两跳查询。"""
    cases = []
    for rel, kind in RELATIONS.items():
        pattern = f"(a:Artwork)-[r:{rel}]->(t:Text{kind})"
        rows = edges[rel]
        if not rows:
            cases.append(dict(case=rel + " 空关系", query=f"MATCH {pattern} RETURN count(r)", expected=[[0]]))
            continue
        aid = min(key[0] for key in rows)
        expected = [[key, r["field"], r["surface"], r["quote"], r["method"], r["start"]]
                    for (a, key), r in sorted(rows.items()) if a == aid]
        script = f"MATCH {pattern} WHERE a.id={aid} RETURN t.id,r ORDER BY t.id"
        cases.append(dict(case=rel + " 原文证据回查", query=script, columns=["id", *EVIDENCE],
                          expected=expected))

    for rel in ("MENTIONS_STORY", "MENTIONS_PERSON", "MENTIONS_PLACE", "HAS_CONTEXT", "CATALOG_PLACE", "CATALOG_PERIOD"):
        by_term = defaultdict(list)
        by_work = defaultdict(list)
        for aid, term in edges[rel]:
            by_term[term].append(aid)
            by_work[aid].append(term)
        shared = sorted(key for key, group in by_term.items() if len(group) > 1)
        if not shared:
            continue
        aid = min(by_term[shared[0]])
        expected = sorted([other, term] for term in by_work[aid] for other in by_term[term] if aid != other)[:8]
        script = (f"MATCH (a:Artwork)-[:{rel}]->(t:Text{RELATIONS[rel]})<-[:{rel}]-(b:Artwork) "
                  f"WHERE a.id={aid} AND b.id<>a.id RETURN b.id AS other,t.id AS term ORDER BY other,term LIMIT 8")
        cases.append(dict(case="两件作品经相同词项关联", query=script, expected=expected))
        break
    return cases


def build(folder, facts_path=FACTS):
    quality = check_release()
    base_report = load(phase1.REPORT)
    base_release = sha(BASE / "manifest.json")
    require((quality["nodes"], quality["relations"]) == (5606, 15262) and
            base_report["database"] == phase1.NAME and base_report["release"] == base_release,
            "阶段一图版本不一致")
    base_counts = dict(quality["vertices"], **quality["edges"])
    require(base_report["rows"] == base_counts, "阶段一实库与冻结图表的逐标签规模不同")
    cfg = schema()
    ids = {int(r["id"]) for r in read_csv(BASE / "graph/vertices/Artwork.csv")}
    nodes, edges, raw_count, facts_sha = read_facts(facts_path, ids)
    new_rows = {"Text" + k: values for k, values in nodes.items()}
    new_rows.update(edges)
    counts = {}
    folder.mkdir(parents=True, exist_ok=True)
    for item in cfg["files"]:
        name = item["label"]
        path = folder / item["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        if name in new_rows:
            values = new_rows[name]
            write_rows(path, item["columns"], (values[k] for k in sorted(values)))
            counts[name] = len(values)
        else:
            shutil.copyfile(BASE / item["path"], path)
            require(sha(path) == sha(BASE / item["path"]), "阶段一继承表内容不一致：" + name)
            counts[name] = base_counts[name]
    dump(folder / "schema.json", cfg)
    # All label definitions and header-only tables remain available for strict DB verification.
    dump(folder / "files.json", {"files": [item for item in cfg["files"] if counts[item["label"]]]})
    cases = query_cases(edges)
    dump(folder / "query_expectations.json", cases)
    (folder / "checks.cypher").write_text("\n".join("// " + c["case"] + "\n" + c["query"] + ";"
                                                 for c in cases) + "\n", encoding="utf-8")
    added_nodes = sum(len(t) for t in nodes.values())
    added_edges = sum(len(t) for t in edges.values())
    stats = dict(database=NAME, base_database=phase1.NAME, base_nodes=quality["nodes"],
                 base_relations=quality["relations"], base_release=base_release, facts_sha256=facts_sha,
                 fact_rows=raw_count, duplicate_evidence_rows=raw_count-added_edges, added_nodes=added_nodes,
                 added_edges=added_edges, nodes=quality["nodes"]+added_nodes, relations=quality["relations"]+added_edges,
                 rows=counts, deduplication="同一作品、关系类型及实体键保留输入文件中第一次出现的证据。")
    dump(folder / "quality.json", stats)
    dump(folder / "manifest.json", manifest(folder))
    return stats


def check_source_spans(folder):
    source = BASE / "evidence.jsonl"
    with source.open(encoding="utf-8") as stream:
        works = {r["id"]: r for r in map(json.loads, stream)}
    checked = 0
    for rel in RELATIONS:
        for edge in read_csv(folder / "graph" / "edges" / (rel + ".csv")):
            text = works[int(edge["SRC_ID"])]
            for part in edge["field"].split("."):
                field = re.fullmatch(r"([a-zA-Z_][\w]*)(?:\[(\d+)\])?", part)
                require(field is not None, "无法解析证据字段：" + edge["field"])
                text = text[field[1]]
                if field[2] is not None:
                    text = text[int(field[2])]
            pos, surface, quote = int(edge["start"]), edge["surface"], edge["quote"]
            # A quote occurrence must enclose this exact mention, even for repeated strings.
            left = max(0, pos + len(surface) - len(quote))
            require(isinstance(text, str) and pos >= 0 and text[pos:pos+len(surface)] == surface
                    and text.find(quote, left, pos+len(quote)) >= 0, "词项或引文偏移与原字段不符：" + str(edge))
            checked += 1
    return {"fields_and_offsets_checked": checked, "source_sha256": sha(source)}


