"""Read-only evidence retrieval for the frozen phase-one graph and its sidecars."""
import csv
from collections import defaultdict
from copy import deepcopy
from functools import lru_cache
import hashlib
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
import unicodedata

from . import retrieval as base


PHASE = Path(__file__).resolve().parents[1] / "data/curation"
EVIDENCE = PHASE / "records/evidence.jsonl"
CANDIDATES = PHASE / "evaluation/history_candidates.csv"
QUEUE = PHASE / "evaluation/history_queue.csv"
EVIDENCE_SHA = "7066fa83a93974880d194a08f497edbd0b5fd3439f0539d684e79d53e9e9946a"
CANDIDATES_SHA = "6db66d3ed361f7c1e5156472f79ef6a85e15b8ad3796fcac9b73380642cd92a3"
QUEUE_SHA = "d79a05fa8c69ef1fb06c9adcb2ebae06a98c3465524b98a4ec6473d60da73e19"
HISTORY_FIELDS = ("text", "date_value", "title", "venue", "year", "year_basis",
                  "tour_risk", "date_conflict", "status", "reason", "rule")
LEGACY_NOTE = "旧展史为馆方文字著录中的线索，没有正式展览 ID，不计入共展、推荐或最短路径。"


class EvidenceUnavailable(ValueError):
    pass


def checked_bytes(path, expected):
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise EvidenceUnavailable("本地核准资料不可读，无法提供可核验的证据。") from exc
    if hashlib.sha256(raw).hexdigest() != expected:
        raise EvidenceUnavailable("本地核准资料的文件指纹不符，已停止使用该资料。")
    return raw


@lru_cache(maxsize=1)
def evidence_index(raw):
    return {r["id"]: r for r in map(json.loads, raw.splitlines())}


def evidence_for(art):
    row = evidence_index(checked_bytes(EVIDENCE, EVIDENCE_SHA)).get(art["id"])
    if (row is None or row["accession_number"] != art["accession"] or row["url"] != art["url"]
            or row["title"] != art["title_english"]):
        raise EvidenceUnavailable("图中的作品身份与核准的本地证据不一致。")
    return row


@lru_cache(maxsize=1)
def history_gate(allowed_bytes, queue_bytes):
    def records(raw):
        return csv.DictReader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True)
    allowed, blocked = defaultdict(dict), defaultdict(set)
    for row in records(allowed_bytes):
        allowed[int(row["artwork_id"])][row["source_path"]] = row
    for row in records(queue_bytes):
        reasons = blocked[int(row["artwork_id"])]
        if row["date_conflict"] == "yes":
            reasons.add("正文与开幕日期字段存在日期冲突")
        if row["tour_risk"] == "yes":
            reasons.add("巡展或续站信息待复核")
        if row["status"] == "empty":
            reasons.add("展史正文为空")
        if row["date_conflict"] != "yes" and row["tour_risk"] != "yes" and row["status"] != "empty":
            reasons.add("著录字段尚待复核")
    return allowed, blocked


def form(s):
    return " ".join(unicodedata.normalize("NFKC", s or "").split()).casefold()


def graph_art(q, item):
    rows = q(f"MATCH (a:Artwork {{id:{item}}}) RETURN {base.art_fields('a')}")
    if len(rows) == 1 and rows[0][0] == item:
        return base.artwork(rows[0])
    raise EvidenceUnavailable("增强图中未查到可核实身份的对应作品。")


