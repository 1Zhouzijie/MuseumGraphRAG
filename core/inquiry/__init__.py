"""Text-only collaboration and observation-guided searches for the catalogue."""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
A = ROOT / 'data/dialogue'
B = ROOT / 'data/dialogue_v2'
P = A / 'sample'
CACHE = ROOT / '.runtime/inquiry'
DATA = ROOT / 'data/raw/chinese_art.jsonl.gz'
ARMS = ('Rule13','Agent13','Rule15','Hybrid15','Rule16','Hybrid16')
NAMES = dict(zip(ARMS,('旧版规则','旧版智能体','规则与固定流程','协同与固定流程','规则与动态搜索','协同与动态搜索')))
SPLITS = ('开发','测试')
