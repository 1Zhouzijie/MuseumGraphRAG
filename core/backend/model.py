"""Explicit opt-in DeepSeek calls. Ledger units are millionths of a yuan."""
import http.client
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".runtime"
MODEL = "deepseek-flash"
CAP = 3_000_000
# DeepSeek Flash peak prices, all inputs charged as a cache miss for the ceiling.
RATE_IN, RATE_OUT = 2, 8


class Unavailable(Exception):
    pass


def key_from_env():
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not key:
        raise Unavailable("未配置 DEEPSEEK_API_KEY")
    return key


class Flash:
    def __init__(self, key=None, ledger=None):
        self.key = key
        self.path = ledger or STATE / "cost.sqlite3"
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS calls
                (id INTEGER PRIMARY KEY, created INTEGER, stage TEXT, cost INTEGER,
                 tokens_in INTEGER, tokens_out INTEGER, model TEXT, state TEXT)""")

    def budget(self):
        with sqlite3.connect(self.path) as db:
            cost, n, pending = db.execute("""SELECT coalesce(sum(cost),0),count(*),
                coalesce(sum(state='reserved'),0) FROM calls""").fetchone()
        return dict(limit=CAP / 1e6, spent=cost / 1e6, calls=n, pending=pending)

    def reserve(self, stage, amount):
        with sqlite3.connect(self.path, timeout=15) as db:
            db.execute("BEGIN IMMEDIATE")
            cost = db.execute("SELECT coalesce(sum(cost),0) FROM calls").fetchone()[0]
            if cost + amount > CAP:
                raise Unavailable("调用预算不足，停止请求模型")
            return db.execute("""INSERT INTO calls(created,stage,cost,state)
                 VALUES(?,?,?,'reserved')""", (int(time.time()), stage, amount)).lastrowid

    def call(self, stage, system, data, max_tokens, calls):
        if not self.key:
            raise Unavailable("未启用模型")
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(data, ensure_ascii=False, separators=(",", ":"))}]
        payload = json.dumps(dict(model=MODEL, messages=messages, temperature=0,
                                  max_tokens=max_tokens, response_format={"type": "json_object"},
                                  thinking={"type": "disabled"}), ensure_ascii=False).encode()
        # One token per UTF-8 byte plus message overhead, then the hard output limit.
        ceiling = (len(payload) + 512) * RATE_IN + max_tokens * RATE_OUT
        rowid = self.reserve(stage, ceiling)
        conn = http.client.HTTPSConnection("api.deepseek.com", timeout=35)
        try:
            conn.request("POST", "/chat/completions", payload, {
                "Content-Type": "application/json", "Authorization": "Bearer " + self.key})
            response = conn.getresponse()
            raw = response.read(2_000_000)
            if response.status != 200:
                raise Unavailable("模型服务 HTTP %s" % response.status)
            obj = json.loads(raw)
            usage = obj["usage"]
            ins, outs = int(usage["prompt_tokens"]), int(usage["completion_tokens"])
            if ins <= 0 or outs < 0:
                raise ValueError()
            charged = ins * RATE_IN + outs * RATE_OUT
            with sqlite3.connect(self.path) as db:
                db.execute("""UPDATE calls SET tokens_in=?, tokens_out=?,cost=?,model=?,
                        state='settled' WHERE id=?""", (ins, outs, charged, obj["model"], rowid))
            calls.append(dict(stage=stage, model=obj["model"], input=ins, output=outs,
                              cost_upper_cny=charged / 1e6))
            choice = obj["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise Unavailable("模型未完成输出")
            result = json.loads(choice["message"]["content"])
            if not isinstance(result, dict):
                raise ValueError()
            return result
        except (OSError, ValueError, KeyError, TypeError, IndexError, http.client.HTTPException) as exc:
            # Unknown bills stay reserved. Never print raw headers, responses or prompts.
            raise Unavailable("模型请求或返回格式异常（%s）" % type(exc).__name__) from None
        finally:
            conn.close()
