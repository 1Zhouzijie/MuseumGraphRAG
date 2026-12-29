"""规范技法词项，并用馆方作者 ID 对同名记录进行可追溯复核。"""

import csv
import re
import unicodedata
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERTICES = ROOT / "graph" / "vertices"
EDGES = ROOT / "graph" / "edges"
VOCAB = ROOT / "data/curation" / "vocabulary"


def _read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _tags(term, patterns):
    # 这些著录并列两种可能媒材，两种解释只有用墨和基底是确定的。
    uncertain_color = " or ink and " in term
    print_process = re.search(r"\b(?:print(?:ed|s)?|woodblock|woodcut|rubbing|photograph(?:y)?)\b", term)
    labels = []
    for label, pattern in patterns:
        if uncertain_color and label in {"设色", "淡设色"}:
            continue
        if label == "墨绘" and print_process:
            continue
        if pattern.search(term):
            labels.append(label)
    return "|".join(labels)


def technique_map():
    """返回旧 ID 到代表 ID、馆方名称、处理理由、中文检索标签的映射。"""
    names = {row["id"]: row["name"] for row in _read(VERTICES / "Technique.csv")}
    aliases = {}
    for row in _read(VOCAB / "technique-aliases.csv"):
        source, target = row["source_id"], row["canonical_id"]
        if source not in names or target not in names or source in aliases or source == target:
            raise ValueError(f"技法等价词项无效或重复：{source} → {target}")
        aliases[source] = (target, row["rule"] + "：" + row["explanation"])
    if any(target in aliases for target, _ in aliases.values()):
        raise ValueError("技法代表词必须直接指向自身，不能出现链式替换或循环")

    patterns = [(r["tag"], re.compile(r["pattern"])) for r in _read(VOCAB / "technique-tags.csv")]
    tags = {term: _tags(term, patterns) for term in names if term not in aliases}
    mapping = {}
    for term in names:
        target, rule = aliases.get(term, (term, "保留馆方原词：未列为已审定等价词的变体。"))
        mapping[term] = {"id": target, "name": names[target], "rule": rule, "tags": tags[target]}
    return mapping


def _name_key(name):
    return " ".join(unicodedata.normalize("NFC", name).casefold().split())


def creator_review():
    """列出共享馆方名称的异 ID 组，保留其姓名、年代描述、原始署名和馆藏号。"""
    creators = {int(r["id"]): r for r in _read(VERTICES / "Creator.csv")}
    owners = defaultdict(set)
    spellings = defaultdict(set)
    for cid, creator in creators.items():
        for field in ("name", "name_original", "name_simplified"):
            spelling = creator[field].strip()
            key = _name_key(spelling)
            if key:
                owners[key].add(cid)
                spellings[key].add(spelling)

    groups = defaultdict(set)
    for key, ids in owners.items():
        if len(ids) > 1:
            groups[tuple(sorted(ids))].update(spellings[key])

    candidate_ids = {cid for group in groups for cid in group}
    artworks = {r["id"]: r["accession_number"] for r in _read(VERTICES / "Artwork.csv")}
    credits = defaultdict(list)
    for edge in _read(EDGES / "CREDITS_CREATOR.csv"):
        cid = int(edge["DST_ID"])
        if cid in candidate_ids:
            credits[cid].append({
                "artwork_id": int(edge["SRC_ID"]),
                "accession_number": artworks[edge["SRC_ID"]],
                **{field: edge[field] for field in ("source_path", "role", "qualifier", "extent")},
            })

    reviews = []
    for ids, names in sorted(groups.items()):
        records = []
        for cid in ids:
            linked = sorted(credits[cid], key=lambda r: (r["accession_number"], r["source_path"]))
            record = dict(creators[cid], id=cid)
            record["credits"] = linked
            record["accessions"] = sorted({r["accession_number"] for r in linked})
            records.append(record)
        if len({_name_key(r["name"]) for r in records}) > 1:
            reason = "存在相同名称写法，但馆方主显示姓名不同。跨语种名称或年代相合不足以判定同一人，保留各自的馆藏署名关系。"
        elif len({r["description"] for r in records}) > 1:
            reason = "馆方主显示姓名相同，人物说明或活动年代写法不同。现有记录缺少可确认两条档案属于同一人的交叉标识，逐条保留署名限定。"
        else:
            reason = "馆方采用不同人物 ID，现有著录未提供同人交叉标识；同名仅用于发现候选。"
        reviews.append({
            "names": sorted(names),
            "ids": list(ids),
            "records": records,
            "decision": "保留独立馆方 ID，列为同名复核候选",
            "reason": reason,
        })
    return reviews
