"""Rescore saved predictions with the standard library. No model, database or network."""
from collections import Counter
import gzip
from hashlib import sha256
import json
import re
import unicodedata

from catalogue import HERE, RAW, load, records, shows

ARMS = "ABCDE"


def normalize(value):
    return " ".join(unicodedata.normalize("NFC", str(value)).casefold().split())


def signatures():
    paths = [HERE / f"{s}-{kind}.json" for s in ("test", "pilot")
             for kind in ("questions", "reference", "ranks")]
    paths += [HERE / name for name in ("catalogue.py", "sample.py", "retrieve.py", "run.py", "score.py")]
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in paths + [RAW]}


def true_path(left, right, graph):
    if graph[left] & graph[right]:
        return 2
    return 4 if any(events & graph[left] and events & graph[right] for events in graph.values()) else 0


def grade(ref, t, row, graph):
    answer, anchors = row["answer"], ref["objects"]
    values = answer.get("values")
    if not isinstance(values, list) or not all(type(x) in (str, int) for x in values):
        return False, False
    given = list(map(normalize, values))
    required = set(anchors)
    if ref["task"].startswith("path-"):
        a, b = anchors
        distance = true_path(a, b, graph)
        assert [str(distance)] == ref["values"][0]
        if distance == 0:
            ok = given == ["none"]
        else:
            ok = (len(given) == distance + 1 and given[0] == a and given[-1] == b
                  and all(e in graph.get(x, set()) & graph.get(y, set())
                          for x, e, y in zip(given[::2], given[1::2], given[2::2])))
            required.update(given[::2])
    else:
        ok = given == list(map(normalize, ref["values"][t]))
        if t == 1 and ref["task"] == "ordinal":
            required = {anchors[0 if "第一件" in ref["questions"][t] else 1]}
    sources = answer.get("cite")
    cited = isinstance(sources, list) and all(isinstance(x, str) for x in sources) and (
        required <= set(sources) <= set(row["cards"]))
    if ref["task"] == "path-0":
        cited = cited and row["absence_checked"]
    return ok, ok and cited


def evaluate(split):
    questions = load(HERE / f"{split}-questions.json")
    refs = load(HERE / f"{split}-reference.json")
    predictions = load(HERE / f"{split}-predictions.json")
    ranks = load(HERE / f"{split}-ranks.json")
    models = json.loads(gzip.decompress((HERE / f"{split}-replies.json.gz").read_bytes()))["models"]
    assert list(predictions) == list(refs) == list(ranks) == [q["id"] for q in questions]
    graph = {d["accession_number"].casefold(): set(shows(d)) for d in records()}
    totals, audit, wins, calls = {}, {}, {}, set()
    for arm in ARMS:
        stats = Counter(dict(complete=0, turns=0, cited_turns=0, C=0, E=0, F=0, reads=0, requests=0,
                             input_tokens=0, output_tokens=0, tokens=0))
        passed = []
        for sample in questions:
            uid = sample["id"]
            ref = dict(refs[uid], questions=sample["turns"])
            results = predictions[uid][arm]
            assert len(results) == len(ref["values"]) == len(sample["turns"])
            verdicts = []
            for t, row in enumerate(results):
                assert len(row["cards"]) <= 3 and row["cards"] == sorted(set(row["cards"]))
                if arm in "ABC":
                    key = "dense" if arm == "B" else "hybrid"
                    assert row["cards"] == ([] if arm == "A" else sorted(ranks[uid][t][key]))
                    assert not row["graph"] and not row["absence_checked"]
                else:
                    ids = row["graph"]["witnesses"] + ranks[uid][t]["hybrid"]
                    assert sorted(list(dict.fromkeys(ids))[:3]) == row["cards"]
                ok, cited = grade(ref, t, row, graph)
                verdicts.append(ok)
                stats["turns"] += int(ok)
                stats["cited_turns"] += int(cited)
                stats["reads"] += len(row["graph"].get("reads", []))
                for signature in row["requests"]:
                    calls.add(signature)
                    request = models[signature]
                    usage = request["usage"]
                    stats["requests"] += 1
                    stats["input_tokens"] += usage["input"]
                    stats["output_tokens"] += usage["output"]
                    stats["tokens"] += usage["input"] + usage["output"]
                assert models[row["requests"][-1]]["result"] == row["answer"]
            if all(verdicts):
                passed.append(uid)
                stats["complete"] += 1
                stats[ref["scene"]] += 1
        totals[arm] = dict(stats, failed=[uid for uid in refs if uid not in passed])
    assert calls == set(models)
    for entry in models.values():
        payload = json.dumps(entry["result"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        assert sha256(payload.encode()).hexdigest() == entry["result_sha"]
    for before, after in zip(ARMS, ARMS[1:]):
        a, b = (set(totals[k]["failed"]) for k in (before, after))
        wins[f"{before}-{after}"] = dict(gained=sorted(a - b), lost=sorted(b - a))
    # A separate, first-turn record-coverage diagnostic. No reader is evaluated here.
    for label in ("explicit", "clue"):
        group = [q["id"] for q in questions if bool(re.search(r"\d{4}\.\d+", q["turns"][0])) == (label == "explicit")]
        audit[label] = dict(dialogues=len(group), **{
            key: sum(set(refs[uid]["objects"]) <= set(ranks[uid][0][key]) for uid in group)
            for key in ("dense", "dense_exact", "reranked", "hybrid")})
    return dict(dialogues=len(questions), turns=sum(len(q["turns"]) for q in questions),
                unique_signatures=len(calls), arms=totals, paired=wins, coverage=audit)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    assert signatures() == load(HERE / "protocol.json"), "frozen protocol changed"
    for split in ("pilot", "test"):
        result = evaluate(split)
        assert result == load(HERE / f"{split}-results.json"), "score drift"
        print(split, result["dialogues"], "dialogues,", result["turns"], "turns")
        print("arm   complete    exact turns    with source IDs    model calls    tokens    graph reads")
        for k, v in result["arms"].items():
            print(f'{k:<6}{v["complete"]:>8}{v["turns"]:>15}{v["cited_turns"]:>19}'
                  f'{v["requests"]:>15}{v["tokens"]:>10}{v["reads"]:>15}')
