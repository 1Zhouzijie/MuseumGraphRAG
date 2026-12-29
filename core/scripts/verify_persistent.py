"""TuGraph connection scoped to this deployment."""
from deploy.settings import CORE as PROJECT, HOST, PORT, post

GRAPH = "cma_catalogue"

def connect(password, graph=GRAPH):
    """Log in once and bind the local connection to a catalogue graph."""
    if graph not in (GRAPH, "cma_curated"):
        raise ValueError("未知馆藏图")
    token = post("/login", {"user": "admin", "password": password}).get("jwt")
    if not isinstance(token, str) or not token:
        raise RuntimeError("未取得 TuGraph 登录令牌")

    def query(script):
        body = {"graph": graph, "script": script}
        rows = post("/cypher", body, token).get("result")
        if not isinstance(rows, list) or not all(isinstance(row, list) for row in rows):
            raise ValueError("TuGraph 查询未返回行数组")
        return rows

    return query
