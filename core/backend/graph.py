"""Live, read-only TuGraph access and an unweighted path projection."""
import os
import re
import threading
from collections import defaultdict, deque

from scripts.verify_persistent import GRAPH, connect


class Database:
    def __init__(self, graph=GRAPH):
        self.graph = graph
        from deploy.settings import password
        self.password = password()
        self.run = connect(self.password, self.graph)
        self.lock = threading.Lock()

    def query(self, script):
        if not re.match(r"^\s*MATCH\b", script, re.I) or re.search(
                r";|//|/\*|\b(?:CREATE|SET|CALL|REMOVE|DETACH|DELETE|MERGE|DROP|LOAD|FOREACH)\b", script, re.I):
            raise ValueError("仅支持内置只读模板")
        try:
            return self.run(script)
        except RuntimeError as err:
            if "401" not in str(err) and "403" not in str(err):
                raise
            with self.lock:
                self.run = connect(self.password, self.graph)
            return self.run(script)

    def totals(self):
        return [self.query(s)[0][0] for s in ("MATCH (n) RETURN count(n)",
                                                "MATCH ()-[r]->() RETURN count(r)")]


class Catalog:
    """Surface forms only. The answer evidence and relationships are read live."""
    def __init__(self, query):
        self.items = {}
        self.aliases = defaultdict(list)
        self.accessions = {}
        def add(kind, i, name, forms, number="", url=""):
            key = kind + ":" + str(i)
            self.items[key] = dict(id=i, title=name, label=kind, accession_number=number, url=url)
            for form in dict.fromkeys(forms):
                if form:
                    word = form.strip().casefold()
                    if key not in self.aliases[word]:
                        self.aliases[word].append(key)
            if number:
                self.accessions[number.casefold()] = key

        for i, en, zh, traditional, number, url in query(
                "MATCH (a:Artwork) RETURN a.id,a.title,a.title_simplified,a.title_original,a.accession_number,a.url"):
            add("Artwork", i, zh or traditional or en, (zh, traditional, en), number, url)
        for i, name, trad, zh in query("MATCH (c:Creator) RETURN c.id,c.name,c.name_original,c.name_simplified"):
            add("Creator", i, zh or trad or name, (zh, trad, name))
        for i, name in query("MATCH (e:Exhibition) RETURN e.id,e.title"):
            add("Exhibition", i, name, (name,))
        self.categories = {r[0] for r in query("MATCH (t:ObjectType) RETURN t.name_zh")}
        self.forms = sorted((w for w in self.aliases if len(w) >= 2), key=len, reverse=True)

    def name(self, key):
        return self.items[key]["title"]

    def find(self, question):
        text = question.casefold()
        spans = []
        def take(a, b, keys):
            if not any(start < b and end > a for start, end, _ in spans):
                spans.append((a, b, keys))

        for m in re.finditer(r"(?<![a-z0-9])\d{4}\.[a-z0-9]+(?:\.[a-z0-9]+)*(?![a-z0-9])", text):
            key = self.accessions.get(m[0])
            take(*m.span(), [key] if key else [])
        for m in re.finditer(r"(?<![a-z0-9.])\d{5,7}(?![a-z0-9.])", text):
            keys = [k + ":" + m[0] for k in ("Artwork", "Creator", "Exhibition")]
            take(*m.span(), [k for k in keys if k in self.items])
        for m in re.finditer(r"《([^》]+)》", text):
            if m[1] in self.aliases:
                take(*m.span(), self.aliases[m[1]])
            elif not any(w in m[1] for w in self.accessions):
                take(*m.span(), [])
        for word in self.forms:
            if word not in text:
                continue
            for m in re.finditer(re.escape(word), text):
                if word.isascii() and any(c.isascii() and c.isalnum()
                                           for c in (text[max(0, m.start()-1):m.start()], text[m.end():m.end()+1])):
                    continue
                take(*m.span(), self.aliases[word])
        return [(question[a:b], keys) for a,b,keys in sorted(spans)]


def shortest_path(query, catalog, ids):
    """Minimum hops on undirected projection; preserve original directions in the answer."""
    start, end = ("Artwork:" + str(i) for i in ids[:2])
    adj = defaultdict(list)
    for rel, target in [("EXHIBITED_IN", "Exhibition"), ("CREDITS_CREATOR", "Creator"), ("PART_OF", "Artwork")]:
        attrs = ",r.role,r.qualifier" if rel == "CREDITS_CREATOR" else ""
        rows = query(f"MATCH (a:Artwork)-[r:{rel}]->(v:{target}) RETURN a.id,v.id,r.source_path{attrs}")
        for i, j, field, *extra in rows:
            a, b = "Artwork:" + str(i), target + ":" + str(j)
            edge = dict(source=a, target=b, label=rel, field=field)
            if extra:
                edge.update(role=extra[0], qualifier=extra[1])
            adj[a].append((b, edge))
            adj[b].append((a, edge))
    parent = {start: None}
    todo = deque([start])
    while todo and end not in parent:
        head = todo.popleft()
        for nxt, edge in sorted(adj[head], key=lambda x: (x[0], x[1]["label"])):
            if nxt not in parent:
                parent[nxt] = head, edge
                todo.append(nxt)
    warning = "在参展、署名、部件三类关系上忽略方向做广度优先搜索，返回一条最少跳数的路径。图中箭头保留原始方向。"
    if end not in parent:
        return dict(facts=[], graph=dict(nodes=[], edges=[]), warnings=[warning])
    path, edges = [end], []
    while path[-1] != start:
        prev, edge = parent[path[-1]]
        edges.insert(0, edge)
        path.append(prev)
    path.reverse()
    nodes, sources = [], []
    for key in path:
        it = catalog.items[key]
        name = it["title"]
        if it["label"] == "Exhibition":
            name = f"展览 {it['id']}《{name}》"
        elif it["label"] == "Artwork":
            name += "（" + it["accession_number"] + "）"
        nodes.append(dict(id=key, label=it["label"], name=name))
    notes = []
    for e in edges:
        a, b = (catalog.items[e[k]] for k in ("source", "target"))
        sources.append({**a, "field": e["field"]})
        if e["label"] == "CREDITS_CREATOR":
            notes.append(f"{a['title']}的署名角色为 {e.get('role') or '未注明'}，"
                         f"限定语为 {e.get('qualifier') or '无'}，署名对象为{b['title']}")
        elif e["label"] == "EXHIBITED_IN":
            notes.append(f"{a['title']}参加展览 {b['id']}")
        else:
            notes.append(f"{a['title']}（{a['accession_number']}）是整件{b['title']}（{b['accession_number']}）的组成部分")
    trace = " — ".join(n["name"] for n in nodes)
    fact = dict(text=f"仅沿参展、署名、部件关系双向查找，最短路径为 {len(edges)} 跳，{trace}。"+ "。".join(notes),
                sources=sources, data=dict(hops=len(edges), path=path, edges=edges))
    return dict(facts=[fact], graph=dict(nodes=nodes, edges=edges), warnings=[warning])