def detail(q, out, item):
    rows = q(f"MATCH (a:Artwork {{id:{item}}})-[h:HAS_TYPE]->(t:ObjectType), "
             f"(a)-[u:USES_TECHNIQUE]->(m:Technique) RETURN {base.art_fields('a')}, "
             "a.creation_date,a.year_start,a.year_end,t.id,t.name_zh,m.id,m.name,"
             "h.source_path,u.source_path,a.title_original,u.raw_term,u.fusion_rule,m.tags")
    if len(rows) != 1 or rows[0][0] != item:
        raise EvidenceUnavailable("增强图中未查到该作品完整的类型与技法关系。")
    row = rows[0]
    a = base.artwork(row[:5])
    date, start, end, tid, typ, mid, medium, tp, mp, original, raw, rule, tags = row[5:]
    record = evidence_for(a)
    if " ".join(unicodedata.normalize("NFC", record["technique"]).split()) != raw or mp != "technique" or tp != "type":
        raise EvidenceUnavailable("图中技法原词或来源路径与核准证据不一致。")
    root = out.art(a)
    out.edge(root, "HAS_TYPE", out.node("ObjectType", tid, typ))
    out.edge(root, "USES_TECHNIQUE", out.node("Technique", mid, medium))
    tag_list = tags.split("|") if tags else []
    title_note = f"原文题名为《{original}》" if original else "馆方未列原文题名"
    tag_note = "；检索标签为" + "、".join(tag_list) if tag_list else "；本词未配置检索标签"
    out.fact(f"{base.caption(a)}的馆方 ID 为 {item}，馆藏号为 {a['accession']}。"
             f"{title_note}，英文题名为《{a['title_english']}》。创作年代为 {date}，类型为{typ}。"
             f"馆方材质与技法原词为 {raw}；本项目归并后的代表词为 {medium}{tag_note}。",
             [base.source(a, "id, title, title_in_original_language, accession_number, creation_date, type, technique")],
             artwork=a, title_original=original, title_english=a["title_english"], date=date,
             year_start=start, year_end=end, object_type=typ, technique=raw, raw_term=raw,
             canonical_technique=medium, technique_tags=tag_list, fusion_rule=rule)
    out.focus.append(item)
    aliases = record["alternate_titles"] or []
    alias_rows = q(f"MATCH (a:Artwork {{id:{item}}})-[r:HAS_ALIAS]->(n:TitleAlias) "
                   "RETURN r.source_path,r.raw_title,n.id,n.name ORDER BY r.source_path")
    # Aliases identical to an indexed title can have a source entry without a graph edge.
    for path, title, key, name in alias_rows:
        index = re.fullmatch(r"alternate_titles\[(\d+)\]", path)
        if (not index or int(index[1]) >= len(aliases) or form(aliases[int(index[1])]) != form(title)
                or key != form(title) or form(name) != key):
            raise EvidenceUnavailable("图中的别名来源与馆方原始字段不一致。")
        out.edge(root, "HAS_ALIAS", out.node("TitleAlias", key, name))
    if aliases:
        out.fact(f"{base.caption(a)}的馆方别名字段列有" + "、".join(f"《{s}》" for s in aliases) + "。",
                 [base.source(a, f"alternate_titles[{i}]") for i in range(len(aliases))],
                 artwork=a, aliases=list(aliases))


def legacy(q, out, item, limit, formal_absent):
    a = graph_art(q, item)
    allowed, blocked = history_gate(checked_bytes(CANDIDATES, CANDIDATES_SHA), checked_bytes(QUEUE, QUEUE_SHA))
    expected = allowed.get(item, {})
    fields = ",".join("h." + field for field in HISTORY_FIELDS)
    rows = q(f"MATCH (a:Artwork {{id:{item}}})-[r:HAS_HISTORY]->(h:HistoryMention)"
             f"-[v:NAMES_VENUE]->(n:VenueName) RETURN a.id,r.source_path,h.id,{fields},"
             "v.raw_venue,v.source_path,n.id,n.name ORDER BY r.source_path")
    matches = {}
    seen = set()
    for owner, path, hid, *rest in rows:
        duplicate = path in seen
        seen.add(path)
        row = expected.get(path)
        if not row:
            continue
        published = tuple(row[f] for f in HISTORY_FIELDS)
        actual = tuple("" if value is None else value for value in rest[:-4])
        venue, vpath, key, name = rest[-4:]
        if (duplicate or owner != item or row["history_id"] != hid or row["number"] != a["accession"]
                or row["url"] != a["url"] or actual != published or row["status"] != "candidate"
                or row["tour_risk"] != "no" or row["date_conflict"] == "yes"
                or venue != row["venue"] or vpath != "description" or form(venue) != key or form(name) != key):
            matches.pop(path, None)
            continue
        matches[path] = (row, key, name)
    reasons = sorted(blocked.get(item, ()))
    if len(matches) != len(expected):
        reasons.append("增强图与核准清单中的来源或字段未完整匹配")
    prefix = "增强图中没有这件作品带展览 ID 的正式参展记录。" if formal_absent else ""
    if not matches:
        detail_reason = "；".join(reasons) if reasons else "馆方快照中没有可核验的旧展史文字"
        raise EvidenceUnavailable(prefix + "没有可发布的旧展史线索。" + detail_reason + "。")
    out.warn(LEGACY_NOTE)
    if reasons:
        out.warn("其余未发布条目涉及" + "；".join(reasons) + "。")
    for path in sorted(matches, key=lambda p: int(p.split("[")[1][:-1]))[:limit]:
        row, key, name = matches[path]
        title, venue, year = (row[f] for f in ("title", "venue", "year"))
        mention = out.node("HistoryMention", row["history_id"], title)
        out.edge(out.art(a), "HAS_HISTORY", mention)
        out.edge(mention, "NAMES_VENUE", out.node("VenueName", key, name))
        out.fact(prefix + f"{base.caption(a)}的馆方旧展史文字提到《{title}》、{venue} 和 {year} 年。"
                 "这条著录没有正式展览 ID，仅作旧展史线索。",
                 [base.source(a, path + ".description")], artwork=a, evidence_kind="legacy_candidate",
                 source_path=path, history_id=row["history_id"], raw_text=row["text"], title=title,
                 venue=venue, year=year, year_basis=row["year_basis"], date_value=row["date_value"],
                 total=len(matches), date_conflict=row["date_conflict"], rule=row["rule"])
        out.focus.append(item)


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chunks = []

    def handle_data(self, data):
        self.chunks.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "br", "li", "div"):
            self.chunks.append(" ")

    def handle_endtag(self, tag):
        if tag in ("p", "li", "div"):
            self.chunks.append(" ")


