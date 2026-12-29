"""Per-checkout loopback ports. Credentials live outside the repository."""
import getpass
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time

CORE = Path(__file__).resolve().parents[1]
ROOT = CORE.parent
CACHE = CORE / ".runtime"
CONFIG = json.loads((ROOT / "instance.json").read_bytes())
NAME = CONFIG["instance"]
PORT = CONFIG["database_port"]
HTTP = CONFIG["http_port"]
HOST = "127.0.0.1"
if not re.fullmatch(r"museum-[a-z0-9][a-z0-9-]{0,40}", NAME):
    raise ValueError("Invalid local instance name")
if PORT == HTTP or any(type(p) is not int or not 1024 <= p <= 65535 for p in (PORT, HTTP)):
    raise ValueError("Expected distinct unprivileged ports")
STORE = Path(os.environ.get("MUSEUM_CONFIG_DIR",
             Path.home() / "Library/Application Support/MuseumGraphRAG")).expanduser().resolve()
if STORE.is_relative_to(ROOT):
    raise ValueError("MUSEUM_CONFIG_DIR must be outside this repository")
SECRET = STORE / (NAME + ".admin")
IMAGE = "tugraph/tugraph-runtime-centos7:4.5.0"


def compose(*args, capture=False):
    env = {k: v for k, v in os.environ.items() if k not in
           ("TUGRAPH_PASSWORD", "DEEPSEEK_API_KEY", "MUSEUM_INITIAL_PASSWORD", "COMPOSE_FILE")}
    env["MUSEUM_DB_PORT"] = str(PORT)
    return subprocess.run(
        ["docker", "compose", "--project-name", NAME, "-f", str(ROOT / "compose.yaml"), *args],
        cwd=ROOT, env=env, check=True, text=True, capture_output=capture,
    ).stdout


def container():
    cid = compose("ps", "-q", "tugraph", capture=True).strip()
    if not re.fullmatch(r"[a-f0-9]{12,64}", cid):
        raise SystemExit("Local TuGraph is stopped. Run manage.py up first.")
    bound = subprocess.check_output(["docker", "port", cid, "7070/tcp"], text=True).splitlines()
    if bound != [f"{HOST}:{PORT}"]:
        raise RuntimeError("Unexpected TuGraph port mapping")
    return cid


def post(path, body, token=None):
    """Connect only to this edition's loopback instance, bypassing HTTP proxies."""
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    conn = http.client.HTTPConnection(HOST, PORT, timeout=90)
    try:
        conn.request("POST", path, json.dumps(body).encode("utf-8"), headers)
        res = conn.getresponse()
        if res.status != 200:
            raise RuntimeError(f"TuGraph {path}: HTTP {res.status}")
        obj = json.load(res)
        if not isinstance(obj, dict):
            raise ValueError("Malformed TuGraph reply")
        return obj
    finally:
        conn.close()


def login(key):
    return post("/login", {"user": "admin", "password": key})["jwt"]


def password():
    external = os.environ.get("TUGRAPH_PASSWORD")
    if external:
        return external
    if not SECRET.is_file() or SECRET.is_symlink():
        raise SystemExit("Run manage.py init once, or supply TUGRAPH_PASSWORD for an existing database.")
    info = SECRET.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise SystemExit("Use a private, owner-only credential file.")
    return SECRET.read_text(encoding="utf-8").strip()


def wait_ready():
    import socket
    for attempt in range(90):
        try:
            with socket.create_connection((HOST, PORT), timeout=1):
                pass
            c = http.client.HTTPConnection(HOST, PORT, timeout=2)
            try:
                c.request("GET", "/")
                c.getresponse().read(128)
                return
            finally:
                c.close()
        except (OSError, http.client.HTTPException):
            time.sleep(1)
    raise SystemExit("TuGraph did not become ready in time")


def initialize_login():
    """Only provision a fresh dedicated database. Never change an existing user password."""
    container()
    wait_ready()
    if SECRET.exists() or os.environ.get("TUGRAPH_PASSWORD"):
        login(password())
        return
    initial = os.environ.pop("MUSEUM_INITIAL_PASSWORD", "")
    if not initial:
        if not sys.stdin.isatty():
            raise SystemExit("Interactive initial TuGraph admin password required.")
        initial = getpass.getpass("Initial TuGraph admin password for this fresh image: ")
    token = login(initial)

    def call(query):
        return post("/cypher", dict(graph="default", script=query), token)["result"]

    if {r[0] for r in call("CALL dbms.graph.listGraphs()")} != {"default"}:
        raise SystemExit("A nonempty deployment needs its own TUGRAPH_PASSWORD.")
    # Some image entrypoints set an initial login during installation. A "default
    # password" flag does not identify a fresh volume. Require the exact Compose
    # instance, explicit initial password, single graph, zero rows and zero labels.
    if (call("MATCH (n) RETURN count(n)") != [[0]] or call("CALL db.vertexLabels()")
            or call("CALL db.edgeLabels()")):
        raise SystemExit("Refusing to rotate credentials for a configured database.")
    # No user-controlled text is interpolated into a Cypher expression.
    if not re.fullmatch(r"[a-zA-Z0-9@._!#$%+-]{1,64}", initial):
        raise SystemExit("Use TUGRAPH_PASSWORD for a preconfigured instance.")
    fresh = "Gx9@" + secrets.token_hex(14)
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if STORE.stat().st_uid != os.getuid() or STORE.stat().st_mode & 0o077:
        raise SystemExit("Credential directory must be private (0700).")
    # Keep a recoverable credential if the server responds after a connection loss.
    fd = os.open(SECRET, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(fresh)
        f.flush()
        os.fsync(f.fileno())
    try:
        call(f"CALL dbms.security.changePassword('{initial}','{fresh}')")
    finally:
        login(fresh)
    print("New local admin credential stored outside the checkout with owner-only access.")

