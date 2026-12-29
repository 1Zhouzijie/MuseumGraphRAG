"""Download the museum's Chinese Art catalogue or check the bundled snapshot."""

import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import tempfile
import unicodedata
from urllib.parse import urlencode
from urllib.request import urlopen


ENDPOINT = "https://openaccess-api.clevelandart.org/api/artworks/"
SNAPSHOT = Path(__file__).with_name("chinese_art.jsonl.gz")


def read_snapshot(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def check_records(records):
    if not records or any(r.get("department") != "Chinese Art" for r in records):
        raise ValueError("Expected records from the Chinese Art department.")
    for field in ("id", "accession_number", "url"):
        values = [record.get(field) for record in records]
        if not all(values) or len(set(values)) != len(values):
            raise ValueError(f"Missing or duplicated {field}.")


def download():
    records = []
    total = None
    while total is None or len(records) < total:
        params = {"department": "Chinese Art", "limit": 1000, "skip": len(records)}
        with urlopen(f"{ENDPOINT}?{urlencode(params)}", timeout=120) as response:
            page = json.load(response)
        if total is None:
            total = page["info"]["total"]
        if total != page["info"]["total"] or not page["data"]:
            raise ValueError("The catalogue changed or a page is missing. Fetch again.")
        records.extend(page["data"])
    if len(records) != total:
        raise ValueError("Incomplete response.")
    return records


def save_snapshot(records, path):
    check_records(records)
    with tempfile.TemporaryDirectory(dir=path.parent) as staging_dir:
        temporary_path = Path(staging_dir) / "snapshot.gz"
        with temporary_path.open("wb") as stream:
            with gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as out:
                for record in sorted(records, key=lambda item: item["id"]):
                    line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
                    out.write((line + "\n").encode("utf-8"))
        temporary_path.replace(path)


def normalize_term(value):
    text = unicodedata.normalize("NFC", value or "")
    return " ".join(text.split()).casefold()


def report(records):
    check_records(records)
    nodes = defaultdict(set)
    edges = defaultdict(set)
    text_fields = [
        ("ObjectType", "HAS_TYPE", "type"),
        ("Technique", "USES_TECHNIQUE", "technique"),
        ("Collection", "IN_COLLECTION", "collection"),
    ]
    for record in records:
        art_id = record["id"]
        nodes["Artwork"].add(art_id)
        for node_type, relation, field in text_fields:
            key = normalize_term(record.get(field))
            if key:
                nodes[node_type].add(key)
                edges[relation].add((art_id, key))
        exhibitions = (record.get("exhibitions") or {}).get("current") or []
        for node_type, relation, entities in [
            ("Creator", "CREDITS_CREATOR", record.get("creators") or []),
            ("Exhibition", "EXHIBITED_IN", exhibitions),
        ]:
            for entity in entities:
                if entity.get("id"):
                    nodes[node_type].add(entity["id"])
                    edges[relation].add((art_id, entity["id"]))
    stats = {
        "records": len(records),
        "record_types": Counter(r.get("record_type") for r in records),
        "with_chinese_title": sum(bool(r.get("title_in_original_language")) for r in records),
        "with_description": sum(bool(r.get("description")) for r in records),
        "with_creator": sum(bool(r.get("creators")) for r in records),
        "with_structured_exhibition": sum(
            bool((r.get("exhibitions") or {}).get("current")) for r in records
        ),
        "candidate_nodes": {kind: len(keys) for kind, keys in sorted(nodes.items())},
        "candidate_edges": {kind: len(keys) for kind, keys in sorted(edges.items())},
        "candidate_node_total": sum(map(len, nodes.values())),
        "candidate_edge_total": sum(map(len, edges.values())),
    }
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "fetch"])
    parser.add_argument("--path", type=Path, help="A new file outside the locked data directory for fetch")
    args = parser.parse_args()
    if args.command == "fetch":
        if (not args.path or args.path.exists() or args.path.is_symlink()
                or args.path.resolve().is_relative_to(SNAPSHOT.parent) or not args.path.parent.is_dir()):
            parser.error("Pass --path with a new filename in an existing folder outside the snapshot directory")
        records = download()
        save_snapshot(records, args.path)
    else:
        records = read_snapshot(args.path or SNAPSHOT)
    report(records)
