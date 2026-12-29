"""Verify the shipped CSVs, source pointers and selected graph paths without a database."""

import csv
import gzip
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "data" / "raw" / "chinese_art.jsonl.gz"
SAMPLES = ROOT / "data" / "source-samples.json"
TERM_FIELDS = {"HAS_TYPE": "type", "USES_TECHNIQUE": "technique", "IN_COLLECTION": "collection"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, strict=True))


def read_tables(output, config=None):
    if config is None:
        config = json.loads((ROOT / "schema.json").read_text(encoding="utf-8"))
    labels = {item["label"]: item for item in config["schema"]}
    tables = {}
    for spec in config["files"]:
        label = spec["label"]
        entity = labels[label]
        fields = {p["name"]: p for p in entity["properties"]}
        columns = list(fields)
        if entity["type"] == "EDGE":
            require([spec["SRC_ID"], spec["DST_ID"]] in entity["constraints"], label)
            columns = ["SRC_ID", "DST_ID"] + columns
        path = output / Path(spec["path"]).relative_to("graph")
        rows = read_csv(path)
        require(rows and list(rows[0]) == columns == spec["columns"], f"Header: {label}")
        require(spec["format"] == "CSV" and spec["header"] == 1, f"Format: {label}")
        require(label not in tables, f"Duplicate file mapping: {label}")
        index = {}
        for row in rows:
            require(list(row) == columns, f"Column count: {label}")
            for name, prop in fields.items():
                value = row[name]
                require(value is not None and "\n" not in value and "\r" not in value, name)
                if not value:
                    require(prop.get("optional"), f"{label}.{name} is required")
                elif prop["type"].startswith("INT"):
                    bits = int(prop["type"][3:]) - 1
                    require(-(2**bits) <= int(value) < 2**bits, name)
                elif prop["type"] == "BOOL":
                    require(value in ("true", "false"), name)
                if name == entity.get("primary") or prop.get("unique"):
                    require(len(value.encode("utf-8")) <= 480, f"Key too long: {name}")
            if entity["type"] == "VERTEX":
                key = row[entity["primary"]]
            else:
                key = (row["SRC_ID"], row["DST_ID"])
            require(key not in index, f"Duplicate {label}: {key}")
            index[key] = row
        tables[label] = index
    require(len(labels) == len(config["schema"]) and set(labels) == set(tables), "Missing label")
    incident = defaultdict(set)
    for label, entity in labels.items():
        if entity["type"] == "EDGE":
            src, dst = entity["constraints"][0]
            for a, b in tables[label]:
                require(a in tables[src] and b in tables[dst], f"Dangling edge {label}: {a}, {b}")
                incident[src].add(a)
                incident[dst].add(b)
    for label, keys in incident.items():
        require(keys == set(tables[label]), f"Isolated vertex: {label}")
    return tables, labels


def normalized(value):
    return " ".join(unicodedata.normalize("NFC", value).split()).casefold()


def check_record(row, evidence, tables, by_number):
    key = str(row["id"])
    art = tables["Artwork"][key]
    for field in ("id", "url", "accession_number", "updated_at", "record_type", "creation_date"):
        require(row[field] == evidence[field] and str(row[field]) == art[field], f"{key}: {field}")
    require(row["url"].endswith("/" + art["accession_number"]), f"Source URL: {key}")
    require(int(art["year_start"]) == row["creation_date_earliest"] <=
            row["creation_date_latest"] == int(art["year_end"]), f"Date range: {key}")
    require(art["description"] == (evidence["description"] or ""), f"Description: {key}")
    require(bool(art["description"]) == bool(row.get("description")), f"Text lost: {key}")
    require(not re.search(r"</?[a-zA-Z][^>]*>", art["description"]), f"HTML: {key}")
    require(len(row["provenance"]) == len(evidence["provenance"]), f"Provenance: {key}")
    require(len(row["exhibitions"]["legacy"]) == len(evidence["exhibitions"]["legacy"]), key)
    for label, field in TERM_FIELDS.items():
        term = normalized(row[field])
        require(tables[label][key, term]["source_path"] == field and evidence[field] == row[field], key)
    for i, person in enumerate(row["creators"]):
        require(evidence["creators"][i]["id"] == person["id"], key)
        if person["id"] == 64411:
            require(person["description"] == "others (Chinese)", key)
            continue
        edge = tables["CREDITS_CREATOR"][key, str(person["id"])]
        require(edge["source_path"] == f"creators[{i}]", key)
        for field in ("role", "qualifier", "extent"):
            require(edge[field] == (person.get(field) or ""), f"{key}: {field}")
    for i, show in enumerate(row["exhibitions"]["current"]):
        entry = evidence["exhibitions"]["current"][i]
        edge = tables["EXHIBITED_IN"][key, str(show["id"])]
        require(edge["source_path"] == f"exhibitions.current[{i}]" and entry["id"] == show["id"], key)
        require(edge["description"] == entry["description"], key)
    cover = row["cover_accession_number"]
    if cover in by_number:
        parent = by_number[cover]
        require(parent["record_type"] == "cover" and parent["id"] != row["id"], key)
        require(tables["PART_OF"][key, str(parent["id"])]["source_path"] == "cover_accession_number", key)


