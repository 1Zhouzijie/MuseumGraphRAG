"""Read-only Chinese Art graph exploration. All Cypher is assembled from fixed templates."""
import json
import re
import unicodedata


LABELS = {"Artwork", "Creator", "Exhibition", "ObjectType", "Technique", "Collection",
          "TitleAlias", "HistoryMention", "VenueName"}
TEXT_LABELS = {"TextPerson", "TextPlace", "TextConcept", "TextStory"}
NUMERIC_IDS = {"Artwork", "Creator", "Exhibition"}
PRIORITY = {"CREDITS_CREATOR": 0, "EXHIBITED_IN": 1, "PART_OF": 2, "HAS_TYPE": 3,
            "USES_TECHNIQUE": 4, "IN_COLLECTION": 5,"HAS_ALIAS":6,"HAS_HISTORY":7,"NAMES_VENUE":8, "MENTIONS_PERSON":3, "MENTIONS_PLACE":4,
            "HAS_CONTEXT":5, "MENTIONS_STORY":3, "CATALOG_PLACE":6, "CATALOG_PERIOD":6}
PAGE_SIZE = 10
OVERVIEW = (
    "MATCH p=(a:Artwork)-[r]->(v) WHERE a.id IN [149146,130130,135964,149791] "
    "AND (type(r) IN ['CREDITS_CREATOR','HAS_TYPE'] OR "
    "(type(r)='EXHIBITED_IN' AND toString(v.id) IN ['310119','395234'])) RETURN p"
)
DETAIL_KEYS = {
    "zh": "中文译名", "id": "节点标识", "accession_number": "馆藏号", "title": "馆方英文题名",
    "title_original": "原语言题名", "title_simplified": "简体题名", "record_type": "编目粒度",
    "cover_accession_number": "整件馆藏号", "creation_date": "馆方创作年代",
    "year_start": "创作起年", "year_end": "创作止年", "culture": "文化与时代",
    "measurements": "尺寸", "tombstone": "馆方编目摘要", "description": "馆方说明",
    "period_review": "需复核断代字段", "url": "馆方藏品链接", "updated_at": "馆方更新时间",
    "name": "馆方名称", "name_original": "原语言姓名", "name_simplified": "简体姓名",
    "birth_year": "馆方出生年字段", "death_year": "馆方逝世年字段",
    "opening_date": "馆方展览日期字段", "name_zh": "中文类型名",
    "tags":"技法检索标签","text":"旧展史原文","year":"正文年","year_basis":"原文日期片段",
    "venue":"场馆名称","date_value":"来源日期","date_conflict":"日期差异",
    "tour_risk":"巡展风险","status":"规则初筛","reason":"规则说明",
}


def normalize(text):
    return unicodedata.normalize("NFKC", text).strip().casefold()


def catalog_search(catalog, term):
    term = normalize(term)
    ranks = {}

    def record(form, keys):
        text = normalize(str(form))
        if term not in text:
            return
        rank = 0 if text == term else (1 if text.startswith(term) else 2)
        for key in keys:
            ranks[key] = min(rank, ranks.get(key, 3))

    for alias, keys in catalog.aliases.items():
        record(alias, keys)
    for key, item in catalog.items.items():
        record(item["id"], (key,))
        if term == normalize(key):
            ranks[key] = 0
        if item.get("accession_number"):
            record(item["accession_number"], (key,))

    keys = sorted(ranks, key=lambda k: (ranks[k], normalize(catalog.items[k]["title"]), k))
    results = []
    for key in keys[:12]:
        item = catalog.items[key]
        node = dict(id=key, label=item["label"], name=item["title"])
        if item["label"] == "Artwork":
            node.update(accession_number=item["accession_number"], url=item["url"])
        results.append(node)
    return dict(results=results, total=len(keys))


def unpack(cell):
    # The 4.5 REST endpoint encodes graph objects as JSON inside a row cell.
    return json.loads(cell) if isinstance(cell, str) else cell


def node_view(raw):
    kind, props = raw["label"], raw["properties"]
    name = (props.get("title_simplified") or props.get("name_simplified") or
            props.get("name_zh") or props.get("zh") or props.get("title_original") or props.get("name_original") or
            props.get("title") or props.get("name") or (props.get("text") or "")[:45] or str(props["id"]))
    node = dict(id=f"{kind}:{props['id']}", label=kind, name=name)
    if kind == "Artwork":
        node.update(accession_number=props["accession_number"], url=props["url"])
    return node


def one_hop(cell):
    left, relation, right = unpack(cell)
    a, b = node_view(left), node_view(right)
    # The path may have been traversed backwards. Native src/dst are authoritative.
    start, end = (a, b) if relation["src"] == left["identity"] else (b, a)
    properties = relation["properties"]
    edge = dict(source=start["id"], target=end["id"], label=relation["label"], **properties)
    edge["field"] = properties.get("source_path") or properties.get("field", "")
    return a, b, edge, right["identity"]


