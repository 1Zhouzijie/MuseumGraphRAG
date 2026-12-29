"""Atomic spend reservations for one checkout."""

import sqlite3
import time

from advanced.cloud import Gateway
from backend.model import Flash, Unavailable, key_from_env

CEILING = 15_000_000  # millionths of a yuan, cumulative, not per invocation


class UsageAccount(Flash):
    def budget(self):
        return dict(super().budget(), limit=CEILING / 1e6)

    def reserve(self, stage, amount):
        if type(amount) is not int or amount <= 0:
            raise ValueError("预算参数无效")
        with sqlite3.connect(self.path, timeout=18) as db:
            db.execute("BEGIN IMMEDIATE")
            used = db.execute("SELECT coalesce(sum(cost),0) FROM calls").fetchone()[0]
            if used + amount > CEILING:
                raise Unavailable("累计额度不足，请求未发送")
            return db.execute(
                "INSERT INTO calls(created,stage,cost,state) VALUES(?,?,?,?)",
                (int(time.time()), "v22_" + stage, amount, "reserved"),
            ).lastrowid


def gateway(mode="local", folder=None):
    account = UsageAccount(key_from_env() if mode == "live" else None)
    return Gateway(mode, folder, account)
