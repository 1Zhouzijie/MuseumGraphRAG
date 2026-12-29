"""Check scheduler behavior and published evidence offline with python3 -m examples.verify."""

from hashlib import sha256
import json
from pathlib import Path

from .trace import Catalogue, run

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "benchmarks"


def read(name):
    return json.loads((ROOT / name).read_bytes())


def check_trace(catalogue):
    """Match both the scheduler's decisions and its witnesses to a service recording."""
    recorded = read("docs/traces.json")["cases"]["T007"]["turns"][0]
    path = recorded["facts"][0]["path"]
    expected = [catalogue.objects[v] if i % 2 == 0 else v for i, v in enumerate(path)]
    replay = run(catalogue, [expected[0], expected[-1]])
    assert replay["trace"]["observations"] == recorded["observations"], "T007 decisions changed"
    assert replay["result"]["path"] == expected, "T007 exhibition witnesses changed"
    print("T007 matches the service recording, including intermediate nodes and observations.")


def check_repairs(catalogue):
    """Inject a missing comparison into direct, indirect and no-path plans in both directions."""
    count = 0
    for uid, case in read("experiments/test-reference.json").items():
        if not case["task"].startswith("path-"):
            continue
        for pair in (case["objects"], case["objects"][::-1]):
            original = run(catalogue, pair)
            amended = run(catalogue, pair, omit_type=True)
            before, after = original["trace"], amended["trace"]
            assert not before["held"] and not after["held"], (uid, pair)
            assert original["result"] == amended["result"], (uid, pair, "answer drift")
            distance = max(0, len(original["result"]["path"]) - 1)
            assert distance == int(case["values"][0][0]), (uid, pair, "wrong path length")
            assert not before["repairs"] and len(after["repairs"]) == after["extra_nodes"] == 1, uid
            assert after["reused"] == (2 if distance == 2 else 3), (uid, pair, "reuse")
            # In the injected run only the comparison may move to the end of the trace.
            events = before["observations"]
            reordered = [e for e in events if e["key"] != "goal:1"]
            reordered += [e for e in events if e["key"] == "goal:1"]
            assert after["observations"] == reordered, (uid, pair, "work repeated or changed")
            count += 1
    assert count, "Missing path cases"
    print(f"{count} ordered pairs checked with complete and deliberately incomplete plans.")


def check_archive():
    """Check saved outcomes by suite and case ID. A live application replay is separate."""
    for name, expected in read(ARCHIVE / "checksums.json").items():
        assert sha256((ARCHIVE / name).read_bytes()).hexdigest() == expected, name
    retained = gained = total = 0
    for suite, summary in read("docs/validation.json")["suites"].items():
        directory = ARCHIVE / suite
        inputs = {row["id"]: len(row["turns"]) for row in read(directory / "questions.json")}
        outcomes = read(directory / "outcomes.json")
        passes = {}
        for controller in ("fixed", "agent"):
            rows = outcomes[controller]
            assert len(rows) == len(inputs), (suite, controller, "case count")
            assert {r["id"]: len(r["turns"]) for r in rows} == inputs, (suite, controller)
            passed = {r["id"] for r in rows if r["passed"]}
            assert summary[controller] == dict(
                dialogues=len(inputs), turns=sum(inputs.values()), passed=len(passed)
            ), (suite, controller, "published totals changed")
            passes[controller] = passed
        if suite.startswith("legacy-"):
            lost = passes["fixed"] - passes["agent"]
            assert not lost, (suite, "previously passing cases lost", sorted(lost))
            retained += len(passes["fixed"])
            gained += len(passes["agent"] - passes["fixed"])
            total += len(inputs)
    print(f"Archived regressions: {total} cases, {retained} retained, {gained} recovered.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with Python assertions enabled.")
    graph = Catalogue()
    check_trace(graph)
    check_repairs(graph)
    check_archive()
