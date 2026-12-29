"""Read-only, typed Cypher templates for the CMA TuGraph catalogue (Python 3.9)."""

from collections import defaultdict
import re


# TuGraph 4.5 REST may parse a numeric-looking string as a number. The prefix
# keeps the exact accession number, including a final zero, across the wire.
def art_fields(var):
    return (f"{var}.id, {var}.title_simplified, {var}.title, "
            f"'CMA ' + {var}.accession_number, {var}.url")


def artwork(row):
    key, chinese, english, accession, url = row
    return dict(id=key, title=chinese or english, title_english=english,
                accession=accession[4:], url=url)


def source(art, path):
    return dict(id=art["id"], title=art["title"], url=art["url"], field=path)


def caption(art):
    return f"《{art['title']}》（{art['accession']}）"


class Result:
    def __init__(self):
        self.facts = []
        self.nodes = {}
        self.edges = {}
        self.focus = []
        self.warnings = []

    def node(self, kind, key, name):
        uid = f"{kind}:{key}"
        self.nodes[uid] = dict(id=uid, label=kind, name=name)
        return uid

    def art(self, record):
        return self.node("Artwork", record["id"], record["title"])

    def edge(self, start, label, end):
        self.edges[start, label, end] = dict(source=start, label=label, target=end)

    def fact(self, text, sources, **data):
        self.facts.append(dict(text=text, sources=sources, data=data))

    def warn(self, text):
        if text not in self.warnings:
            self.warnings.append(text)

    def pack(self):
        return dict(facts=self.facts, focus=list(dict.fromkeys(self.focus)),
                    warnings=self.warnings,
                    graph=dict(nodes=list(self.nodes.values()), edges=list(self.edges.values())))


CATEGORIES = ("兵器与甲胄", "装订成册作品", "书法", "陶瓷", "钱币", "素描与绘图", "珐琅",
              "家具与木作", "玻璃器", "雕刻工艺", "象牙制品", "玉器", "珠宝首饰", "漆器",
              "金属工艺", "杂项", "乐器", "绘画", "版画", "雕塑", "银器", "石器", "器皿", "木器")
ROLE = {"artist": "艺术家", "painter": "画家", "printed by": "印制者", "publisher": "出版者",
        "calligrapher": "书法家", "inscription by": "题字者", "photographer": "摄影师"}
QUALIFIER = {"attributed to": "传为", "possibly by": "可能出自", "copy after": "临仿",
             "after": "仿", "follower of": "追随者所作，所追随者为", "imitator of": "仿其创作",
             "style of": "风格仿自", "tradition of": "承袭其传统", "after a work attributed to": "仿某件传为其所作的作品",
             "workshop of": "出自其工作坊", "assisted by": "协助者", "associated with": "相关人物", "and": "以及"}
COMMON_NOTE = "共展表示作品出现在同一展览著录中。具体场馆、展厅或同日陈列需要另查作品的参展记录。"
REVISED_DATING = re.compile(
    r"previously dated to the (\w+) (?:dynasty|period)\b[^.]*?new scholarship dates "
    r"[^.]*? to the (\w+) (?:dynasty|period)\b", re.IGNORECASE)
DYNASTIES = {"yuan": "元代", "ming": "明代", "qing": "清代", "song": "宋代",
             "tang": "唐代", "han": "汉代", "jin": "晋代", "sui": "隋代"}


def credit_text(name, role, qualifier):
    identity = ROLE.get(role, role or "角色未注明")
    if qualifier:
        return f"{name}（{identity}，馆方限定“{QUALIFIER.get(qualifier, qualifier)}”／{qualifier}）"
    return f"{name}（{identity}）"


