"""Read the packaged catalogue lock and compare every live graph property."""
from . import phase3_graph as graph
from .enrich import load
from .validate_graph import ROOT, read_tables, require
from .verify_tugraph import verify_tables
import json
import re


def verify(root=ROOT):
    from deploy.integrity import catalogue
    return catalogue(root)


def live():
    """只允许内置 MATCH 和读取标签、属性及索引的四种元数据过程。"""
    cfg = load(graph.OUT / "schema.json")
    tables, labels = read_tables(graph.OUT / "graph", cfg)
    report = load(graph.REPORT)
    db = graph.Database(graph.NAME)
    totals = db.totals()
    require(totals == [report["nodes"], report["relations"]] == [6577, 20882], "实库图规模有变")

    def metadata(script):
        require(re.fullmatch(r"CALL db\.(?:(?:vertexLabels|edgeLabels|indexes)\(\)|"
                             r"getLabelSchema\('(?:vertex|edge)','[A-Za-z_]+'\))", script), "非只读元数据操作")
        return db.run(script)

    graph.phase1.model(metadata, cfg["schema"], create=False)
    indexes = graph.phase1.check_indexes(metadata, cfg, create=False)
    require(indexes == report["indexes"], "图索引不一致")

    def query(script):
        if not script.endswith(", v.start"):
            return db.query(script)
        # TuGraph 4.5 将 start 视作保留字，取完整边对象以保留偏移及嵌套引号。
        pattern = script.split(" RETURN ", 1)[0]
        results = []
        for a, b, edge in db.query(pattern + " RETURN a.id,b.id,v"):
            props = (json.loads(edge) if isinstance(edge, str) else edge)["properties"]
            require(set(props) == set(graph.EVIDENCE), "文本边缺少证据属性")
            results.append([a, b, *(props[k] for k in graph.EVIDENCE)])
        return results

    rows = verify_tables(query, cfg, graph.OUT)
    require(rows == report["rows"] == {k: len(v) for k, v in tables.items()} and len(rows) == 28,
            "实库全属性核对不完整")
    require(totals == db.totals() == [sum(rows[k] for k, v in labels.items() if v["type"] == kind)
                                     for kind in ("VERTEX", "EDGE")], "实库点边总数不符")
    return dict(database=db.graph, nodes=totals[0], relations=totals[1], rows=rows, indexes=indexes,
                vertex_labels=sum(v["type"] == "VERTEX" for v in labels.values()),
                edge_labels=sum(v["type"] == "EDGE" for v in labels.values()),
                comparison="逐标签校验属性定义，全部行按端点与全部属性排序后和 CSV 比较，保留重复行")


