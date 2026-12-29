"""Read-only, source-aligned passage relationships in the independent phase-three graph."""
from collections import defaultdict
from hashlib import sha256
import json
import re

from .phase_engine import HybridEngine
from .hybrid_index import ROOT
from .phase_plan import normalized, is_security_request, preprocess, UNSUPPORTED
from .planner import BLOCK

RELATIONS = {
    "MENTIONS_PERSON": ("Person", "简介提及人物"),
    "MENTIONS_PLACE": ("Place", "简介提及地点"),
    "HAS_CONTEXT": ("Concept", "简介提及文化背景"),
    "MENTIONS_STORY": ("Story", "简介提及故事"),
    "CATALOG_PLACE": ("Place", "馆方文化字段著录地区"),
    "CATALOG_PERIOD": ("Concept", "馆方文化字段著录时期"),
}
TEXT = tuple(RELATIONS)[:4]
CATALOG = tuple(RELATIONS)[4:]
INTENTS = {"text_mentions", "text_reverse", "text_common"}
TYPE_WORDS = (r"人物|人名|哪些人|哪位|哪个人", r"地点|地名|地方|地理",
              r"文化背景|文化语境|文化概念|背景|语境|思想|宗教|习俗", r"故事|典故|传说")
PASSAGE = re.compile(r"简介|馆方说明|馆方文字|文字中|说明中|原文中|文中|描述|解说|趣闻|description|did_you_know|文本|提及|提到|提起", re.I)
META = re.compile(r"馆方分类|馆方编目|编目|文化字段|culture(?:\[|\b)|馆方著录", re.I)
REVERSE = re.compile(r"(?:哪些|哪几|哪一|哪件|哪幅|多少|有什么|还有什么|还有哪些)[件幅个种的]*(?:馆藏|藏品|作品|画作|绘画)|(?:作品|藏品)(?:有|都)?哪些")
COMMON = re.compile(r"共同|共有|都(?:有|提及|提到)|相同|交集")
FOLLOW = re.compile(r"^(?:那|还有|它|他们|她们|它们|其中|这|刚才|这些|其余|其他|对应|来源|依据|证据|原句|原文|能给|给我|请给)|呢[?？]?$")
ORD = re.compile(r"前者|后者|第\s*(10|[1-9一二三四五六七八九十])\s*(?:个|件|幅|条|项)?")
DATA_FIELDS = ("artwork_id", "kind", "key", "name", "zh", "rel", "field", "surface", "quote", "method", "start")


def surface_key(value):
    return normalized(value).casefold()


