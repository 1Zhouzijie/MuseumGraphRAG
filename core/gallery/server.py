"""Loopback visitor site. Static assets and the public response schema are unchanged."""

import argparse
import os
import signal
import sys
import threading
from pathlib import Path

from conductor.fixed import read, same
from curator.cloud import gateway
from frontier.comparator import high
from frontier.roi import masks
from inquiry.server import PREVIOUS, Gallery, History, ThreadingHTTPServer
from studio.local import worker

from deploy.settings import HTTP
from .assemble import create as assemble

LOCK = Path(__file__).with_name("runtime.json")


def verify():
    pins = read(LOCK)["files"]
    local = {p.name for p in LOCK.parent.glob("*.py")}
    if local != {Path(k).name for k in pins if k.startswith("gallery/")}:
        raise ValueError("应用组件不匹配")
    same(pins)


def create(port, service, history):
    site = ThreadingHTTPServer(("127.0.0.1", port), Gallery)
    try:
        site.engine = service
        site.gate = threading.BoundedSemaphore(3)
        history.parent.mkdir(parents=True, exist_ok=True)
        site.history = History(history)
        return site
    except Exception:
        site.server_close()
        raise


def serve(site):
    print(f"http://127.0.0.1:{site.server_port}/", site.engine.gateway.mode, flush=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        site.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        site.server_close()
        worker.close()
        masks.close()
        high.close()


def main():
    parser = argparse.ArgumentParser(description="在本机运行馆藏问答")
    parser.add_argument("--port", type=int, default=HTTP)
    parser.add_argument("--deepseek", action="store_true", help="启用远程文字模型")
    args = parser.parse_args()
    os.umask(0o077)
    verify()
    service = assemble(gateway("live" if args.deepseek else "local"))
    serve(create(args.port, service, PREVIOUS / "live.sqlite3"))


if __name__ == "__main__":
    main()
