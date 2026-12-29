"""Regenerate the two disjoint pools from catalogue fields, without model calls."""
from collections import Counter, defaultdict
from hashlib import sha256
import re
from catalogue import ROOT, HERE, card, encode, load, plain_text, records

SEED = "cma-five-arm-v1"
# Four human-readable Chinese paraphrases of passages chosen before any predictions.
PARAPHRASES = {
    "2017.13": "两条盘绕的龙托着花瓣形托盘，灯座上有绿色和黄色的釉。",
    "1997.92": "佛陀悟道后一度犹豫是否要传授自己的教义，后来经诸神劝说才同意。",
    "1953.629": "王翚钟爱王蒙的一幅山水，在1686至1712年间屡次临摹。",
    "1964.177": "说明介绍了商周青铜爵用于仪式盛酒的背景，但这件爵本身用瓷制成。",
}


def ordered(values):
    return sorted(values, key=lambda x: sha256(f"{SEED}/{x}".encode()).digest())


def make():
    rows = records()
    docs = {r["accession_number"]: card(r) for r in rows}
    shows = {k: set(v["shows"]) for k, v in docs.items()}
    index = defaultdict(set)
    for a in docs:
        for show in shows[a]:
            index[show].add(a)
    adjacent = {a: set().union(*(index[s] for s in shows[a])) - {a} for a in docs}
    roots = {r["accession_number"]: r["cover_accession_number"] or r["accession_number"] for r in rows}
    fingerprints = {d["number"]: d["sha256"] for d in load(ROOT / "core/data/images/photos.json")}
    full = {r["accession_number"]: [plain_text(r[f]).casefold() for f in ("description", "did_you_know")]
            for r in rows}
    corpus = [text for pair in full.values() for text in pair if text]
    history = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "benchmarks").glob("*/*.json"))
                        if p.name in {"questions.json", "reference.json"})
    old = set(re.findall(r"(?<!\d)\d{4}\.\d+", history))
    old_ids = set(map(int, re.findall(r"(?<![\d.])\d{5,7}(?!\d)", history)))
    blocked = set()

    def tags(a):
        return {roots[a], *filter(None, full[a]), *filter(None, [fingerprints.get(a)])}

    for r in rows:
        a = r["accession_number"]
        if a in old or r["id"] in old_ids:
            blocked.update(tags(a))

    pool = ordered(r["accession_number"] for r in rows
                   if r["record_type"] == "object" and re.fullmatch(r"\d{4}\.\d+", r["accession_number"])
                   and all(r[k] for k in ("technique", "type", "creation_date"))
                   and len(r["technique"]) < 95 and len(r["creation_date"]) < 55
                   and len(shows[r["accession_number"]]) <= 6)

    def take(match):
        for a in pool:
            if not blocked & tags(a) and match(a):
                blocked.update(tags(a))
                return a
        raise ValueError("insufficient pool")

    def pair(condition):
        for a in pool:
            if blocked & tags(a):
                continue
            for b in pool:
                if tags(b) & (blocked | tags(a)) or not condition(a, b):
                    continue
                blocked.update(tags(a) | tags(b))
                return a, b
        raise ValueError("insufficient pairs")

    def quote(a, key):
        for match in re.finditer(r"\b[a-zA-Z]+(?: [a-zA-Z]+){6}\b", docs[a][key]):
            phrase = match[0]
            if sum(phrase.casefold() in t for t in corpus) == 1 and phrase.casefold() not in history.casefold():
                return phrase
        return None

    inputs, references = [], {}
    for split in ("pilot", "test"):
        def add(scene, task, anchors, *turns):
            uid = ("P" if split == "pilot" else "N") + f"{1 + len(inputs):03}"
            inputs.append(dict(id=uid, turns=[q for q, _ in turns]))
            references[uid] = dict(scene=scene, task=task, objects=anchors, values=[v for _, v in turns])

        small = split == "pilot"
        for i in range(1 if small else 10):
            column = "description" if i % 2 == 0 or i < 4 else "did_you_know"
            a = take(lambda k: bool(quote(k, column)))
            phrase = quote(a, column)
            indirect = i < 4 and not small
            if indirect:
                assert a in PARAPHRASES
            question = (f"请根据作品简介中的这条线索查出馆藏号：{PARAPHRASES.get(a, phrase)}"
                        if indirect else f"馆方文字中含有“{phrase}”的是哪个馆藏号？")
            follow = ("这件藏品的年代栏原文是什么？", [docs[a]["date"]]) if i % 2 else (
                "只告诉我它的作品类别原文。", [docs[a]["type"]])
            add("C", "paraphrase" if indirect else "quotation", [a], (question, [a]), follow)
        for i in range(1 if small else 10):
            a, b = pair(lambda x, y: all(docs[x][field] != docs[y][field] for field in ("type", "date")))
            if i % 2:
                add("C", "ordinal", [a, b], (f"按顺序列出 {a} 和 {b} 的年代原文。", [docs[a]["date"], docs[b]["date"]]),
                    ("再照录第一件的技法原文。", [docs[a]["medium"]]))
            else:
                add("C", "ordinal", [a, b], (f"按顺序给我 {a}、{b} 的作品类别原词。", [docs[a]["type"], docs[b]["type"]]),
                    ("第二件的年代栏是怎么写的？", [docs[b]["date"]]))
        for i in range(1 if small else 6):
            key = ("did_you_know", "description")[i % 2]
            a = take(lambda k: bool(quote(k, key)))
            add("E", "origin", [a], (f"查出“{quote(a, key)}”的馆藏号和出处栏目（简介或趣闻）。", [a, key]))
        for i in range(1 if small else 6):
            a = take(lambda k: len(shows[k]) == 1 + i % 3)
            add("E", "count", [a], (f"{a} 的馆方记录有几个不重复的正式展览编号？仅给出数量。", [str(len(shows[a]))]))
        for i in range(0 if small else 4):
            a = take(lambda k: True)
            add("E", "transcription", [a], (f"照录 {a} 的技法字段，保留原词。", [docs[a]["medium"]]))
        for i in range(0 if small else 4):
            a = take(lambda k: bool(shows[k]) == bool(i % 2))
            add("E", "fallback", [a], (f"列出 {a} 的正式展号，若没有展号则只返回技法原文。", docs[a]["shows"] or [docs[a]["medium"]]))
        for goal in ([2, 4] if small else [2] * 6 + [4] * 6 + [0] * 2):
            def distance(x, y):
                if y in adjacent[x]:
                    return 2
                return 4 if adjacent[x] & adjacent[y] else 0
            a, b = pair(lambda x, y: shows[x] and shows[y] and distance(x, y) == goal)
            # The independent scorer accepts every shortest witness in the full raw catalogue.
            add("F", f"path-{goal}", [a, b], (f"从 {a} 到 {b} 的最短共展路径是什么？最多四跳，按顺序列出沿途馆藏号和展号。", [str(goal)]))
        for i in range(0 if small else 6):
            a, b = pair(lambda x, y: (y in adjacent[x]) == bool(i % 2) and docs[x]["type"] != docs[y]["type"])
            shared = sorted(shows[a] & shows[b], key=int)
            add("F", "conditional", [a,b], (f"查 {a} 与 {b} 的所有共同展号，若没有共同展号，则按顺序给出两件的作品类别原词。",
                                               shared or [docs[a]["type"], docs[b]["type"]]))
        if not small:
            assert Counter(v["scene"] for v in references.values()) == {"C": 20, "E": 20, "F": 20}
        yield split, inputs, references
        inputs, references = [], {}


if __name__ == "__main__":
    for split, inputs, references in make():
        for name, value in (("questions", inputs), ("reference", references)):
            file = HERE / f"{split}-{name}.json"
            if file.is_file():
                assert file.read_bytes() == encode(value), "split drift"
            else:
                file.write_bytes(encode(value))
        print(split, len(inputs), "dialogues", sum(len(item["turns"]) for item in inputs), "turns")