def detail(q, out, item):
    rows = q(f"MATCH (a:Artwork {{id:{item}}})-[h:HAS_TYPE]->(t:ObjectType), "
             f"(a)-[u:USES_TECHNIQUE]->(m:Technique) RETURN {art_fields('a')}, "
             "a.creation_date, a.year_start, a.year_end, t.id, t.name_zh, m.id, m.name, "
             "h.source_path, u.source_path, a.title_original")
    for row in rows:
        a = artwork(row[:5])
        date, start, end, tid, typ, mid, medium, type_path, medium_path, original = row[5:]
        root = out.art(a)
        out.edge(root, "HAS_TYPE", out.node("ObjectType", tid, typ))
        out.edge(root, "USES_TECHNIQUE", out.node("Technique", mid, medium))
        original_text = f"原文题名为《{original}》" if original else "馆方未列原文题名"
        out.fact(f"{caption(a)}的馆方 ID 为 {a['id']}，馆藏号为 {a['accession']}。"
                 f"{original_text}，英文题名为《{a['title_english']}》。"
                 f"创作年代为 {date}，类型为{typ}，馆方所记材质与技法为 {medium}。",
                 [source(a, f"id, title, title_in_original_language, accession_number, creation_date, {type_path}, {medium_path}")],
                 artwork=a, title_original=original, title_english=a['title_english'],
                 date=date, year_start=start, year_end=end,
                 object_type=typ, technique=medium)
        out.focus.append(a["id"])


def period(q, out, item):
    rows = q(f"MATCH (a:Artwork {{id:{item}}})-[r:IN_COLLECTION]->(g:Collection) "
             f"RETURN {art_fields('a')}, a.culture,a.creation_date,a.period_review,"
             "a.description,g.id,g.name,r.source_path")
    for row in rows:
        a = artwork(row[:5])
        culture, date, review, description, gid, group, path = row[5:]
        out.edge(out.art(a), "IN_COLLECTION", out.node("Collection", gid, group))
        text = f"{caption(a)}的馆方年代为 {date}，文化与时代字段为 {culture or '未列出'}，编目分类为 {group}。"
        revised = REVISED_DATING.search(description or "")
        if review or revised:
            out.warn("此件藏品的编目分类与馆方当前断代需要区分，请核对馆方释文。")
        if revised:
            previous, current = [DYNASTIES.get(term.lower(), term) for term in revised.groups()]
            if current == "清代" and "qianlong" in (culture or "").lower():
                current += "乾隆时期"
            text += f"馆方释文说明这件作品曾定为{previous}，新研究将其改定为{current}。"
        out.fact(text, [source(a, f"culture, creation_date, description, {path}")],
                 artwork=a, culture=culture, date=date, collection=group, period_review=review,
                 description=description)
        out.focus.append(item)


def credits(q, out, item, intent, limit):
    pattern = (f"(a:Artwork {{id:{item}}})-[r:CREDITS_CREATOR]->(c:Creator)"
               if intent == "credits" else
               f"(a:Artwork)-[r:CREDITS_CREATOR]->(c:Creator {{id:{item}}})")
    rows = q(f"MATCH {pattern} RETURN {art_fields('a')},c.id,c.name_simplified,c.name,"
             "r.role,r.qualifier,r.source_path,r.extent ORDER BY a.accession_number,c.id")
    for row in rows[:limit]:
        a = artwork(row[:5])
        cid, zh, en, role, qualifier, path, extent = row[5:]
        name = zh or en
        out.edge(out.art(a), "CREDITS_CREATOR", out.node("Creator", cid, name))
        if qualifier:
            out.warn(f"{caption(a)}的署名有馆方限定“{qualifier}”。")
        total_text = f"在本次中国艺术部数据中，共有 {len(rows)} 条藏品编目记录署有{name}。" if intent == "creator_works" else ""
        out.fact(total_text + f"{caption(a)}的馆方署名为{credit_text(name, role, qualifier)}。",
                 [source(a, path)], artwork=a, creator_id=cid, creator=name, role=role,
                 qualifier=qualifier, extent=extent, source_path=path,
                 matching_records=len(rows), total=len(rows))
        out.focus.append(a["id"])


