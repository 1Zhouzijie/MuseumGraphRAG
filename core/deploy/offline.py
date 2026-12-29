"""Reproduce the published graph from public inputs in an isolated temporary directory."""
from collections import Counter
import contextlib
import csv
import gzip
import io
import json
from pathlib import Path
import tempfile

from .settings import CORE
from .integrity import catalogue, digest
from .graph import GRAPHS, inspect_data
from scripts import phase3_graph
from scripts import enrich
from scripts.validate_graph import SNAPSHOT, require


def read(path):
    return json.loads(path.read_bytes())


def identity(path, source):
    require(digest(path) == digest(source), "Regeneration differs: " + source.name)


def verify_projections():
    from studio import overlay
    from frontier import regions

    total = 0
    for build, name in [(overlay.fusion, "identity"), (overlay.vision, "vision"), (regions.projection, "regions")]:
        spec, tables = build()
        dest = CORE / "data" / name / "projection"
        cfg = read(dest / "schema.json")
        require(cfg == {"schema": [s for s, _ in spec], "files": [f for _, f in spec]}, name + " schema")
        for _, item in spec:
            label = item["label"]
            with (dest / item["path"]).open(encoding="utf-8", newline="") as stream:
                raw = csv.reader(stream)
                next(raw)
                expected = Counter(map(tuple, raw))
            actual = Counter(tuple(str(x) for x in row) for row in tables[label])
            require(expected == actual, "Projection differs: " + label)
            total += 1
    print(f"Regenerated {total} identity, image and region tables from stored observations.")


def rebuild(tmp):
    from scripts import build_graph, phase3_extract, phase3_publish, phase3_llm
    from studio import fusion, identity as authority

    raw = build_graph.read_snapshot(SNAPSHOT)
    build_graph.check_records(raw)
    first = tmp / "source"
    first.mkdir()
    build_graph.build(raw, first)
    stats = build_graph.validate(first)
    require(stats == read(CORE / "graph/quality.json"), "Raw catalogue validation changed")
    for p in (CORE / "graph").rglob("*"):
        if p.is_file() and p.suffix in (".csv", ".jsonl"):
            identity(first / p.relative_to(CORE / "graph"), p)
    print("Structured graph regenerated from 2645 catalogue records.", flush=True)
    stage = tmp / "curated"
    stage.mkdir()
    enrich.materialize(stage)
    enrich.dump(stage / "quality.json", enrich.verify(stage))
    require(enrich.manifest(stage) == read(enrich.OUT / "manifest.json"), "Curation mismatch")
    print("Curated graph, text fields, aliases and history gate reproduced.", flush=True)
    require(len(phase3_llm.known()) == 1403, "Incomplete description cache")
    folder = tmp / "extracted"
    original = phase3_extract.OUT, phase3_publish.OUT
    try:
        phase3_extract.OUT = phase3_publish.OUT = folder
        with contextlib.redirect_stdout(io.StringIO()):
            phase3_extract.main()
            phase3_publish.main()
    finally:
        phase3_extract.OUT, phase3_publish.OUT = original
    for name in ("mentions.jsonl", "facts.jsonl", "withheld.json", "publication.json"):
        identity(folder / name, phase3_graph.FACTS.parent / name)
    graph = tmp / "catalogue"
    phase3_graph.build(graph, facts_path=folder / "facts.jsonl")
    identity(graph / "manifest.json", phase3_graph.OUT / "manifest.json")
    print("Hybrid extraction reproduced from 110 model batches and deterministic rules.", flush=True)
    generated = json.loads(json.dumps(fusion.context()))
    require(generated == read(fusion.PROFILES), "Alignment profiles changed")
    with contextlib.redirect_stdout(io.StringIO()):
        fusion.run("replay")
        authority.authority_alignment("replay")
    print("Identity decisions, cluster constraints and authority cues reproduced.", flush=True)
    verify_projections()


def verify(full=False):
    state = catalogue()
    with gzip.open(SNAPSHOT, "rt", encoding="utf-8") as f:
        rows = list(map(json.loads, f))
    require(len(rows) == len({r["id"] for r in rows}) == len({r["accession_number"] for r in rows}) == 2645,
            "Incomplete source snapshot")
    total = 0
    for _, _, path, _ in GRAPHS:
        total += len(inspect_data(CORE / "data" / path)["files"])
    require(total == 49, "Incomplete projection data")
    require(phase3_graph.check_source_spans(phase3_graph.OUT) == state["source_spans"], "Broken quotation")
    facts = phase3_graph.FACTS.read_bytes().splitlines(keepends=True)
    withheld = read(phase3_graph.FACTS.parent / "withheld.json")

    def key(row):
        return row["artwork_id"], row["rel"], row["key"]

    blocked = set(map(key, withheld))
    published = [line for line in facts if key(json.loads(line)) not in blocked]
    require((len(facts), len(blocked), len(published)) == (5620, 150, 5470), "Publication scope mismatch")
    require(b"".join(published) == (CORE / "data/retrieval/release/published.jsonl").read_bytes(),
            "Evidence text or publication order changed")
    print("Source 2645 | Tables 49 | Text witnesses 5620 | Eligible 5470 | Withheld 150")
    if full:
        with tempfile.TemporaryDirectory(prefix="museum-build-") as directory:
            rebuild(Path(directory))
        catalogue()
        print("Rebuild verified without importing or modifying the live databases.")

