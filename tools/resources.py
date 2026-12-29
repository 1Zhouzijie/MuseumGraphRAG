"""Transfer only the pinned public runtime inputs. No database or session data is copied."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "core/.runtime"
sys.path.insert(0, str(ROOT / "core"))
from deploy.integrity import digest, validate


def resources():
    validate()
    spec = json.loads((ROOT / "core/deploy/assets.json").read_bytes())["weights"]
    photos = json.loads((ROOT / "core/data/images/photos.json").read_bytes())
    for item in photos:
        if item["license"] != "CC0" or type(item["id"]) is not int:
            raise ValueError("Invalid photo manifest")
        name = str(item["id"]) + ("_alt" if "primary" in item else "") + ".jpg"
        spec["advanced/images/" + name] = item["sha256"]
    if len(spec) != 2547:
        raise ValueError("Unexpected resource count")
    return spec


def transfer(src, dest, files):
    if (src.is_symlink() or dest.is_symlink() or not src.is_dir()
            or dest.resolve().is_relative_to(src.resolve()) or src.resolve().is_relative_to(dest.resolve())):
        raise ValueError("Select distinct, non-nested resource directories")
    todo = []
    for key, expected in files.items():
        name = Path(key)
        if name.is_absolute() or ".." in name.parts or not name.name:
            raise ValueError("Invalid asset path")
        for root in (src, dest):
            if (root / name).resolve() != root.resolve() / name:
                raise ValueError("Unexpected symlink in asset path")
        s, t = src / name, dest / name
        if not s.is_file() or digest(s) != expected:
            raise ValueError("Missing or modified source resource: " + key)
        if t.exists():
            if not t.is_file() or digest(t) != expected:
                raise ValueError("Refusing to overwrite an incompatible file: " + key)
            continue
        todo.append((s, t, expected))
    for src_file, target, sha in todo:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            path = Path(temp) / "asset"
            # APFS copy-on-write when available. The destination is an independent file.
            import subprocess
            if (sys.platform != "darwin" or subprocess.run(
                    ["cp", "-cX", str(src_file), str(path)], stderr=subprocess.DEVNULL).returncode):
                shutil.copyfile(src_file, path)
            if path.samefile(src_file) or digest(path) != sha:
                raise ValueError("Resource changed while copying")
            os.link(path, target)
    return len(todo)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export", type=Path, dest="output", help="New external resource directory")
    mode.add_argument("--restore", type=Path, help="External resource directory to read")
    args = parser.parse_args()
    path = args.output or args.restore
    if path.is_symlink() or path.resolve().is_relative_to(ROOT) or ROOT.is_relative_to(path.resolve()):
        parser.error("Choose a directory outside this repository")
    outside = path.resolve()
    if args.output and outside.exists() and (not outside.is_dir() or any(outside.iterdir())):
        parser.error("Choose a new or empty destination to avoid mixing unrelated files")
    files = resources()
    src, dest = (CACHE, outside) if args.output else (outside, CACHE)
    n = transfer(src, dest, files)
    print(f"Verified {len(files)} public resources. Copied {n} files.")
    if args.restore:
        print("Finish installation with python3 manage.py assets --offline")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc))
