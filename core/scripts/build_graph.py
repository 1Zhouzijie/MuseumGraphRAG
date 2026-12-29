"""Build the Chinese Art graph tables and evidence from the original CMA snapshot."""

import csv
import fcntl
import json
import re
import sys
import tempfile
from collections import defaultdict
from .clean_text import clean, plain_text
from pathlib import Path

from opencc import OpenCC
from .validate_graph import ROOT, SNAPSHOT, validate

sys.path.insert(0, str(SNAPSHOT.parent))
from prepare import check_records, normalize_term, read_snapshot


SIMPLIFY = OpenCC("t2s")
TYPE_ZH = {
    "Ceramic": "陶瓷", "Painting": "绘画", "Metalwork": "金属工艺", "Print": "版画",
    "Jade": "玉器", "Sculpture": "雕塑", "Glass": "玻璃器", "Miscellaneous": "杂项",
    "Jewelry": "珠宝首饰", "Lacquer": "漆器", "Stone": "石器", "Furniture and woodwork": "家具与木作",
    "Wood": "木器", "Arms and Armor": "兵器与甲胄", "Enamel": "珐琅", "Ivory": "象牙制品",
    "Calligraphy": "书法", "Musical Instrument": "乐器", "Silver": "银器", "Bound Volume": "装订成册作品",
    "Vessels": "器皿", "Coins": "钱币", "Glyptic": "雕刻工艺", "Drawing": "素描与绘图",
}
TERMS = (
    ("type", "ObjectType", "HAS_TYPE"),
    ("technique", "Technique", "USES_TECHNIQUE"),
    ("collection", "Collection", "IN_COLLECTION"),
)
DYNASTY = re.compile(r"\b(Shang|Zhou|Han|Jin|Sui|Tang|Liao|Song|Yuan|Ming|Qing) dynasty\b", re.I)


def simplified(text):
    if re.search(r"[\u3400-\u9fff]", text):
        return SIMPLIFY.convert(text)
    return ""


def period_mismatch(collection, culture):
    """A disagreement between catalogue fields is a review signal, not a redating."""
    group = re.fullmatch(r"China - (\w+) Dynasty", collection)
    if not group or not DYNASTY.search(culture):
        return False
    return not re.search(r"\b" + re.escape(group[1]) + r"\b", culture, re.I)


def artwork_row(record):
    original = clean(record.get("title_in_original_language"))
    culture = " | ".join(clean(term) for term in record["culture"])
    return {
        "id": record["id"], "accession_number": record["accession_number"],
        "title": clean(record["title"]), "title_original": original,
        "title_simplified": simplified(original), "record_type": record["record_type"],
        "cover_accession_number": record.get("cover_accession_number"),
        "creation_date": clean(record["creation_date"]),
        "year_start": record["creation_date_earliest"], "year_end": record["creation_date_latest"],
        "culture": culture, "measurements": clean(record.get("measurements")),
        "tombstone": clean(record["tombstone"]), "description": plain_text(record.get("description")),
        "period_review": period_mismatch(record["collection"], culture),
        "url": record["url"], "updated_at": record["updated_at"],
    }


def creator_row(person):
    original = clean(person.get("name_in_original_language"))
    description = clean(person["description"])
    return {
        "id": person["id"], "name": description.partition(" (")[0],
        "name_original": original, "name_simplified": simplified(original),
        "description": description, "birth_year": person.get("birth_year"),
        "death_year": person.get("death_year"),
    }


