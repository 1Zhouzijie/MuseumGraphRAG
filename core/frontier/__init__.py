"""Additional retrieval and verification modules for the museum workbench."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
A=ROOT/'data/reasoning'
B=ROOT/'data/regions'
CACHE=ROOT/'.runtime/frontier'
VIEWS=CACHE/'views'
SAFE=B/'sample'