def graph_from_cells(cells, center=None):
    nodes = {center["id"]: center} if center else {}
    edges = []
    for cell in cells:
        a, b, edge, _ = one_hop(cell)
        nodes[a["id"]], nodes[b["id"]] = a, b
        edges.append(edge)
    return dict(nodes=list(nodes.values()), edges=edges)


def center_record(query, identifier, labels=LABELS):
    label, separator, key = identifier.partition(":")
    if not separator or label not in labels or not key or len(key) > 512 or key != key.strip():
        raise ValueError("无效的节点标识")
    if label in NUMERIC_IDS:
        if not re.fullmatch(r"[1-9][0-9]{0,18}", key) or int(key) > 2**63 - 1:
            raise ValueError("无效的馆方数字 ID")
        rows = query(f"MATCH (n:{label} {{id:{int(key)}}}) RETURN n")
    else:
        # Technique names can contain quotes, semicolons and non-ASCII text.
        # Resolve the original string outside Cypher and pass only a numeric graph ID.
        known = query(f"MATCH (n:{label}) RETURN n.id,id(n)")
        internal_id = next((vid for value, vid in known if value == key), None)
        if internal_id is None:
            raise ValueError("图中没有该节点")
        rows = query(f"MATCH (n:{label}) WHERE id(n)={int(internal_id)} RETURN n")
    if not rows:
        raise ValueError("图中没有该节点")
    return unpack(rows[0][0])


def expand(query, identifier, offset, labels=LABELS, passages=None):
    if passages:
        kind, _, key = identifier.partition(":")
        if kind in TEXT_LABELS and (key not in passages.names or "Text"+passages.names[key][0] != kind):
            raise ValueError("没有可公开展示的文本节点")
    raw = center_record(query, identifier, labels)
    center = node_view(raw)
    internal_id = int(raw["identity"])
    label = raw["label"]
    match = f"MATCH p=(n:{label})-[r]-(v) WHERE id(n)={internal_id} "
    # Load only compact edge keys for ranking, even when a category has hundreds
    # of neighbours. Detailed artwork metadata is fetched only for this page.
    if passages and passages.withheld and (label == "Artwork" or label in TEXT_LABELS):
        keys = []
        for rel, vid, other in query(match + "RETURN type(r),id(v),v.id"):
            identifier = (raw["properties"]["id"], rel, other) if label == "Artwork" else (other, rel, raw["properties"]["id"])
            if identifier not in passages.withheld:
                keys.append([rel, vid])
    else:
        keys = query(match + "RETURN type(r),id(v)")
    keys.sort(key=lambda row: (PRIORITY[row[0]], row[1]))
    page = keys[offset:offset + PAGE_SIZE]
    cells = []
    if page:
        neighbour_ids = sorted({int(vid) for _, vid in page})
        paths = query(match + f"AND id(v) IN {neighbour_ids} RETURN p")
        indexed = {}
        for (cell,) in paths:
            _, _, edge, neighbour = one_hop(cell)
            indexed[edge["label"], neighbour] = cell
        cells = [indexed[rel, vid] for rel, vid in page if (rel, vid) in indexed]
    graph = graph_from_cells(cells, center)
    detail = {name: raw["properties"][key] for key, name in DETAIL_KEYS.items()
              if key in raw["properties"] and raw["properties"][key] is not None}
    graph.update(detail=detail, total=len(keys), offset=offset,
                 next=offset + PAGE_SIZE if offset + PAGE_SIZE < len(keys) else None)
    return graph


def explore(engine, params):
    if not isinstance(params, dict) or any(
        not isinstance(k, str) or not isinstance(v, str) or any(unicodedata.category(c) == "Cc" for c in v)
        for k, v in params.items()
    ):
        raise ValueError("请求参数必须是单值文本")
    if not params:
        return graph_from_cells(row[0] for row in engine.db.query(OVERVIEW))
    if set(params) == {"q"}:
        term = params["q"].strip()
        if not term or len(term) > 256:
            raise ValueError("检索词须为 1 至 256 个字符")
        return catalog_search(engine.catalog, term)
    if set(params) not in ({"node"}, {"node", "offset"}):
        raise ValueError("请单独使用 q，或使用 node 与可选的 offset")
    offset = params.get("offset", "0")
    if not re.fullmatch(r"0|[1-9][0-9]{0,8}", offset):
        raise ValueError("offset 须为非负整数")
    labels = LABELS | TEXT_LABELS if getattr(engine, "phase3", False) else LABELS
    return expand(engine.db.query, params["node"], int(offset), labels, getattr(engine, "passages", None))