def shows(q, out, item, limit):
    rows = q(f"MATCH (a:Artwork {{id:{item}}})-[r:EXHIBITED_IN]->(e:Exhibition) "
             f"RETURN {art_fields('a')},e.id,e.title,e.opening_date,r.source_path,r.description "
             "ORDER BY e.opening_date,e.id")
    credits = q(f"MATCH (a:Artwork {{id:{item}}})-[r:CREDITS_CREATOR]->(c:Creator) "
                "RETURN c.name,c.name_simplified,c.id,r.source_path,r.qualifier") if rows else []
    for row in rows[:limit]:
        a = artwork(row[:5])
        eid, title, opened, path, desc = row[5:]
        out.edge(out.art(a), "EXHIBITED_IN", out.node("Exhibition", eid, title))
        names, sources = [], [source(a, path)]
        for en,zh,cid,src,qualifier in credits:
            if en and len(en)>=4 and en.casefold() in title.casefold():
                names.append(f"展名中含该作署名者{zh or en}的英文名 {en}。")
                sources.append(source(a,src))
                out.edge(out.art(a),"CREDITS_CREATOR",out.node("Creator",cid,zh or en))
        out.fact(f"{caption(a)}共有 {len(rows)} 条结构化参展记录，其中包括《{title}》"
                 f"（展览 {eid}，馆方日期字段 {opened}）。" + "".join(names), sources,
                 artwork=a, exhibition_id=eid, exhibition=title, opening_date=opened,
                 description=desc, total=len(rows))
        out.focus.append(item)


def statistics(q, out, item, limit):
    prefix = (f"(e:Exhibition {{id:{item}}})<-[:EXHIBITED_IN]-" if item is not None else "")
    match = f"MATCH {prefix}(a:Artwork {{record_type:'object'}})-[:HAS_TYPE]->(t:ObjectType) "
    extra = ", e.title" if item is not None else ""
    rows = q(match + "RETURN t.id,t.name_zh AS category,count(DISTINCT a.id) AS amount,"
             f"min(a.id) AS witness{extra} ORDER BY amount DESC,category LIMIT {limit}")
    if not rows:
        return
    category_count, total_objects = q(match + "RETURN count(DISTINCT t.id),count(DISTINCT a.id)")[0]
    witnesses = [int(row[3]) for row in rows]
    witness_field = ", r.source_path" if item is not None else ""
    witness_match = (f"(e:Exhibition {{id:{item}}})<-[r:EXHIBITED_IN]-" if item is not None else "")
    evidence = q(f"MATCH {witness_match}(a:Artwork) WHERE a.id IN {witnesses} "
                 f"RETURN {art_fields('a')}{witness_field}")
    examples = {r[0]: (artwork(r[:5]), r[5:]) for r in evidence}
    for rank, row in enumerate(rows, 1):
        tid, category, amount, witness = row[:4]
        node = out.node("ObjectType", tid, category)
        a, paths = examples[witness]
        out.edge(out.art(a), "HAS_TYPE", node)
        if item is not None:
            out.edge(out.art(a), "EXHIBITED_IN", out.node("Exhibition", item, row[4]))
        scope = f"本次中国艺术部快照中，《{row[4]}》（展览 {item}）的参展" if item is not None else "中国艺术部的"
        out.fact(f"{scope}独立藏品共 {total_objects} 件，分属 {category_count} 类。"
                 f"其中{category}有 {amount} 件，按数量排序列第 {rank} 位。",
                 [source(a, ", ".join(["record_type", "type"] + paths))],
                 category=category, count=amount, rank=rank, exhibition_id=item,
                 total=total_objects, category_count=category_count,
                 example_id=witness, scope="record_type=object; count(distinct artwork.id)")


