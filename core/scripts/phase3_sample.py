"""Freeze the evaluation units by original description. No extractor imports."""
from pathlib import Path
from collections import Counter
import json, hashlib, random, re, unicodedata
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'data/knowledge'
SOURCE=ROOT/'data/curation/records/evidence.jsonl'
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def save(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    text=json.dumps(obj,ensure_ascii=False,indent=2)+'\n'
    if path.exists() and path.read_text(encoding="utf-8")!=text:
        raise ValueError(f"已冻结的文件不匹配 {path.name}")
    if not path.exists():path.write_text(text,encoding="utf-8")
def source():
    if sha(SOURCE)!='7066fa83a93974880d194a08f497edbd0b5fd3439f0539d684e79d53e9e9946a':raise ValueError('evidence release mismatch')
    rows=sorted(map(json.loads,SOURCE.read_text(encoding="utf-8").splitlines()),key=lambda r:r['id'])
    if len(rows)!=len({r["id"] for r in rows}):raise ValueError('duplicate artwork')
    return rows
def norm(s):return ' '.join(unicodedata.normalize("NFKC",s or '').casefold().split())
