"""Check unignored files, Git index or all reachable Git blobs without printing matched values."""
import argparse
import gzip
import io
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DENY = re.compile(
    r"(?i)(^|/)(?:\.runtime|\.venv|\.git|\.env[^/]*|\.ssh|\.aws|node_modules|__pycache__|"
    r"credentials[^/]*|secrets?[^/]*|personal|private|uploads|sessions|\.DS_Store)(?:/|$)"
    r"|\.(?:pem|pfx|key|token|admin|p12|pkl|log|har|db|sqlite\d*|safetensors|gguf|onnx|pt|whl|dylib|zip|pyc)(?:$|-)"
)
RULES = {
    "private key": rb"-----BEGIN (?:OPENSSH |RSA |EC |DSA |ENCRYPTED )?PRIVATE KEY-----",
    "provider credential": rb"(?<![A-Za-z0-9])(?:sk-[a-zA-Z0-9_-]{20,}|gh[pours]_[a-zA-Z0-9]{28,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[A-Z0-9]{16}|xox[baprs]-[a-zA-Z0-9-]{25,})",
    "authorization": rb"(?i)\bbearer +[a-z0-9_\-+/=.]{21,}",
    "password in URL": rb"(?i)https?://[^\s/:@]{1,54}:[^@\s/]{1,94}@",
    "literal password fallback": rb"""(?i)(?:api[_-]?key|password|passwd|secret)["']\s*\)\s+or\s+["'][^"'$\s{]{7,}["']""",
    "literal API secret": rb"""(?i)(?:api[_-]?key|password|passwd|secret|access[_-]?token)["']?\s*[:=]\s*["'][^"'$\s{]{7,}["']""",
    "local user path": rb"(?i)/(?:Users|home)/[a-z0-9_.-]+/|/(?:private/)?var/folders/|[A-Za-z]:\\Users\\[A-Za-z0-9_.-]+\\",
    "unquoted environment secret": rb"(?im)^[ \t]*(?:export[ \t]+)?(?:[A-Z0-9_]*_)?(?:API_KEY|PASSWORD|ACCESS_TOKEN|TOKEN|SECRET)[ \t]*=[ \t]*[A-Za-z0-9_][A-Za-z0-9_!@#+=./:-]{7,}[ \t]*$",
    "personal identifier": rb"(?<![a-zA-Z0-9.])1[3-9][0-9]{9}(?![a-zA-Z0-9.])|(?<!\d)[1-8]\d{5}(?:19|20)\d{2}[01]\d[0-3]\d\d{3}[\dXx](?!\d)",
    "student number": "(?:学号|student[ _-]?id)[\\s:：]*(?:20)?[0-9]{7,12}".encode("utf-8"),
}
COMPILED = {k: re.compile(v) for k, v in RULES.items()}
TEXT = {".jsonl", ".csv", ".json", ".md", ".py", ".txt", ".yaml", ".yml", ".js", ".css",
        ".html", ".cypher", ".svg", ".toml", ".sh", ".command", ".srt", ".vtt", ".xml", ".rels"}
MEDIA = {".png", ".jpeg", ".jpg", ".gif", ".mp4", ".pdf", ".webp", ".npy"}


def allowed(key):
    path = PurePosixPath(key)
    return bool(key and path.as_posix() == key and not path.is_absolute() and ".." not in path.parts
                and "\\" not in key and not DENY.search(key) and not re.search(r"[\x00-\x1f]", key))


def screen(key, data, depth=0):
    """Report only a category and the relative path. Never expose a discovered credential."""
    if not allowed(key):
        return ["forbidden path"]
    if len(data) > 90 * 1024**2 or depth > 3:
        return ["size or nesting limit"]
    ext = PurePosixPath(key).suffix.lower()
    if ext == ".gz":
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as archive:
            return screen(key[:-3], archive.read(90 * 1024**2 + 1), depth + 1)
    if ext in (".npz", ".docx"):
        issues = []
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(v.file_size for v in archive.infolist()) > 512 * 1024**2:
                return ["archive expansion limit"]
            for item in archive.infolist():
                if not item.is_dir():
                    if ext == ".npz" and not item.filename.endswith(".npy"):
                        issues.append("unexpected vector archive member")
                        continue
                    issues.extend(screen(item.filename, archive.read(item), depth + 1))
        return sorted(set(issues))
    if ext in MEDIA:
        # Binary pattern matching is supplementary. Visually inspect all published screenshots.
        needles = (b"-----BEGIN " + b"PRIVATE KEY-----", b"/" + b"Users/", b"/var/" + b"folders/")
        if any(needle in data for needle in needles):
            return ["binary marker"]
        if ext == ".npy" and (not data.startswith(b"\x93NUMPY") or b"'|O" in data[:160]):
            return ["unexpected array encoding"]
        return []
    if ext not in TEXT and PurePosixPath(key).name not in {".gitignore", ".gitattributes", "Makefile", "LICENSE", "NOTICE", ".rels"}:
        return ["unreviewed extension"]
    data.decode("utf-8-sig")
    return [label for label, rule in COMPILED.items() if rule.search(data)]


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def objects(scope):
    if Path(os.fsdecode(git("rev-parse", "--show-toplevel").strip())).resolve() != ROOT:
        raise SystemExit("Run in this checkout's own Git repository.")
    if scope == "working":
        for item in git("ls-files", "-co", "--exclude-standard", "-z").split(b"\0"):
            if not item:
                continue
            key = os.fsdecode(item)
            p = ROOT / key
            if p.is_symlink() or not p.is_file() or not p.resolve().is_relative_to(ROOT):
                raise SystemExit(f"Non-regular entry: {key}")
            yield key, p.read_bytes()
        return
    pairs = set()
    revisions = [""] if scope == "index" else git("rev-list", "--all").decode().splitlines()
    for commit in revisions:
        raw = git("ls-tree", "-r", "-z", commit) if commit else git("ls-files", "-s", "-z")
        for entry in raw.split(b"\0"):
            if not entry:
                continue
            head, path = entry.split(b"\t", 1)
            fields = head.decode().split()
            if fields[0] not in ("100644", "100755"):
                raise SystemExit("Symlink or nested repository found")
            pairs.add((os.fsdecode(path), fields[2 if commit else 1]))
    with subprocess.Popen(["git", "-C", str(ROOT), "cat-file", "--batch"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as proc:
        for key, oid in sorted(pairs):
            proc.stdin.write((oid + "\n").encode())
            proc.stdin.flush()
            observed, kind, n = proc.stdout.readline().split()
            if observed.decode() != oid or kind != b"blob":
                raise ValueError("Invalid Git object")
            content = proc.stdout.read(int(n))
            if proc.stdout.read(1) != b"\n":
                raise ValueError("Truncated Git object")
            yield key, content
        proc.stdin.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("working", "index", "history"), default="working")
    args = parser.parse_args()
    errors = n = size = 0
    for path, data in objects(args.scope):
        n += 1
        size += len(data)
        issues = screen(path, data)
        if issues:
            errors += 1
            print(path, ", ".join(issues), file=sys.stderr)
    print(f"{args.scope}: {n} file versions, {size:,} bytes, {errors} flagged")
    if errors or not n:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

