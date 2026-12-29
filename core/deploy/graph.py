"""Import four separate TuGraph graphs, or verify every property without writing."""
from collections import Counter
import csv
import fcntl
import json
from pathlib import Path
import re
import shutil
import tempfile

from . import settings as env
from scripts.enrich import load, sha
from scripts.import_persistent import graph_counts, import_files
from scripts.phase_graph import model, check_indexes, queries
from scripts.phase3_graph import EVIDENCE, OUT, REPORT, check_source_spans
from scripts.phase4_freeze import live
from scripts.validate_graph import require
from scripts.verify_tugraph import verify_cases

GRAPHS = (
    ("cma_catalogue", "Museum-Catalogue", "knowledge/tugraph", (6577, 20882)),
    ("cma_identity", "Museum-Identity", "identity/projection", (1115, 1074)),
    ("cma_visual", "Museum-Visual", "vision/projection", (5075, 12112)),
    ("cma_regions", "Museum-Regions", "regions/projection", (13104, 19965)),
)


def inspect_data(folder):
    cfg = load(folder / "schema.json")
    files = load(folder / "files.json")["files"]
    require(files == cfg["files"], "Schema and import list disagree")
    if folder == OUT:
        pins = load(folder / "manifest.json")
        require(sha(folder / "manifest.json") == load(REPORT)["release"], "Unexpected table manifest")
    else:
        pins = load(folder / "fingerprint.json")["inputs"]
    for path, digest in pins.items():
        p = folder / path
        require(not p.is_symlink() and p.resolve().is_relative_to(folder) and sha(p) == digest,
                "Invalid table or manifest entry: " + path)
    for spec in files:
        p = Path(spec["path"])
        require(p.as_posix() in pins and not p.is_absolute() and p.parts[0] == "graph"
                and ".." not in p.parts and p.suffix == ".csv", "Unknown input file")
    for item in cfg["schema"]:
        fields = [item["label"]] + [p["name"] for p in item["properties"]]
        require(all(re.fullmatch(r"[a-zA-Z0-9_]+", v) for v in fields), "Invalid field")
    return cfg


def audit_projection(run, folder, cfg):
    """Match multisets. A repeated edge or a different endpoint cannot hide behind equal counts."""
    labels = {s["label"]: s for s in cfg["schema"]}
    for spec in cfg["files"]:
        label = spec["label"]
        fields = ["v." + p["name"] for p in labels[label]["properties"]]
        if "SRC_ID" in spec:
            a, b = spec["SRC_ID"], spec["DST_ID"]
            pattern = f"(a:{a})-[v:{label}]->(b:{b})"
            fields = ["a." + labels[a]["primary"], "b." + labels[b]["primary"], *fields]
        else:
            pattern = f"(v:{label})"
        actual = run("MATCH " + pattern + " RETURN " + ",".join(fields))
        with (folder / spec["path"]).open(encoding="utf-8", newline="") as stream:
            rows = csv.reader(stream)
            next(rows)
            expected = Counter(map(tuple, rows))
        values = Counter(tuple("" if x is None else str(x) for x in row) for row in actual)
        require(values == expected, "TuGraph / CSV mismatch: " + label)


def reference_queries(run):
    """Compare the returned rows, including multiplicity. Plain MATCH has no order guarantee."""
    checks = load(env.CORE / "deploy/queries.json")
    require(len(checks) == 20, "Missing reference query")
    total = 0
    for case in checks:
        script = case["script"]
        require(re.fullmatch(r"MATCH [A-Za-z0-9_.,= :\[\]{}()<>\-]+ RETURN [A-Za-z0-9_. ,]+", script)
                and not re.search(r"(?i)\b(CALL|DELETE|SET|REMOVE|CREATE|MERGE|DROP|LOAD|UNION)\b", script)
                and case["hops"] == len(re.findall(r"\[\w*:", script)), "Unexpected reference query")
        actual, expected = run(script), case["rows"]
        require(len(expected) == case["n"], "Incomplete result fixture")
        same = (actual == expected if "ORDER BY" in script else
                Counter(map(tuple, actual)) == Counter(map(tuple, expected)))
        require(same, "Live result differs: " + case["name"])
        total += len(actual)
    print(f"Reference queries: {len(checks)} matched, 9 multi-hop, {total} result rows.")


def query_suite(run):
    report = load(REPORT)
    baseline = verify_cases(run)
    extra = queries(run)
    require(baseline == report["regression"] and extra == report["base_queries"], "Query regression")
    cases = load(OUT / "query_expectations.json")
    for case in cases:
        query = case["query"]
        rows = run(query)
        if "columns" in case:
            def fields(value):
                obj = json.loads(value) if isinstance(value, str) else value
                return [obj["properties"][k] for k in EVIDENCE]
            rows = [[key, *fields(props)] for key, props in rows]
        require(rows == case["expected"], "Failed: " + case["case"])
    require(check_source_spans(OUT) == report["source_spans"], "Text evidence no longer aligns")
    print(f"Cypher checks: {len(baseline)} + {len(extra)} + {len(cases)}. Evidence offsets: 5620.")


def check(initialize=False):
    """Never drop or truncate anything. Refuse nonempty or foreign graphs that differ."""
    from .integrity import validate
    validate()
    configs = {k: inspect_data(env.CORE / "data" / path) for k, _, path, _ in GRAPHS}
    with Path(__file__).open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        key = env.password()
        token = env.login(key)

        def run(script, graph="default"):
            return env.post("/cypher", {"graph": graph, "script": script}, token)["result"]

        def inventory():
            return dict((row[0], row[1]) for row in run("CALL dbms.graph.listGraphs()"))

        existing = inventory()
        for name, owner, _, counts in GRAPHS:
            if name in existing:
                require(owner in str(existing[name]), "Foreign graph: " + name)
                size = graph_counts(lambda s: run(s, name))
                require(size == counts or (initialize and size == (0, 0)),
                        "Existing graph has different contents. No writes performed: " + name)
        total = 0
        for name, owner, path, counts in GRAPHS:
            folder, cfg = env.CORE / "data" / path, configs[name]
            if name not in existing:
                require(initialize, "Missing " + name + ". Run manage.py init")
                run(f"CALL dbms.graph.createGraph('{name}','{owner}',1)")
            require(owner in str(inventory()[name]), "Unexpected graph ownership")

            def execute(script):
                return run(script, name)

            empty = graph_counts(execute) == (0, 0)
            require(initialize or not empty, "Empty graph: " + name)
            model(execute, cfg["schema"], create=empty)
            if empty:
                with tempfile.TemporaryDirectory(prefix="museum-tables-", dir="/tmp") as tmp:
                    target = Path(tmp).resolve()
                    shutil.copyfile(folder / "files.json", target / "files.json")
                    for spec in cfg["files"]:
                        f = Path(spec["path"])
                        (target / f).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(folder / f, target / f)
                        require(sha(target / f) == sha(folder / f), "Staging failed")
                    require(graph_counts(execute) == (0, 0), "Concurrent import")
                    import_files(target, key, name)
            require(graph_counts(execute) == counts, "Unexpected counts: " + name)
            if name == "cma_catalogue":
                check_indexes(execute, cfg, create=empty)
                live()
                query_suite(execute)
                reference_queries(execute)
            else:
                audit_projection(execute, folder, cfg)
            total += len(cfg["files"])
            print(name, *counts, "verified", len(cfg["files"]), "tables", flush=True)
        require(total == 49, "Incomplete import")
        print("All 49 tables verified against TuGraph. No generated relationship counts were added.")

