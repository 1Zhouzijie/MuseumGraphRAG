"""Re-run the application against live TuGraph and exact, public-data model callbacks."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import gzip
import json
from pathlib import Path
import tempfile

from advanced.cloud import Gateway, digest, MODEL
from advanced.planning import norm
from deploy.integrity import digest as file_sha
from gallery import server
from gallery.assemble import compose
from gallery.service import Service
from .scoring import score

HERE = Path(__file__).resolve().parent
FIELDS = ("question", "facts", "answer", "status", "ids", "context", "graph", "cypher",
          "dispatch", "research", "warnings", "issue", "workflow", "cognition", "retrieval")


class Recordings(Gateway):
    """No credentials, network client or fallback. A cache miss fails the experiment."""

    def __init__(self):
        self.mode, self.folder, self.flash = "replay", None, None
        self.responses = {}

    def call(self, kind, prompt, data, limit, trace):
        spec = dict(model=MODEL, temperature=0, task=kind, system=prompt, data=data, limit=limit)
        key = digest(spec)
        if key not in self.responses:
            raise AssertionError(f"Unrecorded request: {kind}, {key[:12]}")
        row = self.responses[key]
        assert digest(row["result"]) == row["result_sha"]
        trace.append(dict(row["usage"], signature=key, cache=True, cost_upper_cny=0))
        # Never share mutable decoded values across calls or threads.
        return json.loads(json.dumps(row["result"]))


def signature(turn):
    view = {k: turn.get(k) for k in FIELDS}
    calls = turn["model"]["calls"]
    assert all(c["cache"] and c["cost_upper_cny"] == 0 for c in calls)
    view.update(signatures=[c.get("signature") for c in calls], generator=turn["model"]["generator"])
    return digest(view)


def dialogue(service, question):
    context, turns = {}, []
    for text in question["turns"]:
        turn = service.answer(text, context)
        assert norm(turn["question"]) == norm(text)
        assert turn["status"] != "error"
        turn["question"] = text
        turns.append(turn)
        context = turn["context"]
    return turns


def suite(name, wiring, gw, journal, arm):
    path = HERE / name
    data = json.loads(gzip.decompress((path / "recordings.json.gz").read_bytes()))
    gw.responses = data["models"]
    for key, row in data["critics"].items():
        assert key == row["input"] and digest(row["result"]) == row["hash"] and len(key) == 64
        assert all(c in "0123456789abcdef" for c in key)
        (journal / (key + ".json")).write_text(json.dumps(row), encoding="utf-8")
    questions = json.loads((path / "questions.json").read_bytes())
    service = Service(wiring, adaptive=arm == "agent")
    assert all(set(q) == {"id", "turns"} for q in questions)
    # No references, grades, case IDs or scenario labels enter the answer method.
    with ThreadPoolExecutor(max_workers=4) as pool:
        predictions = list(pool.map(lambda q: dialogue(service, q), questions))
    results = json.loads((path / "outcomes.json").read_bytes())[arm]
    assert len(predictions) == len(results)
    refs = None
    if name != "legacy-1":
        refs = json.loads((path / "reference.json").read_bytes())
        assert len(refs) == len(results)
    counts = Counter()
    for i, turns in enumerate(predictions):
        r = results[i]
        assert questions[i]["id"] == r["id"]
        assert [signature(t) for t in turns] == r["turns"], (name, arm, r["id"], "turn divergence")
        if refs:
            assert refs[i]["id"] == r["id"]
            grade = score(refs[i], turns)
            assert grade["ok"] == r["passed"], (name, r["id"], "score changed")
            for k in ("cited", "verified", "need", "hits", "refusals", "declined", "targets", "top1", "top5"):
                assert grade["metrics"].get(k, 0) == r[k], (name, r["id"], k)
        assert sum(len(t["cypher"]) for t in turns) == r["reads"]
        assert sum(len(t["model"]["calls"]) for t in turns) == r["requests"]
        assert sum(c["input"] + c["output"] for t in turns for c in t["model"]["calls"]) == r["tokens"]
        counts.update(dialogues=1, turns=len(turns), passed=int(r["passed"]))
    note = "fingerprint match, archived grade" if refs is None else "matched and rescored"
    print(f"{arm:5} {name:8} {counts['passed']}/{len(questions)} dialogues, {counts['turns']} turns ({note})",
          flush=True)
    return counts


def replay(history=False, compare=False):
    for k, expected in json.loads((HERE / "checksums.json").read_bytes()).items():
        assert file_sha(HERE / k) == expected, k
    names = ["dev", "test"] + ([f"legacy-{i}" for i in range(1, 6)] if history else [])
    server.verify()
    gw = Recordings()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp)
            wiring = compose(gw, journal=journal, replay=True)
            for arm in (["fixed", "agent"] if compare else ["agent"]):
                total = Counter()
                for name in names:
                    total.update(suite(name, wiring, gw, journal, arm))
                print(f"{arm} verified {total['dialogues']} dialogues and {total['turns']} turns.", flush=True)
    finally:
        server.worker.close()
        server.masks.close()
        server.high.close()

