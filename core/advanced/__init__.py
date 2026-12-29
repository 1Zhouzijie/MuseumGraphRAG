"""V5–8 research extension; the sealed v4 source tree stays read-only."""
import os,sys
from pathlib import Path
C=Path(__file__).resolve().parents[1]/'.runtime/advanced'
sys.path.insert(0,str(C/'deps'))
os.environ.setdefault('MPLCONFIGDIR',str(C/'mpl'))
os.environ.setdefault("TOKENIZERS_PARALLELISM","false")