def plain(value):
    reader = PlainText()
    reader.feed(value or "")
    reader.close()
    return " ".join("".join(reader.chunks).split())


def provenance(q, out, item, limit):
    a = graph_art(q, item)
    records = evidence_for(a)["provenance"]
    if not records:
        raise EvidenceUnavailable("图中已核实该作品，馆方快照中的流传著录为空。")
    out.art(a)
    out.focus.append(item)
    for index, entry in enumerate(records[:limit]):
        path = f"provenance[{index}]"
        details = [plain(entry["description"])]
        sources = [base.source(a, path + ".description")]
        if entry.get("date"):
            details.append("馆方时间字段为 " + plain(entry["date"]))
            sources.append(base.source(a, path + ".date"))
        for field, label in (("footnotes", "脚注"), ("citations", "引文")):
            for n, value in enumerate(entry.get(field) or []):
                details.append(label + str(n + 1) + "：" + plain(value))
                sources.append(base.source(a, f"{path}.{field}[{n}]"))
        out.fact(f"{base.caption(a)}有 {len(records)} 条馆方流传著录。第 {index + 1} 条记载"
                 + "；".join(details) + "。", sources, artwork=a, evidence_kind="provenance",
                 source_path=path, raw=deepcopy(entry), total=len(records))


def retrieve_enhanced(query, intent, ids, limit=3, category=None):
    if intent not in ("detail", "shows", "formal_shows", "legacy", "provenance"):
        return base.retrieve(query, intent, ids, limit, category)
    out = base.Result()
    if (not isinstance(ids, (list, tuple)) or not ids or type(limit) is not int
            or any(type(i) is not int or not 0 < i <= 2**63 - 1 for i in ids)):
        return out.pack()
    item = ids[0]
    limit = min(10, max(1, limit))
    try:
        if intent == "detail":
            detail(query, out, item)
        elif intent == "provenance":
            provenance(query, out, item, limit)
        else:
            if intent in ("shows", "formal_shows"):
                base.shows(query, out, item, limit)
                if intent == "formal_shows":
                    if not out.facts:
                        raise EvidenceUnavailable("图中没有这件作品带展览 ID 的正式参展记录，无法给出展览编号。")
                    return out.pack()
                if out.facts:
                    rows = query(f"MATCH (a:Artwork {{id:{item}}})-[:HAS_HISTORY]->(h:HistoryMention) "
                                 "RETURN count(h)")
                    if rows and rows[0][0]:
                        out.warn("此件另有旧展史著录，可单独查询旧展史线索。")
                    return out.pack()
            legacy(query, out, item, limit, formal_absent=intent == "shows")
    except EvidenceUnavailable as exc:
        refusal = base.Result()
        refusal.warn(str(exc))
        return dict(refusal.pack(), reason=str(exc))
    return out.pack()