def by_category(q, out, category, limit):
    # Only a catalogue-owned constant can enter the template.
    safe_name = next((name for name in CATEGORIES if category == name), None)
    if safe_name is None:
        return
    match = (f"MATCH (a:Artwork {{record_type:'object'}})-[r:HAS_TYPE]->"
             f"(t:ObjectType {{name_zh:'{safe_name}'}}) ")
    total = q(match + "RETURN count(DISTINCT a.id)")[0][0]
    rows = q(match + f"RETURN {art_fields('a')},t.id,r.source_path ORDER BY a.accession_number LIMIT {limit}")
    for rank,row in enumerate(rows,1):
        a = artwork(row[:5])
        out.edge(out.art(a), "HAS_TYPE", out.node("ObjectType", row[5], safe_name))
        out.fact(f"中国艺术部共有 {total} 件{safe_name}类独立藏品，按馆藏号升序，{caption(a)}列第 {rank} 位。",
                 [source(a, f"record_type, {row[6]}")], artwork=a, category=safe_name, total=total)
        out.focus.append(a["id"])


def common(q, out, first, second, intent, limit):
    exhibition = intent == "common_shows"
    relation, kind = ("EXHIBITED_IN", "Exhibition") if exhibition else ("CREDITS_CREATOR", "Creator")
    fields = ("v.title,v.opening_date,r.description,s.description" if exhibition else
              "v.name_simplified,v.name,r.role,r.qualifier,s.role,s.qualifier")
    rows = q(f"MATCH (a:Artwork {{id:{first}}})-[r:{relation}]->(v:{kind})"
             f"<-[s:{relation}]-(b:Artwork {{id:{second}}}) RETURN {art_fields('a')},"
             f"{art_fields('b')},v.id,r.source_path,s.source_path,{fields} ORDER BY v.id")
    for row in rows[:limit]:
        a, b = artwork(row[:5]), artwork(row[5:10])
        vid, path1, path2 = row[10:13]
        if exhibition:
            name, opened, desc_a, desc_b = row[13:]
            text = f"{caption(a)}和{caption(b)}共同参加《{name}》（展览 {vid}，馆方日期字段 {opened}）。"
            data = dict(exhibition_id=vid, exhibition=name, opening_date=opened,
                        descriptions=[desc_a, desc_b])
            out.warn(COMMON_NOTE)
        else:
            zh, en, role1, qual1, role2, qual2 = row[13:]
            name = zh or en
            text = (f"{caption(a)}与{caption(b)}均有{name}的署名。前者为"
                    f"{credit_text(name,role1,qual1)}，后者为{credit_text(name,role2,qual2)}。")
            data = dict(creator_id=vid, creator=name, roles=[role1, role2], qualifiers=[qual1, qual2])
            if qual1 or qual2:
                out.warn("共同署名中含限定语，回答需保留每件作品的具体署名。")
        target = out.node(kind, vid, name)
        out.edge(out.art(a), relation, target)
        out.edge(out.art(b), relation, target)
        out.fact(text, [source(a, path1), source(b, path2)], artwork_ids=[first,second],
                 total=len(rows), **data)
        out.focus.extend([first,second])


def parts(q, out, item, limit):
    siblings = q(f"MATCH (a:Artwork {{id:{item}}})-[r:PART_OF]->(g:Artwork)"
                 f"<-[s:PART_OF]-(b:Artwork) WHERE a.id <> b.id RETURN {art_fields('a')},"
                 f"{art_fields('g')},{art_fields('b')},r.source_path,s.source_path "
                 f"ORDER BY b.accession_number LIMIT {limit}")
    for row in siblings:
        a, g, b = artwork(row[:5]), artwork(row[5:10]), artwork(row[10:15])
        parent = out.art(g)
        out.edge(out.art(a), "PART_OF", parent)
        out.edge(out.art(b), "PART_OF", parent)
        english = (f"馆藏号 {b['accession']} 的英文题名为 {b['title_english']}。"
                   if b["title"] != b["title_english"] else "")
        out.fact(f"{caption(a)}和{caption(b)}同属整件{caption(g)}。{english}",
                 [source(a,row[15]),source(b,row[16]),source(g,"accession_number")],
                 parent=g, related_part=b, query_part=a)
        out.focus.append(b["id"])
    if siblings:
        return
    children = q(f"MATCH (b:Artwork)-[r:PART_OF]->(g:Artwork {{id:{item}}}) "
                 f"RETURN {art_fields('g')},{art_fields('b')},r.source_path "
                 f"ORDER BY b.accession_number LIMIT {limit}")
    for row in children:
        g, b = artwork(row[:5]), artwork(row[5:10])
        out.edge(out.art(b), "PART_OF", out.art(g))
        out.fact(f"{caption(b)}是{caption(g)}的编目部件。",
                 [source(b,row[10]),source(g,"accession_number")],parent=g,related_part=b)
        out.focus.append(b["id"])