def evidence_row(record, artwork):
    # Keep array positions aligned with the API so provenance paths stay reversible.
    result = {key: record.get(key) for key in (
        "id", "accession_number", "url", "updated_at", "record_type", "cover_accession_number",
        "title_in_original_language", "creation_date", "creation_date_earliest", "creation_date_latest",
        "culture", "type", "technique", "collection", "share_license_status",
    )}
    for key in ("title", "title_simplified", "tombstone", "description", "measurements", "period_review"):
        result[key] = artwork[key] if artwork[key] != "" else None
    result["alternate_titles"] = [clean(t) for t in record["alternate_titles"]]
    result["did_you_know"] = plain_text(record.get("did_you_know")) or None
    result["creators"] = [
        {key: person.get(key) for key in ("id", "description", "name_in_original_language",
                                          "role", "qualifier", "extent", "birth_year", "death_year")}
        for person in record["creators"]
    ]
    result["exhibitions"] = {
        group: [dict(item, description=plain_text(item.get("description"))) for item in items]
        for group, items in record["exhibitions"].items()
    }
    result["provenance"] = [
        {"date": item.get("date"), "description": plain_text(item.get("description"))}
        for item in record["provenance"]
    ]
    return result


def add_unique(table, key, row):
    if table.setdefault(key, row) != row:
        raise ValueError(f"Different records for one graph key: {key}")


def build(records, output):
    nodes = defaultdict(dict)
    edges = defaultdict(dict)
    reviews = []
    by_accession = {r["accession_number"]: r for r in records}
    with (output / "evidence.jsonl").open("w", encoding="utf-8") as evidence:
        for record in sorted(records, key=lambda row: row["id"]):
            art = artwork_row(record)
            source = art["id"]
            nodes["Artwork"][source] = art
            evidence.write(json.dumps(evidence_row(record, art), ensure_ascii=False) + "\n")

            def review(reason, field, detail):
                reviews.append([source, art["accession_number"], reason, field, detail, art["url"]])

            def connect(label, target, path, **properties):
                row = {"SRC_ID": source, "DST_ID": target, "source_path": path, **properties}
                add_unique(edges[label], (source, target), row)

            if art["period_review"]:
                review("period_review", "collection / culture / creation_date",
                       " | ".join([record["collection"], art["culture"], art["creation_date"]]))
            for field, label, relation in TERMS:
                term = clean(record[field])
                key = normalize_term(term)
                node = nodes[label].setdefault(key, {"id": key, "name": term})
                if label == "ObjectType":
                    node["name_zh"] = TYPE_ZH[term]
                connect(relation, key, field)

            for i, person in enumerate(record["creators"]):
                path = f"creators[{i}]"
                if person["id"] == 64411 and person["description"] == "others (Chinese)":
                    review("unnamed_group", path, person["description"])
                    continue
                if not person.get("role"):
                    review("missing_role", path + ".role", person["description"])
                add_unique(nodes["Creator"], person["id"], creator_row(person))
                connect("CREDITS_CREATOR", person["id"], path, role=person.get("role"),
                        qualifier=person.get("qualifier"), extent=person.get("extent"))

            for i, show in enumerate(record["exhibitions"]["current"]):
                exhibition = {"id": show["id"], "title": clean(show["title"]),
                              "opening_date": show["opening_date"][:10]}
                add_unique(nodes["Exhibition"], show["id"], exhibition)
                # The tour itinerary can differ between works in the same exhibition.
                connect("EXHIBITED_IN", show["id"], f"exhibitions.current[{i}]",
                        description=plain_text(show["description"]))

            cover = art["cover_accession_number"]
            if cover:
                parent = by_accession.get(cover)
                if parent and parent["record_type"] == "cover" and parent["id"] != source:
                    connect("PART_OF", parent["id"], "cover_accession_number")
                else:
                    review("missing_cover", "cover_accession_number", cover)

    tables = {**nodes, **edges}
    config = json.loads((ROOT / "schema.json").read_text(encoding="utf-8"))
    for spec in config["files"]:
        table = tables[spec["label"]]
        path = output / Path(spec["path"]).relative_to("graph")
        path.parent.mkdir(exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=spec["columns"], lineterminator="\n")
            writer.writeheader()
            for key in sorted(table):
                row = table[key].copy()
                if "period_review" in row:
                    row["period_review"] = str(row["period_review"]).lower()
                writer.writerow(row)
    with (output / "review.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["id", "accession_number", "reason", "field", "detail", "url"])
        writer.writerows(reviews)


