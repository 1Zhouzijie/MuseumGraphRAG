"""Exercise the production scheduler with a prepared plan and a read-only CSV adapter."""
import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import sys

CORE = Path(__file__).resolve().parents[1] / "core"
TABLES = CORE / "data/knowledge/tugraph/graph"
sys.path.insert(0, str(CORE))
from gallery.kernel import Observation, Ports, Review, Task, Tools, drive, trace_log


def table(path):
    with (TABLES / (path + ".csv")).open(encoding="utf-8", newline="") as stream:
        yield from csv.DictReader(stream)


class Catalogue:
    def __init__(self):
        self.objects = {int(r["id"]): r["accession_number"] for r in table("vertices/Artwork")}
        self.by_number = {v: k for k, v in self.objects.items()}
        names = {r["id"]: r["name"] for r in table("vertices/ObjectType")}
        self.kinds = {int(r["SRC_ID"]): names[r["DST_ID"]] for r in table("edges/HAS_TYPE")}
        self.events, self.works = defaultdict(set), defaultdict(set)
        for row in table("edges/EXHIBITED_IN"):
            work, event = int(row["SRC_ID"]), int(row["DST_ID"])
            self.events[work].add(event)
            self.works[event].add(work)

    def bridge(self, a, b):
        """Cross-check a join over works against a join over exhibition pairs."""
        left, right = self.events[a], self.events[b]
        via = min(((m, min(events & left), min(events & right))
                   for m, events in self.events.items() if events & left and events & right), default=None)
        meet = min(((m, x, y) for x in left for y in right for m in self.works[x] & self.works[y]),
                   default=None)
        if via != meet:
            raise ValueError("Inconsistent witnesses")
        if via is None:
            return []
        middle, x, y = via
        return [self.objects[a], x, self.objects[middle], y, self.objects[b]]


def run(catalogue, pair, omit_type=False):
    left, right = pair
    a, b = (catalogue.by_number[n] for n in pair)
    pending = {"probe:n1,n2": Task("probe:n1,n2", "probe", (), False),
               "goal:0": Task("goal:0", "project", ("probe:n1,n2",), False)}
    category = Task("goal:1", "project", (), False)
    if not omit_type:
        pending[category.key] = category
    facts, observations, trace = {}, {}, trace_log()

    def finish(key, count):
        pending[key] = pending[key]._replace(done=True)
        observations[key] = Observation(key, "done" if count else "empty", count)

    def probe(key):
        facts["common"] = sorted(catalogue.events[a] & catalogue.events[b])
        finish(key, len(facts["common"]))

    def project(key):
        if key == category.key:
            facts["types"] = [catalogue.kinds[a], catalogue.kinds[b]]
        elif facts["common"]:
            facts["path"] = [left, facts["common"][0], right]
        elif "checked" not in facts:
            # The existing goal stays pending until an additional prerequisite finishes.
            extra = "path:" + key
            needs = pending[key].needs
            pending[extra] = Task(extra, "expand", needs, False)
            pending[key] = pending[key]._replace(needs=needs + (extra,))
            observations[key] = Observation(key, "extend")
            return
        else:
            facts["path"] = facts["checked"]
        finish(key, 1)

    def expand(key):
        facts["checked"] = catalogue.bridge(a, b)
        finish(key, len(facts["checked"]))

    def verify(events):
        trace["reviewed"] = True
        return Review() if "types" in facts else Review("amend", ("missing category comparison",))

    def revise(review):
        pending[category.key] = category
        return 1

    def publish():
        return dict(path=facts["path"], types=facts["types"], same=facts["types"][0] == facts["types"][1])

    ports = Ports(plan=lambda: "run", snapshot=lambda: tuple(pending.values()), width=len,
                  prepare=lambda keys: None, tools=Tools((("probe", probe), ("project", project), ("expand", expand))),
                  observe=lambda task: observations[task.key], verify=verify, revise=revise,
                  publish=publish, fail=lambda reason: dict(error=reason))
    result = drive(ports, "plan", trace)
    return dict(pair=list(pair), omission_injected=omit_type, result=result, trace=trace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", nargs=2, default=["1915.110", "1989.306"], metavar=("LEFT", "RIGHT"))
    parser.add_argument("--repair", action="store_true", help="deliberately omit the type comparison")
    parser.add_argument("--json", action="store_true", help="print a machine-readable trace")
    args = parser.parse_args()
    graph = Catalogue()
    if len(set(args.pair)) != 2 or not set(args.pair) <= graph.by_number.keys():
        parser.error("choose two different catalogue accession numbers")
    output = run(graph, args.pair, args.repair)
    if args.json:
        print(json.dumps(output, indent=2, ensure_ascii=False))
    else:
        trace, result = output["trace"], output["result"]
        print("MuseumGraphRAG  /  gallery.kernel.drive  /  local CSV tools")
        if args.repair:
            print("Fault injection: the initial plan omits the type comparison.")
        for i, event in enumerate(trace["observations"], 1):
            print(f'{i:02}  {event["key"]:<18} {event["outcome"]:<7}  {event["count"]}')
        if trace["repairs"]:
            print(f'Repaired: added {trace["extra_nodes"]} task, reused {trace["reused"]} completed tasks.')
        if trace["held"]:
            raise SystemExit(result["error"])
        print("Path:", " -> ".join(map(str, result["path"])) or "none within four exhibition edges")
        print("Types:", " / ".join(result["types"]), "(same)" if result["same"] else "(different)")
    return int(output["trace"]["held"])


if __name__ == "__main__":
    raise SystemExit(main())
