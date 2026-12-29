"""Adaptive dispatch and verified planning for the frozen Cleveland collection."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
A=ROOT/'data/routing'
P=A/'sample'
B=ROOT/'data/routing_v2'
R=B/'audit'
OLD=ROOT/'data/scheduler'
PREV=OLD/'audit/交付清单.json'
CACHE=ROOT/'.runtime/navigator'
DATA=ROOT/'data/raw/chinese_art.jsonl.gz'
CODE=ROOT/'navigator'
SPLITS=('开发','测试','演示')
ARMS=('Loop18','Auto18','Adaptive19','Repair20')
NAMES=dict(zip(ARMS,('语义解析与确定性调度','自主语义调度','自适应调度','自适应调度与纠错')))
DRAW=P/'作品组锁.json'
SET=P/'问题与参考锁.json'
POLICY=A/'评价协议.json'
FROZEN=B/'执行版本锁.json'
START=B/'测试/启动.json'
DONE=B/'首测指纹.json'
ARCH=B/'旧题回归'
