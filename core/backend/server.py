"""SQLite dialogue storage and public HTTP routes."""
import datetime
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import secrets
import sqlite3
import threading
from urllib.parse import parse_qsl, urlsplit

SID = re.compile(r"[a-f0-9]{32}")


class History:
    def __init__(self, path):
        self.path = path
        with sqlite3.connect(path) as con:
            con.execute("""CREATE TABLE IF NOT EXISTS turns
                (sid TEXT, seq INTEGER, title TEXT, updated TEXT, body TEXT, PRIMARY KEY(sid,seq))""")
        self.locks = [threading.Lock() for _ in range(127)]

    def sessions(self, keyword=""):
        with sqlite3.connect(self.path) as con:
            records = con.execute("""SELECT sid,max(case when seq=1 then title end),max(updated),count(*)
                FROM turns GROUP BY sid HAVING max(instr(lower(title),lower(?)))>0
                ORDER BY max(updated) DESC""",(keyword,))
            return [dict(id=i,title=t,updated_at=u,turns=n) for i,t,u,n in records]

    def read(self,sid):
        with sqlite3.connect(self.path) as con:
            return [json.loads(row[0]) for row in con.execute(
                "SELECT body FROM turns WHERE sid=? ORDER BY seq",(sid,))]

    def chat(self,engine,sid,question):
        fresh = sid is None
        sid = sid or secrets.token_hex(16)
        with self.locks[int(sid,16) % len(self.locks)]:
            with sqlite3.connect(self.path) as con:
                last = con.execute("SELECT seq,body FROM turns WHERE sid=? ORDER BY seq DESC LIMIT 1",(sid,)).fetchone()
            if not last and not fresh:
                raise LookupError("会话不存在")
            seq,ctx = (last[0]+1,json.loads(last[1])["context"]) if last else (1,{})
            data=engine.answer(question,ctx)
            now=datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")
            data.update(session_id=sid,turn_id=seq,created_at=now)
            with sqlite3.connect(self.path) as con:
                con.execute("INSERT INTO turns VALUES(?,?,?,?,?)",
                            (sid,seq,question,now,json.dumps(data,ensure_ascii=False)))
            return data


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # do not log questions, identifiers or headers

    def send(self,status,data,content_type=None):
        html = isinstance(data,bytes)
        body=data if html else json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", (content_type or ("text/html" if html else "application/json"))+"; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "script-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(body)

    def serve(self, method):
        host = self.headers.get("Host","")
        port = self.server.server_port
        if host not in ("127.0.0.1:"+str(port),"localhost:"+str(port)) or (
                self.headers.get("Origin") not in (None,"http://"+host)):
            return self.send(403, dict(error="仅接受本机同源请求"))
        engine, history = self.server.engine, self.server.history
        url = urlsplit(self.path)
        path = url.path
        if method=="GET":
            if path=="/api/sessions":
                q=dict(parse_qsl(url.query)).get("q","").strip()
                return self.send(200,dict(sessions=history.sessions(q[:360])))
            if re.fullmatch(r"/api/sessions/[0-9a-f]{32}",path):
                sid=path.rsplit("/",1)[1]
                turns=history.read(sid)
                if turns:
                    return self.send(200,dict(session_id=sid,turns=turns))
        if method=="POST" and path=="/api/chat":
            if self.headers.get_content_type()!="application/json":
                return self.send(415,dict(error="仅接受 application/json"))
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=8192:
                    raise ValueError()
                data=json.loads(self.rfile.read(length))
                if not isinstance(data,dict) or set(data)-{"session_id","question"}:
                    raise ValueError()
                sid,q=data.get("session_id"),data.get("question")
                if not isinstance(q,str) or not 1<=len(q.strip())<=360:
                    raise ValueError()
                if sid is not None and (not isinstance(sid,str) or not SID.fullmatch(sid)):
                    raise ValueError()
            except (ValueError,TypeError):
                return self.send(400,dict(error="请提供 1 到 360 字的问题，及可选的有效会话编号。"))
            if not self.server.gate.acquire(timeout=3):
                return self.send(429,dict(error="服务正在处理其他问题，请稍后再试。"))
            try:
                result=history.chat(engine,sid,q.strip())
            except LookupError as err:
                if type(err) is LookupError:
                    return self.send(404,dict(error="会话不存在"))
                raise
            finally:
                self.server.gate.release()
            return self.send(200,result)
        return self.send(404,dict(error="地址或会话不存在"))

    def dispatch(self,method):
        try:
            self.serve(method)
        except (BrokenPipeError,ConnectionResetError):
            return
        except Exception as exc:
            print("request failed:",type(exc).__name__,flush=True)
            self.send(503,dict(error="本轮未能完成检索或保存，请检查本机 TuGraph 服务与会话存储。"))

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")