class PassageEvidence:
    def __init__(self, rows, originals=None, withheld=()):
        self.withheld = frozenset(withheld)
        seen_withheld = set()
        self.rows = set()
        self.names = {}
        self.by_key = defaultdict(set)
        self.aliases = defaultdict(set)
        for row in rows:
            rel, kind, key = row["rel"], row["kind"], row["key"]
            if (rel not in RELATIONS or RELATIONS[rel][0] != kind or type(row["artwork_id"]) is not int
                    or type(row["start"]) is not int or row["start"] < 0 or not key or not row["name"]
                    or not row["surface"] or row["surface"] not in row["quote"]
                    or row["method"] not in ("rule", "deepseek", "both")):
                raise ValueError("第三阶段文本证据记录无效")
            if (rel in CATALOG and not re.fullmatch(r"culture\[\d+\]", row["field"])
                    or rel in TEXT and row["field"] not in ("description", "did_you_know")):
                raise ValueError("文本关系和来源字段不一致")
            if originals is not None:
                original = originals[row["artwork_id"]]
                source = (original["culture"][int(row["field"][8:-1])] if rel in CATALOG
                          else original[row["field"]])
                offset, word = row["start"], row["surface"]
                if not source or source[offset:offset+len(word)] != word or row["quote"] not in source:
                    raise ValueError("文本关系的摘句或字符位置与馆方来源不一致")
            record = tuple(row[k] for k in DATA_FIELDS)
            identity = row["artwork_id"], rel, key
            if identity in self.withheld:
                seen_withheld.add(identity)
                continue
            self.rows.add(record)
            names = (kind, row["name"], row["zh"] or "")
            if self.names.setdefault(key, names) != names:
                raise ValueError("同一文本实体键对应多个名称或类型")
            self.by_key[key].add(row["artwork_id"])
            for word in (row["name"], row["zh"], row["surface"]):
                if word:
                    self.aliases[surface_key(word)].add(key)
        if self.withheld - seen_withheld:
            raise ValueError("隔离清单含证据快照中不存在的关系")
        self.forms = sorted(self.aliases, key=lambda k: (-len(k), k))

    def find(self, question):
        text = surface_key(question)
        spans = []
        for word in self.forms:
            if word not in text:
                continue
            pattern = re.escape(word)
            if word.isascii():
                pattern = r"(?<![a-z0-9])" + pattern + r"(?![a-z0-9])"
            for m in re.finditer(pattern, text):
                if not any(a < m.end() and b > m.start() for a, b, _ in spans):
                    spans.append((*m.span(), self.aliases[word]))
        return sorted({k for _, _, group in spans for k in group})

    def live(self, query, rels, ids, keys, field):
        matches = defaultdict(lambda: defaultdict(list))
        ids = sorted(set(ids))
        if any(type(i) is not int or i <= 0 for i in ids):
            raise ValueError("作品 ID 无效")
        for rel in rels:
            kind = RELATIONS[rel][0]
            for offset in range(0, len(ids), 100):
                chunk = ids[offset:offset+100]
                result = query(f"MATCH (a:Artwork)-[r:{rel}]->(n:Text{kind}) WHERE a.id IN {chunk} "
                               "RETURN a.id,n.id,n.name,n.zh,r")
                for i, key, name, zh, relation in result:
                    # In 4.5 direct edge serialization preserves both reserved names and nested quotes.
                    edge = json.loads(relation) if isinstance(relation, str) else relation
                    props = edge["properties"]
                    origin, surface, quote, method, start = (props[k] for k in ("field","surface","quote","method","start"))
                    if (i, rel, key) in self.withheld:
                        continue
                    if (keys and key not in keys) or (field and origin != field):
                        continue
                    raw = (i, kind, key, name, zh or "", rel, origin, surface, quote, method, start)
                    if i not in chunk or raw not in self.rows:
                        raise ValueError("图库文本边与已核验的原句快照不一致")
                    matches[rel,key][i].append(dict(zip(DATA_FIELDS, raw)))
        return matches


def desired_relations(question, metadata):
    if metadata:
        out = []
        if re.search("地区|区域|地点|地名|产地|地域|地理", question):
            out.append("CATALOG_PLACE")
        if re.search("朝代|时期|时代|时间|年代|断代", question):
            out.append("CATALOG_PERIOD")
        return out or list(CATALOG)
    return [rel for rel, pattern in zip(TEXT, TYPE_WORDS) if re.search(pattern, question)] or list(TEXT)


def ordinal(token, size):
    if token[0] in ("前者", "后者"):
        return (0 if token[0] == "前者" else 1) if size == 2 else -1
    s = token[1]
    return int(s)-1 if s.isdigit() else "一二三四五六七八九十".index(s)


def bare_choice(question):
    return bool(re.fullmatch(r"(?:我选|选择|选|就|用|馆藏号|是|\s)*(?:第\s*(?:10|[一二三四五六七八九十1-9])\s*[个件幅条项]?|前者|后者|\d{4}\.[a-z0-9.]+)[。?!\s]*",
                             question, re.I))


def art_groups(question, catalog):
    hits = catalog.find(question)
    groups = []
    explicit = {catalog.accessions.get(word.casefold()) for word, _ in hits}
    explicit.discard(None)
    for word, keys in hits:
        arts = [k for k in keys if k.startswith("Artwork:")]
        if arts:
            narrowed = [k for k in arts if k in explicit]
            group = narrowed or arts
            if group not in [old for _, old in groups]:
                groups.append((word, group))
    return hits, groups


