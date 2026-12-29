"""Post-hoc diagnostics for the frozen comparison. This script never changes a score."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from catalogue import HERE, load


def diagnose():
    results = load(HERE / "test-results.json")
    rows = load(HERE / "test-predictions.json")
    refs = load(HERE / "test-reference.json")
    for arm in "ABCDE":
        covered = sum(len(set(refs[k]["objects"]) & set(v[arm][0]["cards"])) for k, v in rows.items())
        total = sum(len(r["objects"]) for r in refs.values())
        print(arm, "first-turn target records", f"{covered}/{total}")
    for group, counts in results["coverage"].items():
        print("All targets present at rank ≤ 3", group, counts)
    for transition, changes in results["paired"].items():
        for direction, ids in changes.items():
            by_type = Counter(refs[uid]["task"] for uid in ids)
            print(transition, direction, len(ids), dict(by_type))

    differences, requests, reads = [], Counter(), Counter()
    equal, turns = 0, 0
    for uid, arms in rows.items():
        for t, (fixed, agent) in enumerate(zip(arms["D"], arms["E"])):
            turns += 1
            equal += fixed["requests"][-1] == agent["requests"][-1]
            task = refs[uid]["task"]
            requests[task] += len(agent["requests"]) - len(fixed["requests"])
            reads[task] += len(agent["graph"]["reads"]) - len(fixed["graph"]["reads"])
            if fixed["graph"]["status"] != agent["graph"]["status"]:
                differences.append((uid, t, fixed["graph"]["status"], agent["graph"]["status"]))
    print("Identical final-reader inputs", equal, "/", turns)
    for k in sorted(requests):
        if requests[k] or reads[k]:
            print(k, "agent minus fixed", requests[k], "model requests,", reads[k], "graph reads")
    for uid, t, before, after in differences:
        print(uid, "turn", t + 1, before, "→", after)
    return differences


def verify_branches(differences):
    # Read-only replay of the cases whose status changed, before hybrid backfill.
    from run import Recordings, Service, close, compose, server
    public = {q["id"]: q["turns"] for q in load(HERE / "test-questions.json")}
    logs = load(HERE / "test-predictions.json")
    data = json.loads(gzip.decompress((HERE / "test-replies.json.gz").read_bytes()))
    gateway = Recordings()
    gateway.responses = data["models"]
    server.verify()
    try:
        with TemporaryDirectory() as folder:
            wiring = compose(gateway, journal=Path(folder), replay=True)
            # The frozen graph conditions skip optional prose before the shared reader.
            from dataclasses import replace
            service = Service(replace(wiring, explain=lambda run: None), adaptive=True)
            for uid, idx, before, after in differences:
                context = {}
                for question in public[uid][:idx + 1]:
                    result = service.answer(question, context)
                    context = result["context"]
                saved = logs[uid]["E"][idx]
                assert [c["signature"] for c in result["model"]["calls"]] == saved["requests"][:-1]
                assert [q["kind"] for q in result["cypher"]] == saved["graph"]["reads"]
                assert result["status"] == after and result["cognition"]["recovered_condition"]
                print(uid, result["dispatch"]["plan"], [f["data"]["op"] for f in result["facts"]])
    finally:
        close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-branches", action="store_true", help="also rerun changed branches on local TuGraph")
    options = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    differences = diagnose()
    if options.verify_branches:
        verify_branches(differences)