def recommend(q, out, item, limit):
    match = (f"MATCH (a:Artwork {{id:{item}}})-[r:EXHIBITED_IN]->(e:Exhibition)"
             "<-[s:EXHIBITED_IN]-(b:Artwork) WHERE a.id <> b.id AND b.record_type='object' ")
    ranked = q(match + "RETURN b.id, 'CMA ' + b.accession_number AS accession,"
               f"count(DISTINCT e.id) AS shared ORDER BY shared DESC,accession LIMIT {limit}")
    if not ranked:
        return
    winners = [int(row[0]) for row in ranked]
    rows = q(match + f"AND b.id IN {winners} RETURN {art_fields('a')},{art_fields('b')},"
             "e.id,e.title,r.source_path,s.source_path ORDER BY b.id,e.id")
    by_work = defaultdict(list)
    for row in rows:
        by_work[row[5]].append(row)
    for rank, (key, _, count) in enumerate(ranked, 1):
        evidence_rows = by_work[key]
        a, b = artwork(evidence_rows[0][:5]), artwork(evidence_rows[0][5:10])
        exhibitions, sources = [], []
        for row in evidence_rows:
            eid, title, left, right = row[10:]
            target = out.node("Exhibition", eid, title)
            out.edge(out.art(a), "EXHIBITED_IN", target)
            out.edge(out.art(b), "EXHIBITED_IN", target)
            exhibitions.append(dict(id=eid,title=title))
            sources.extend([source(a,left),source(b,right)])
        evidence = "、".join(f"《{e['title']}》（{e['id']}）" for e in exhibitions)
        out.fact(f"在按共展次数和馆藏号排序的独立藏品中，{caption(b)}列第 {rank} 位。"
                 f"它与{caption(a)}共有 {count} 个展览，分别为{evidence}。",
                 sources, artwork=b, seed_id=item, shared_shows=count, rank=rank, exhibitions=exhibitions)
        out.focus.append(key)
    out.warn(COMMON_NOTE)


def retrieve(query, intent, ids, limit=3, category=None):
    """Only vetted integer ids, bounded limits and fixed category names enter Cypher."""
    out = Result()
    if type(limit) is not int or not isinstance(ids, (list, tuple)):
        return out.pack()
    limit = min(10, max(1, limit))
    if any(type(x) is not int or not 0 < x <= 2**63 - 1 for x in ids):
        return out.pack()
    if intent == "category_stats":
        statistics(query, out, None, limit)
    elif intent == "by_category":
        by_category(query, out, category, limit)
    elif ids:
        first = ids[0]
        if intent == "detail":
            detail(query, out, first)
        elif intent == "period":
            period(query, out, first)
        elif intent in ("credits", "creator_works"):
            credits(query, out, first, intent, limit)
        elif intent == "shows":
            shows(query, out, first, limit)
        elif intent == "exhibition_stats":
            statistics(query, out, first, limit)
        elif intent in ("common_shows", "common_creator") and len(ids) == 2 and ids[0] != ids[1]:
            common(query, out, first, ids[1], intent, limit)
        elif intent == "parts":
            parts(query, out, first, limit)
        elif intent == "recommend":
            recommend(query, out, first, limit)
    return out.pack()
