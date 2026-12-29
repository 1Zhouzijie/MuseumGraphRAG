#!/usr/bin/env python3
"""Manage one checkout. Run 'python3 manage.py --help' to see all operations."""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
CORE = ROOT / "core"
ENV = CORE / ".runtime/python"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("up", "stop", "init", "verify-db", "assets", "verify-assets",
                                         "serve", "check", "rebuild", "smoke", "replay", "test"))
    parser.add_argument("--deepseek", action="store_true", help="Opt in to remote text planning and generation.")
    parser.add_argument("--port", type=int, help="Override the local web port for serve.")
    parser.add_argument("--offline", action="store_true", help="Never download missing resources.")
    parser.add_argument("--history", action="store_true", help="Replay the five historical suites as well.")
    parser.add_argument("--compare", action="store_true", help="Include the modular comparison controller.")
    args = parser.parse_args()
    if args.action != "replay" and (args.history or args.compare):
        parser.error("--history and --compare apply only to replay")
    if args.action != "serve" and (args.deepseek or args.port is not None):
        parser.error("--deepseek and --port apply only to serve")
    if args.port is not None and not 1024 <= args.port <= 65535:
        parser.error("Use an unprivileged port")
    if not __debug__:
        parser.error("Python assertions must be enabled")
    os.umask(0o077)
    sys.dont_write_bytecode = True
    if args.action not in ("up", "stop", "init", "verify-db", "check", "test"):
        if Path(sys.prefix).resolve() != ENV.resolve():
            python = ENV / "bin/python"
            if not python.is_file():
                parser.error("Install the environments with tools/install.py first")
            os.execv(python, [str(python), "-I", "-B", str(ROOT / "manage.py"), *sys.argv[1:]])
    if not args.deepseek:
        os.environ.pop("DEEPSEEK_API_KEY", None)
    if args.action != "init":
        os.environ.pop("MUSEUM_INITIAL_PASSWORD", None)
    os.chdir(CORE)
    sys.path.insert(0, str(CORE))
    from deploy import settings
    if args.action == "up":
        settings.compose("up", "-d", "--pull", "never" if args.offline else "missing")
        settings.container()
        settings.wait_ready()
        print(f"TuGraph ready on 127.0.0.1:{settings.PORT}")
    elif args.action == "stop":
        settings.compose("stop")
    elif args.action in ("init", "verify-db"):
        if args.action == "init":
            settings.initialize_login()
        from deploy.graph import check
        check(args.action == "init")
    elif args.action in ("assets", "verify-assets"):
        from deploy.assets import prepare
        prepare(install=args.action == "assets", online=args.action == "assets" and not args.offline)
    elif args.action == "serve":
        if args.deepseek and not os.getenv("DEEPSEEK_API_KEY", "").strip():
            parser.error("Set DEEPSEEK_API_KEY for --deepseek or use local mode")
        from gallery import server
        sys.argv = ["gallery.server", "--port", str(args.port or settings.HTTP)]
        if args.deepseek:
            sys.argv.append("--deepseek")
        server.main()
    else:
        sys.path.insert(1, str(ROOT))
        if args.action in ("check", "rebuild"):
            from deploy.offline import verify
            verify(args.action == "rebuild")
        elif args.action == "smoke":
            from tests.integration import smoke
            smoke()
        elif args.action == "replay":
            from benchmarks.replay import replay
            replay(history=args.history, compare=args.compare)
        elif args.action == "test":
            import unittest
            suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
            if not suite.countTestCases() or not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
                raise SystemExit(1)


if __name__ == "__main__":
    main()

