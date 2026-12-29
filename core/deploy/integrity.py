"""Local SHA-256 integrity checks, independent of Docker, Python wheels and API keys."""
from hashlib import sha256
import json
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
LOCK = CORE / "gallery/runtime.json"


def digest(p):
    h = sha256()
    with Path(p).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def validate(root=CORE):
    pins = json.loads((root / "gallery/runtime.json").read_bytes())["files"]
    for k, expected in pins.items():
        p = root / k
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(root) or digest(p) != expected:
            raise ValueError(f"Missing or modified runtime input: {k}")
    return pins


def catalogue(root=CORE):
    pins = validate(root)
    data = root / "data/knowledge"
    ref = json.loads((data / "TuGraph.json").read_bytes())
    if ref["release"] != pins["data/knowledge/tugraph/manifest.json"]:
        raise ValueError("Graph manifest changed")
    records = data / "records"
    decision = json.loads((records / "publication.json").read_bytes())
    for name in ("facts", "withheld"):
        key = "data/knowledge/records/" + name + (".jsonl" if name == "facts" else ".json")
        if pins[key] != decision[name + "_sha256"]:
            raise ValueError("Evidence publication mismatch")
    ref["fingerprint"] = digest(root / "data/retrieval/release/published.jsonl")
    return ref

