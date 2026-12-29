"""Synchronize a reviewed shared revision between independent local checkouts. Never uses Git remotes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit
from lock import compute, LOCK

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = {"core", "tools", "tests", "benchmarks"}
TOP = {".gitattributes", ".gitignore", "manage.py", "compose.yaml", "requirements.txt", "requirements-vision.txt"}
MANIFEST = "shared.lock.json"


def signature(values):
    return hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def member(key):
    return audit.allowed(key) and (key in TOP or key.split("/", 1)[0] in FOLDERS)


def inventory(root):
    paths = []
    for key in TOP | FOLDERS:
        p = root / key
        if p.is_symlink():
            raise ValueError(f"Unexpected symlink: {key}")
        if key in TOP:
            if p.exists():
                paths.append(p)
            continue
        if not p.exists():
            continue
        for base, dirs, names in os.walk(p):
            for d in dirs[:]:
                if d in {".runtime", "__pycache__", ".pytest_cache"}:
                    dirs.remove(d)
                elif (Path(base) / d).is_symlink() or d.startswith("."):
                    raise ValueError(f"Unexpected folder: {d}")
            for name in names:
                if name != ".DS_Store":
                    paths.append(Path(base) / name)
    result = {}
    for p in sorted(paths):
        key = p.relative_to(root).as_posix()
        if not member(key) or not p.is_file() or p.is_symlink():
            raise ValueError(f"Unexpected file: {key}")
        result[key] = hashlib.sha256(p.read_bytes()).hexdigest()
    return result


def read_lock(root):
    path = root / MANIFEST
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing or invalid shared manifest")
    lock = json.loads(path.read_bytes())
    if (lock.get("format") != 1 or lock["revision"] != signature(lock["files"]) or
            not all(member(k) for k in lock["files"]) or not isinstance(lock["ancestors"], list)):
        raise ValueError("Invalid shared file list")
    return lock


def compare(actual, expected):
    return sorted(k for k in set(actual) | set(expected) if actual.get(k) != expected.get(k))


def inspect(root, files):
    for k in files:
        issues = audit.screen(k, (root / k).read_bytes())
        if issues:
            raise ValueError(f"Blocked {k}: {', '.join(issues)}")


def record():
    if compute() != json.loads(LOCK.read_bytes()):
        raise ValueError("Review core changes and run tools/lock.py --write first.")
    current = inventory(ROOT)
    if not TOP <= current.keys() or not all((ROOT / d).is_dir() for d in FOLDERS):
        raise ValueError("Incomplete checkout")
    history = []
    if (ROOT / MANIFEST).exists():
        old = read_lock(ROOT)
        if old["files"] == current:
            print("Already recorded:", old["revision"][:16])
            return
        history = old["ancestors"] + [old["revision"]]
    inspect(ROOT, current)
    lock = dict(format=1, revision=signature(current), ancestors=history, files=current)
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".sync-") as temp:
        f = Path(temp) / MANIFEST
        f.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(f, ROOT / MANIFEST)
    print("Recorded", len(current), "files, revision", lock["revision"][:16])


def plan(source, dest, first=False):
    if (source == dest or dest in source.parents or source in dest.parents
            or not (dest / ".git").exists() or not (dest / "instance.json").is_file()):
        raise ValueError("Choose a separate, initialized repository with its own instance.json")
    lock = read_lock(source)
    current = inventory(source)
    if current != lock["files"]:
        raise ValueError("Unrecorded source edits. Review and record them first.")
    actual = inventory(dest)
    if first and not (dest / MANIFEST).exists():
        conflicts = [k for k in actual if current.get(k) != actual[k]]
    else:
        other = read_lock(dest)
        conflicts = compare(actual, other["files"])
        if other["revision"] != lock["revision"] and other["revision"] not in lock["ancestors"]:
            raise ValueError("Divergent or newer shared revision. Merge intentionally in the source first.")
    if conflicts:
        raise ValueError("Peer has local changes. No files written: " + ", ".join(sorted(conflicts)[:8]))
    changed = compare(current, actual)
    if not (dest / MANIFEST).is_file() or (dest / MANIFEST).read_bytes() != (source / MANIFEST).read_bytes():
        changed.append(MANIFEST)
    return lock, actual, changed


def apply(source, dest, first=False):
    lock, old, changed = plan(source, dest, first)
    current = lock["files"]
    if not changed:
        return
    inspect(source, [k for k in changed if k in current])
    with tempfile.TemporaryDirectory(dir=dest, prefix=".sync-") as tmp:
        base = Path(tmp)
        stage, backup = base / "new", base / "previous"
        for k in changed:
            if k not in current and k != MANIFEST:
                continue
            data = (source / k).read_bytes()
            if k == MANIFEST:
                if json.loads(data) != lock:
                    raise ValueError("Concurrent manifest update")
            elif hashlib.sha256(data).hexdigest() != current[k]:
                raise ValueError("Concurrent edit: " + k)
            (stage / k).parent.mkdir(parents=True, exist_ok=True)
            (stage / k).write_bytes(data)
        if inventory(dest) != old:
            raise ValueError("Peer changed during preparation")
        applied = []
        try:
            for k in changed:
                path = dest / k
                if not path.resolve().is_relative_to(dest) or path.is_symlink():
                    raise ValueError("Unsafe destination")
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.exists():
                    (backup / k).parent.mkdir(parents=True, exist_ok=True)
                    os.replace(path, backup / k)
                applied.append(k)
                if (stage / k).exists():
                    os.replace(stage / k, path)
            if inventory(dest) != current or read_lock(dest) != lock:
                raise ValueError("Destination verification failed")
        except BaseException:
            for k in reversed(applied):
                if (backup / k).exists():
                    os.replace(backup / k, dest / k)
                elif (dest / k).exists():
                    os.replace(dest / k, stage / k)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choices = parser.add_mutually_exclusive_group(required=True)
    choices.add_argument("--record", action="store_true", help="Record a reviewed shared revision here")
    choices.add_argument("--check", type=Path, metavar="PEER", help="Check all shared file hashes without writing")
    choices.add_argument("--apply", type=Path, metavar="PEER", help="Apply shared files, keeping personal material separate")
    parser.add_argument("--initialize", action="store_true", help="Allow a new, empty peer")
    args = parser.parse_args()
    if args.initialize and not args.apply:
        parser.error("--initialize requires --apply")
    if args.record:
        return record()
    dest = (args.apply or args.check).resolve()
    if args.apply:
        apply(ROOT, dest, args.initialize)
    lock, _, diff = plan(ROOT, dest)
    if diff:
        for path in diff:
            print("change" if path in lock["files"] or path == MANIFEST else "remove", path)
        raise SystemExit(1)
    print(f"Identical shared revision {lock['revision'][:16]} ({len(lock['files'])} files)")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        raise SystemExit(str(exc))