def passage_plan(question, prev, cat, evidence):
    q = normalized(question)
    pending = prev.get("passage_pending", {})
    if pending and bare_choice(q):
        marker = ORD.search(q)
        choices = prev.get("choices", [])
        selected = None
        if marker:
            pos = ordinal(marker, len(choices))
            if 0 <= pos < len(choices):
                selected = choices[pos]
        else:
            hit = [k for _, keys in cat.find(q) for k in keys if k.startswith("Artwork:")]
            if len(hit) == 1:
                selected = cat.items[hit[0]]["id"]
        if selected not in choices:
            keep = [cat.items["Artwork:"+str(i)] for i in choices]
            return dict(pending["plan"], status="clarify", reason="请从上轮列出的候选中选择具体馆藏号。",
                        candidates=keep, passage_pending=pending)
        q = pending["question"].replace(pending["term"], cat.items["Artwork:"+str(selected)]["accession_number"], 1)
    prior = prev.get("passage") or {}
    meta = bool(META.search(q))
    typed = any(re.search(pattern, q) for pattern in TYPE_WORDS)
    passage = bool(PASSAGE.search(q))
    if not (passage or meta or (typed and COMMON.search(q)) or (
            prior and FOLLOW.search(q) and (typed or re.search("原句|证据|依据|来源|哪些作品", q)))):
        return None
    # Pure curatorial attribution, legacy exhibitions and provenance stay with their existing templates.
    if not meta and not typed and not re.search(r"提[及到起]|人物|故事|典故", q) and re.search(r"署名|作者|创作者|旧展史|流传", q):
        return None
    if meta and not typed and not re.search("地区|时期|朝代|时代|地域|产地|culture|文化字段", q, re.I):
        return None
    reverse = bool(REVERSE.search(q))
    common = bool(COMMON.search(q)) and not reverse
    intent = "text_reverse" if reverse else "text_common" if common else "text_mentions"
    field = "did_you_know" if re.search("趣闻|did_you_know", q, re.I) else "description" if re.search(r"\bdescription\b|仅(?:看|查)?简介正文", q, re.I) else ""
    rels = desired_relations(q, meta)
    seed = dict(intent=intent, ids=[], planner="rule", status="answered", limit=10, category=None,
                mentions=[], context_used=False, relations=rels, field=field, text_keys=[])
    cap = re.search(r"(?:前|列出|给出|推荐)\s*(10|[1-9一二两三四五六七八九十])\s*[个件位项条幅]", q)
    if cap:
        val = cap[1].replace("两","二")
        seed["limit"] = int(val) if val.isdigit() else "一二三四五六七八九十".index(val)+1

    def stop(message, status="clarify", **extra):
        return dict(seed, status=status, reason=message, **extra)

    # A follow-up asking for proof reuses the previous query's filters and endpoints.
    if prior and not reverse and not typed and not meta and re.search("原句|证据|依据|出处|来源", q) and not cat.find(q):
        return dict(seed, intent=prior["intent"], ids=prior["ids"], text_keys=prior["text_keys"],
            relations=prior["relations"], field=prior["field"], context_used=True)

    seek = q if reverse else re.sub(r"《[^》]*》", "", q)
    entity_keys = evidence.find(seek)
    if reverse:
        if not entity_keys and prior and re.search(r"它|他|她|该|这|其", q):
            entity_keys = prior.get("returned_keys", [])
        if not entity_keys:
            return stop("请给出简介中提及的人物、地点、概念或故事名称。", "refused")
        entity_keys = [k for k in entity_keys if any(RELATIONS[r][0] == evidence.names[k][0] for r in rels)]
        if not entity_keys:
            return stop("给定名称与所问的条目类型不匹配，未取得可引用的记录。", "refused")
        if len(entity_keys) > 1:
            options = "、".join((evidence.names[k][2] or evidence.names[k][1])+"（"+evidence.names[k][0]+"）" for k in entity_keys[:8])
            return stop("匹配到多个文本条目，请分别指定一个名称或类型。候选有"+options+"。")
        return dict(seed, text_keys=entity_keys)
    hits, groups = art_groups(q, cat)
    if any(not keys for _, keys in hits):
        return stop("没有匹配到给定作品题名或编号，请核对后再查。", "refused", unknown_entity=True)
    ids = []
    for term, group in groups:
        if len(group) > 1:
            choices = [cat.items[k] for k in group[:10]]
            p = stop("作品有多条同名记录，请按馆藏号或候选序号选择。", candidates=choices)
            p["passage_pending"] = dict(plan=dict(seed), question=q, term=term)
            return p
        ids.append(cat.items[group[0]]["id"])
    previous = prev.get("reference_ids") or prev.get("focus") or prev.get("art") or []
    marker = ORD.search(q)
    if not ids and marker and previous:
        position = ordinal(marker, len(previous))
        if not 0 <= position < len(previous):
            return stop("请核对上轮候选序号后再查。")
        ids = [previous[position]]
        seed["context_used"] = True
    if common and len(ids) == 1 and re.search("它|前者|后者|刚才|上件|这件", q):
        others = [i for i in (prev.get("art") or []) if i not in ids]
        if len(others) == 1:
            ids = others + ids
            seed["context_used"] = True
    if not ids:
        ids = previous if common else (prev.get("art") or previous)
        seed["context_used"] = bool(ids)
    ids = list(dict.fromkeys(ids))
    if len(ids) != (2 if common else 1):
        return stop("请指明两件不同作品的题名或馆藏号。" if common else "请指明要核查的那件作品的题名或馆藏号。")
    # In an unquoted full artwork title an extracted entity may be part of the title.
    # Only narrow positive/negative existence questions if the user explicitly asks about a target.
    if re.search("是否提[到及]|有没有提[到及]", seek):
        if not entity_keys:
            return stop("未能确认所指的文本条目。请提供人物、地点、概念或故事的完整名称。", "refused")
        seed["text_keys"] = entity_keys
    return dict(seed, ids=ids)


