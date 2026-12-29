"""Question interpretation and bounded tool-use experiments on the frozen CMA collection."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
A=ROOT/'data/passages'
B=ROOT/'data/scheduler'
P=A/'questions'
CACHE=ROOT/'.runtime/conductor'
DATA=ROOT/'data/raw/chinese_art.jsonl.gz'
PREV=ROOT/'data/dialogue_v2/audit/交付清单.json'
CODE=ROOT/'conductor'
ARMS=('Rule','Parse17','Loop','Agent18')
NAMES={'Rule':'规则与固定查询','Parse17':'语义解析与固定查询','Loop':'语义解析与规则调度','Agent18':'语义解析与智能体调度'}
SPLITS=('开发','测试')
