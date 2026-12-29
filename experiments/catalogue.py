"""One public text view for all retrieval arms. No dependency on the answer key."""
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CORE = ROOT / "core"
RAW = CORE / "data/raw/chinese_art.jsonl.gz"
sys.path.insert(0, str(CORE))
from scripts.clean_text import clean, plain_text


def records():
    with gzip.open(RAW, "rt", encoding="utf-8") as stream:
        return sorted(map(json.loads, stream), key=lambda row: row["id"])


def shows(row):
    return sorted({str(x["id"]) for x in (row["exhibitions"] or {}).get("current") or [] if x.get("id")}, key=int)


def card(row):
    return dict(number=row["accession_number"], title=clean(row["title"])[:100],
                type=clean(row["type"]), date=clean(row["creation_date"]),
                medium=clean(row["technique"]), shows=shows(row),
                description=plain_text(row["description"])[:240],
                did_you_know=plain_text(row["did_you_know"])[:160])


def load(path):
    return json.loads(path.read_bytes())


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
