"""Verify the four walkthrough cases and recompute scheduler counters on all 86 archived turns."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "core"), str(ROOT)]
from benchmarks.replay import Recordings, compose, dialogue, server, Service, signature
from advanced.cloud import digest

TEST = ROOT / "benchmarks/test"
CASES = {"T007", "T018", "T035", "T053"}


def read(name):
    return json.loads((TEST / name).read_bytes())


def project(turn):
    log, trace = turn["dispatch"], turn["cognition"]
    return dict(question=turn["question"], route=trace["route"], plan=log["plan"],
                initial_tasks=log["initial_nodes"], observations=trace["observations"],
                reviewed=trace["reviewed"], repairs=trace["repairs"],
                reads=[c["kind"] for c in turn["cypher"]],
                model_calls=[c["stage"] for c in turn["model"]["calls"]],
                facts=[dict(op=f["data"]["op"], value=f["data"]["value"],
                            **({"path": f["data"]["path"]} if "path" in f["data"] else {}),
                            sources=[s["url"] for s in f["sources"]]) for f in turn["facts"]],
                checks=[{k: c[k] for k in ("stage", "methods", "matched", "hops", "selected", "supported") if k in c}
                        for c in log["checks"]])


def observe(folder):
    data = json.loads(gzip.decompress((TEST / "recordings.json.gz").read_bytes()))
    gateway = Recordings()
    gateway.responses = data["models"]
    for key, row in data["critics"].items():
        assert len(key) == 64 and all(c in "0123456789abcdef" for c in key)
        assert key == row["input"] and digest(row["result"]) == row["hash"]
        (folder / (key + ".json")).write_text(json.dumps(row), encoding="utf-8")
    service = Service(compose(gateway, journal=folder, replay=True), adaptive=True)
    questions = read("questions.json")
    with ThreadPoolExecutor(max_workers=3) as pool:
        turns = list(pool.map(lambda q: dialogue(service, q), questions))
    results = read("outcomes.json")
    stats = Counter(dict(repairs=0))
    cases = {}
    assert len(questions) == len(results["agent"]) == len(turns) == 60
    for question, outputs, expected in zip(questions, turns, results["agent"]):
        assert question["id"] == expected["id"]
        assert [signature(t) for t in outputs] == expected["turns"]
        if question["id"] in CASES:
            cases[question["id"]] = dict(passed=expected["passed"], turns=list(map(project, outputs)))
        for t in outputs:
            log, trace = t["dispatch"], t["cognition"]
            stats["turns"] += 1
            stats["route_" + trace["route"]] += 1
            stats["reviews"] += int(trace["reviewed"])
            stats["repairs"] += len(trace["repairs"])
            stats["probes"] += sum(e["key"].startswith("probe:") for e in trace["observations"])
            stats["extensions"] += sum(e["outcome"] == "extend" for e in trace["observations"])
            stats["proposals_reviewed"] += int(log["reflected"])
            stats["revisions_accepted"] += sum(e.get("accepted", False) for e in log["events"] if e["name"] == "reflect")
            stats["fallbacks"] += sum(x["kind"] == "fallback" for x in log["changes"])
            for check in log["checks"]:
                if check["stage"] in ("guard", "brief", "path"):
                    stats[check["stage"] + "_checks"] += 1
                    if check["stage"] == "brief":
                        stats["briefs_supported"] += int(check["supported"])
                        stats["briefs_used"] += int(t["model"]["generator"] == "model")
    assert set(cases) == CASES
    return dict(counts=dict(stats), cases=cases)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    server.verify()
    try:
        with TemporaryDirectory() as tmp:
            observed = observe(Path(tmp))
        assert observed == json.loads((ROOT / "docs/traces.json").read_bytes())
        print("All turn signatures and walkthrough excerpts matched.")
        print(json.dumps(observed["counts"], indent=2))
    finally:
        server.worker.close()
        server.masks.close()
        server.high.close()
