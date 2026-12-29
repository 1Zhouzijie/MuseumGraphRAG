"""Compare live vertices, edges and queries to the frozen catalogue."""
import csv
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]

def verify_tables(query, config=None, directory=PROJECT):
    """Compare every property and every edge endpoint against the local table."""
    if config is None:
        config = json.loads((PROJECT / "schema.json").read_text(encoding="utf-8"))
    labels = {item["label"]: item for item in config["schema"]}
    counts = {}
    for spec in config["files"]:
        label = spec["label"]
        fields = labels[label]["properties"]
        projection = ["v." + field["name"] for field in fields]
        if labels[label]["type"] == "VERTEX":
            pattern = f"(v:{label})"
        else:
            pattern = f"(a:{spec['SRC_ID']})-[v:{label}]->(b:{spec['DST_ID']})"
            projection = ["a.id", "b.id"] + projection
        rows = query("MATCH " + pattern + " RETURN " + ", ".join(projection))
        with (directory / spec["path"]).open(encoding="utf-8", newline="") as stream:
            expected = list(csv.reader(stream))[1:]
        # TuGraph REST returns typed IDs, booleans and null values.
        actual = []
        for row in rows:
            values = ["" if value is None else str(value) for value in row]
            if label == "Artwork":
                index = spec["columns"].index("period_review")
                values[index] = values[index].lower()
            actual.append(values)
        if sorted(actual) != sorted(expected):
            diff = next(iter(set(map(tuple, expected)) - set(map(tuple, actual))), ())
            raise ValueError(f"{label}: CSV {len(expected)}, DB {len(rows)}, first differing key {diff[:2]}")
        counts[label] = len(rows)
    return counts


def verify_cases(query):
    cases = (PROJECT / "schema_checks.cypher").read_text(encoding="utf-8")
    results = []
    for block in cases.strip().split(";"):
        if not block.strip():
            continue
        title, script = block.strip().split("\n", 1)
        print(title, file=sys.stderr)
        rows = query(script)
        results.append({"case": title[3:], "rows": rows})
    r = [case["rows"] for case in results]
    tests = [
        r[0][0][:3] == [149146, "銀槎杯", "1977.7"],
        r[1] == [["朱碧山", "artist", "attributed to", "creators[0]"]],
        r[2][0][0] == "China - Yuan Dynasty" and "Qing dynasty" in r[2][0][1] and r[2][0][3] is True,
        r[3] == [[0]],
        r[4] == [["陶瓷", 468], ["绘画", 279], ["金属工艺", 212]],
        [v[0] for v in r[5]] == [310119, 395234],
        r[6] == [[22133, "董其昌", None, None]],
        r[7][0][:2] == ["1976.60", "1976.60.b"],
        len(r[8]) == 10 and sum(v[1] for v in r[8]) == 61 and r[8][0] == ["绘画", 39],
        r[9] == [["1942.233", "王子乔墨", 2], ["1952.510", "双仙人耳杯", 2], ["1957.48", "官窑圆洗", 2]],
    ]
    for case, valid in zip(results, tests):
        if not valid:
            raise ValueError(case)
    return results


