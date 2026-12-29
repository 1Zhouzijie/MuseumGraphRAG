"""Exercise the actual HTTP service against this checkout's own TuGraph database."""
from pathlib import Path
import base64
import hashlib
import http.client
import json
import sys
import tempfile
import threading


def smoke():
    unexpected = []

    def guard(event, args):
        if event == "socket.connect" and isinstance(args[1], tuple):
            if args[1][0] not in ("127.0.0.1", "::1"):
                unexpected.append("network")
                raise RuntimeError("Unexpected external connection")
        if event == "open" and isinstance(args[0], str):
            p = Path(args[0]).resolve()
            if "benchmarks" in p.parts:
                unexpected.append("benchmark")
                raise RuntimeError("Unexpected benchmark dependency")

    sys.addaudithook(guard)
    from advanced.images import image_path
    from gallery import server
    from inquiry.server import FILES

    data = json.loads(Path(__file__).with_name("http.json").read_bytes())
    server.verify()
    engine = server.assemble(server.gateway())
    assert not engine.gateway.enabled
    print("Graph, local models and retrieval ready.", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / "tour.sqlite3"
        site = server.create(0, engine, store)
        thread = threading.Thread(target=site.serve_forever, daemon=True)
        thread.start()

        def visit(url, body=None, expected=200, **headers):
            h = http.client.HTTPConnection("127.0.0.1", site.server_port, timeout=360)
            try:
                if body is None:
                    h.request("GET", url, headers=headers)
                else:
                    h.request("POST", url, json.dumps(body), {"Content-Type": "application/json", **headers})
                resp = h.getresponse()
                content = resp.read()
                assert resp.status == expected, (url, resp.status, content[:130])
                return content
            finally:
                h.close()

        try:
            checks = {}
            for route, (name, _) in FILES.items():
                assert visit(route) == Path("inquiry/static", name).read_bytes()
            for route in ["/api/health", "/api/graph", "/review", "/.env", "/benchmarks", "/../.git/config"]:
                visit(route, expected=404)
            visit("/", expected=403, Origin="https://invalid.example")
            visit("/api/photo", {"image": "invalid"}, expected=400)
            for key, qs in data["questions"].items():
                body = {}
                for n, question in enumerate(qs, 1):
                    body["question"] = question
                    result = json.loads(visit("/api/chat", body))
                    assert result["turn"] == n and result["sources"], key
                    assert not {"cypher", "planner", "budget", "model", "trace"}.intersection(result)
                    body["session_id"] = result["session_id"]
                history = json.loads(visit("/api/sessions/" + body["session_id"]))
                assert history["turns"][-1] == result
                checks[key] = {"turns": n, "sources": len(result["sources"]), "passages": result["passages"]}
                assert checks[key] == data["expected"][key], key
                print("Verified", key, n, "turn(s), sources and session history", flush=True)
            for key, question in data["extra"].items():
                out = engine.answer(question)
                assert out["ids"] and not out["model"]["calls"], key
                checks[key] = {"status": out["status"], "ids": out["ids"][:5], "reads": len(out["cypher"])}
                assert checks[key] == data["expected"][key], (key, checks[key])
                print("Verified", key, checks[key], flush=True)
            photo = data["photo"]
            raw = image_path(photo["id"]).read_bytes()
            assert hashlib.sha256(raw).hexdigest() == photo["sha256"]
            code = base64.b64encode(raw).decode()
            result = json.loads(visit("/api/photo", {"image": code}))
            assert result["sources"][0]["number"] == photo["number"]
            saved = site.history.read(result["session_id"])[0]
            assert saved["visual_lab"]["no_network"] and not saved["model"]["calls"]
            assert raw not in store.read_bytes() and code.encode() not in store.read_bytes()
            checks["photo"] = {"number": photo["number"], "hits": len(result["sources"]), "reads": len(saved["cypher"])}
            assert data["expected"] == checks, checks["photo"]
            assert not unexpected
            print("Passed 8 groups including local photo search. No cloud requests or retained upload.")
        finally:
            site.shutdown()
            thread.join(8)
            site.server_close()
            server.worker.close()
            server.masks.close()
            server.high.close()

