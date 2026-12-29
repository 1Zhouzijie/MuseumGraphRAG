"""Use only existing source records and the published evidence slice."""
from . import ROOT
from advanced.cloud import save,read,digest
from advanced.setup import filehash
from collections import defaultdict, Counter
import csv,json,re,unicodedata,itertools,gzip
G=ROOT/'data/knowledge/tugraph/graph'
def table(sub,name):
    with (G/sub/(name+'.csv')).open(encoding='utf8',newline='') as f:return list(csv.DictReader(f))
def nodes(name):return {r['id']:r for r in table('vertices',name)}
def edges(name):return table('edges',name)
def facts():return list(map(json.loads,(ROOT/'data/retrieval/release/published.jsonl').read_bytes().splitlines()))
def catalog():
    with gzip.open(ROOT/'data/raw/chinese_art.jsonl.gz') as f:return {r['id']:r for r in map(json.loads,f)}

def normalize(s):
    s=unicodedata.normalize('NFKD',s).casefold()
    return re.sub(r'[^a-z0-9\u3400-\u9fff]+',' ',''.join(c for c in s if not unicodedata.combining(c))).strip()
def exclude_terms():
    return {normalize(r[k]['term']) for r in read(ROOT/'data/knowledge/sample/词对输入.json') for k in ('a','b')}
