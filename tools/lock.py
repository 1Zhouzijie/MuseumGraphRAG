"""Record reviewed changes to the common runtime. Never derive the lock from private runtime files."""
from pathlib import Path
import json
import sys
import os

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "core"
sys.path.insert(0, str(CORE))
from deploy.integrity import digest, LOCK


def inputs():
    for root, dirs, names in os.walk(CORE):
        dirs[:] = [s for s in dirs if not s.startswith(".") and s != "__pycache__"]
        for name in names:
            path = Path(root) / name
            if name.startswith(".") or path.suffix == ".pyc" or path == LOCK:
                continue
            if path.is_symlink() or not path.resolve().is_relative_to(CORE):
                raise ValueError(path)
            yield path


def compute():
    return {"files": {p.relative_to(CORE).as_posix():digest(p) for p in sorted(inputs())}}


if __name__ == "__main__":
    result = compute()
    if sys.argv[1:] == ["--write"]:
        LOCK.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    elif sys.argv[1:] or result != json.loads(LOCK.read_bytes()):
        raise SystemExit("Lock differs. Review your edits, then run python3 tools/lock.py --write")
    print(f"Verified {len(result['files'])} application files.")