def check_samples(tables, evidence):
    samples = json.loads(SAMPLES.read_text(encoding="utf-8"))
    credits = defaultdict(set)
    shows = defaultdict(set)
    for source, target in tables["CREDITS_CREATOR"]:
        credits[source].add(int(target))
    for source, target in tables["EXHIBITED_IN"]:
        shows[source].add(int(target))
    for sample in samples:
        key = str(sample["id"])
        require(tables["Artwork"][key]["accession_number"] == sample["accession_number"], key)
        for label, field in TERM_FIELDS.items():
            require((key, normalized(sample[field])) in tables[label], f"Sample {key}: {field}")
        require({c["id"] for c in evidence[key]["creators"]} == set(sample["creator_ids"]), key)
        require(credits[key] == set(sample["creator_ids"]) - {64411}, f"Sample {key}: creators")
        require(shows[key] == set(sample["exhibition_ids"]), f"Sample {key}: exhibitions")

    common = shows["149146"] & shows["130130"]
    require(common == {310119, 395234}, "Unexpected shared exhibitions")
    require(credits["135964"] & credits["149791"] == {22133}, "Dong Qichang link")
    require(tables["Artwork"]["149146"]["title_simplified"] == "银槎杯", "Title lookup")
    require(tables["CREDITS_CREATOR"]["149146", "22729"]["qualifier"] == "attributed to", "Attribution")
    require(tables["Artwork"]["130130"]["period_review"] == "true", "Dating discrepancy")
    require(not credits["154719"] and not shows["154719"], "Unsubstantiated relation")
    ranks = []
    for key, art in tables["Artwork"].items():
        if key == "149146" or art["record_type"] != "object":
            continue
        score = len(shows[key] & shows["149146"])
        if score:
            ranks.append((-score, art["accession_number"]))
    top = [number for _, number in sorted(ranks)[:3]]
    require(top == ["1942.233", "1952.510", "1957.48"], "Related-work ranking")
    return {"targeted_records_checked": len(samples), "shared_exhibition_ids": sorted(common),
            "shared_creator_id": 22133, "related_object_accessions": top}


def validate(output):
    tables, labels = read_tables(output)
    with gzip.open(SNAPSHOT, "rt", encoding="utf-8") as stream:
        raw = [json.loads(line) for line in stream]
    with (output / "evidence.jsonl").open(encoding="utf-8") as stream:
        rows = [json.loads(line) for line in stream]
    evidence = {str(r["id"]): r for r in rows}
    by_number = {r["accession_number"]: r for r in raw}
    require(len(raw) == len(rows) == len(evidence) == len(by_number) == len({r["url"] for r in raw}),
            "Duplicate/missing source, accession number, evidence or URL")
    require(set(evidence) == set(tables["Artwork"]) == {str(r["id"]) for r in raw}, "Mismatched IDs")
    for row in raw:
        check_record(row, evidence[str(row["id"])], tables, by_number)

    nodes = {k: len(tables[k]) for k, v in labels.items() if v["type"] == "VERTEX"}
    edges = {k: len(tables[k]) for k, v in labels.items() if v["type"] == "EDGE"}
    expected = {label: len(raw) for label in TERM_FIELDS}
    expected["CREDITS_CREATOR"] = sum(len({c["id"] for c in r["creators"]} - {64411}) for r in raw)
    expected["EXHIBITED_IN"] = sum(len({s["id"] for s in r["exhibitions"]["current"]}) for r in raw)
    expected["PART_OF"] = sum(r["cover_accession_number"] in by_number for r in raw)
    require(expected == edges, "Source and edge counts disagree")
    require(len(nodes) >= 5 and len(edges) >= 5 and len(raw) >= 2000, "Scale by label/record")
    require(sum(nodes.values()) >= 1000 and sum(edges.values()) >= 2000, "Scale by node/edge")
    reviews = read_csv(output / "review.csv")
    flagged = {k for k, a in tables["Artwork"].items() if a["period_review"] == "true"}
    require(flagged == {r["id"] for r in reviews if r["reason"] == "period_review"}, "Review list")
    return {
        "snapshot_sha256": hashlib.sha256(SNAPSHOT.read_bytes()).hexdigest(),
        "records": len(raw), "record_types": dict(Counter(r["record_type"] for r in raw)),
        "node_count": sum(nodes.values()), "vertices": nodes,
        "edge_count": sum(edges.values()), "edges": edges,
        "evidence_rows": len(evidence),
        "original_titles": sum(bool(r.get("title_in_original_language")) for r in raw),
        "simplified_lookup_titles": sum(bool(a["title_simplified"]) for a in tables["Artwork"].values()),
        "with_description": sum(bool(r.get("description")) for r in raw),
        "with_creator": sum(bool(r["creators"]) for r in raw),
        "with_structured_exhibition": sum(bool(r["exhibitions"]["current"]) for r in raw),
        "legacy_exhibitions_evidence_only": sum(len(r["exhibitions"]["legacy"]) for r in raw),
        "provenance_entries": sum(len(r["provenance"]) for r in raw),
        "review_reasons": dict(Counter(r["reason"] for r in reviews)),
        "confirmed_source_paths": sum(edges.values()),
        "checks": check_samples(tables, evidence),
    }


if __name__ == "__main__":
    directory = ROOT / "graph"
    result = validate(directory)
    require(result == json.loads((directory / "quality.json").read_text(encoding="utf-8")), "Outdated report")
    print(json.dumps(result, indent=2, ensure_ascii=False))