def _source(art, evidence):
    return dict(id=art["id"], title=art["title"], url=art["url"], field=evidence["field"],
                excerpt=evidence["quote"], surface=evidence["surface"], start=evidence["start"])


def passage_lookup(query, plan, store, catalog):
    intent, ids, filters = plan["intent"], plan["ids"], plan["text_keys"]
    pool = store.by_key[filters[0]] if intent == "text_reverse" else ids
    found = store.live(query, plan["relations"], pool, filters, plan["field"])
    items = []
    for (rel, key), per_art in found.items():
        if intent == "text_common" and any(i not in per_art for i in ids):
            continue
        first = lambda rows: min(rows, key=lambda r: (r["field"] != "description", r["field"], r["start"], r["quote"]))
        if intent == "text_reverse":
            items.extend((rel, key, [first(rows)]) for rows in per_art.values())
        else:
            items.append((rel, key, [first(per_art[i]) for i in ids]))
    def artwork(i):
        return catalog.items["Artwork:"+str(i)]
    if intent == "text_reverse":
        items.sort(key=lambda x: (artwork(x[2][0]["artwork_id"])["accession_number"], x[0]))
    else:
        items.sort(key=lambda x: (x[2][0]["field"] != "description", x[2][0]["start"], x[1]))
        # Within the limit show representatives of each requested relation type.
        by_relation = [[x for x in items if x[0] == rel] for rel in plan["relations"]]
        items = [group[n] for n in range(max(map(len, by_relation), default=0)) for group in by_relation if n < len(group)]
    pack = dict(facts=[], graph=dict(nodes=[], edges=[]), focus=[], warnings=[], returned_keys=[])
    if not items:
        pack["reason"] = "在已抽取并核验的字段中未找到符合条件的文字关系；无法据此判断原文之外的事实。"
        return pack
    nodes, edges = {}, {}
    total = len(items)
    for rel, key, rows in items[:plan["limit"]]:
        kind, name, zh = store.names[key]
        node_id = "Text"+kind+":"+key
        display = zh or name
        nodes[node_id] = dict(id=node_id, label="Text"+kind, name=display, original_name=name)
        snippets, sources = [], []
        for r in rows:
            i = r["artwork_id"]
            art = artwork(i)
            root = "Artwork:"+str(i)
            nodes[root] = dict(id=root, label="Artwork", name=art["title"], url=art["url"], accession_number=art["accession_number"])
            edges[root, rel, node_id] = dict(source=root, target=node_id, label=rel, **{
                k:r[k] for k in ("field", "surface", "quote", "method", "start")})
            sources.append(_source(art,r))
            snippets.append(f"《{art['title']}》（{art['accession_number']}）的 {r['field']} 第 {r['start']+1} 个字符处出现“{r['surface']}”。原句片段 “{r['quote']}”")
            if i not in pack["focus"]:
                pack["focus"].append(i)
        pack["returned_keys"].append(key)
        framing = "两件作品的共同条目" if intent == "text_common" else RELATIONS[rel][1]
        fact_text = f"{framing}为{display}（{name}）。" + "；".join(snippets)+"。"
        if not pack["facts"] and len(items) > plan["limit"]:
            fact_text += f" 共匹配 {total} 项，列出前 {plan['limit']} 项。"
        pack["facts"].append(dict(text=fact_text, sources=sources,
            data=dict(evidence_kind="passage_relationship", relation=rel, kind=kind, key=key, name=name, zh=zh,
                      excerpt=rows[0]["quote"], evidence=rows, total=total)))
    pack["graph"] = dict(nodes=list(nodes.values()), edges=list(edges.values()))
    pack["warnings"] = ["简介关系说明馆方文字提到了相应条目。创作者署名、作品创作地点与年代须分别查询编目证据。"] if any(r in TEXT for r in plan["relations"]) else ["地区和时期来自馆方文化分类字段。"]
    pack["retrieval"] = dict(mode="graph", method="TuGraph 文本关系与逐条来源对齐", query=plan["original"],
        channels=dict(graph=len(pack["facts"]),bm25=0,vector=0), candidates=[], filters=plan["relations"],
        notes=pack["warnings"], total=total)
    return pack


def publication_files(directory):
    publication = json.loads((directory/"publication.json").read_bytes())
    facts = (directory/"facts.jsonl").read_bytes()
    withheld = (directory/"withheld.json").read_bytes()
    for data, field in ((facts,"facts_sha256"),(withheld,"withheld_sha256")):
        if not isinstance(publication, dict) or sha256(data).hexdigest() != publication.get(field):
            raise ValueError("第三阶段发布清单指纹不符：" + field)
    return facts, withheld, publication


class PassageEngine(HybridEngine):
    phase3 = True

    def verify_database(self, baseline):
        spec = json.loads((ROOT/"data/knowledge"/"TuGraph.json").read_text(encoding="utf-8"))
        if self.db.graph != spec["database"] or self.db.graph != "cma_catalogue" or self.db.totals() != [spec["nodes"],spec["relations"]]:
            raise ValueError("第三阶段图规模或图名称不一致")
        self.phase3_spec = spec

    def __init__(self, database, flash):
        super().__init__(database, flash)
        directory = ROOT/"data/knowledge"/"records"
        fact_bytes, withheld_bytes, publication = publication_files(directory)
        checksum = publication["facts_sha256"]
        if self.phase3_spec.get("facts_sha256") and self.phase3_spec["facts_sha256"] != checksum:
            raise ValueError("第三阶段图库与发布清单的文本证据指纹不符")
        decisions = json.loads(withheld_bytes)
        if not isinstance(decisions, list):
            raise ValueError("第三阶段隔离清单必须为数组")
        withheld = set()
        for row in decisions:
            if (not isinstance(row, dict) or type(row.get("artwork_id")) is not int
                    or row.get("rel") not in RELATIONS or not isinstance(row.get("key"), str)
                    or not row["key"] or not isinstance(row.get("reason"), str) or not row["reason"].strip()):
                raise ValueError("第三阶段隔离决定记录无效")
            withheld.add((row["artwork_id"], row["rel"], row["key"]))
        with (ROOT/"data/curation"/"records"/"evidence.jsonl").open(encoding="utf-8") as file:
            originals = {r["id"]:{k:r.get(k) for k in ("description","did_you_know","culture")} for r in map(json.loads,file)}
        self.passages = PassageEvidence(map(json.loads, fact_bytes.splitlines()), originals, withheld)
        for key, (kind, name, zh) in self.passages.names.items():
            label = "Text"+kind
            node = label+":"+key
            self.catalog.items[node] = dict(id=key,title=zh or name,label=label,accession_number="",url="")
        for word, keys in self.passages.aliases.items():
            aliases = self.catalog.aliases[word]
            for key in sorted(keys):
                node = "Text"+self.passages.names[key][0]+":"+key
                if node not in aliases:
                    aliases.append(node)
        self.info.update(phase=3, passage_edges=len(self.passages.rows), text_entities=len(self.passages.names),facts_sha256=checksum,
                         withheld_count=len(withheld),withheld_sha256=publication["withheld_sha256"])

    def plan(self, question, prev, calls, warnings):
        q, warning = preprocess(question)
        if not (is_security_request(question) or UNSUPPORTED.search(q) or BLOCK.search(q)):
            result = passage_plan(q, prev, self.catalog, self.passages)
            if result:
                if warning:
                    warnings.append(warning)
                return dict(result, enhanced=True, original=q)
        return super().plan(question, prev, calls, warnings)

    def lookup(self, query, plan, calls):
        if plan["intent"] in INTENTS:
            return passage_lookup(query, plan, self.passages, self.catalog)
        return super().lookup(query, plan, calls)

    def decorate(self, prev, context, plan, status, pack):
        context, extra = super().decorate(prev, context, plan, status, pack)
        if plan["intent"] in INTENTS and status == "answered":
            context["passage"] = {k:plan[k] for k in ("intent","ids","text_keys","relations","field")}
            context["passage"]["returned_keys"] = list(dict.fromkeys(pack["returned_keys"]))
            if plan["intent"] == "text_reverse":
                context["art"] = pack["focus"]
                context["reference_ids"] = pack["focus"]
        if status == "clarify" and plan.get("passage_pending"):
            context["passage_pending"] = plan["passage_pending"]
        if (status == "refused" and plan.get("unknown_entity")) or (status == "clarify" and not plan.get("passage_pending")):
            context.pop("passage_pending", None)
            context.pop("passage", None)
        return context, extra
