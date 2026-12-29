"""Idempotent writes and fingerprints for visual assets."""
from . import ROOT
from advanced.cloud import save,read
from advanced.setup import filehash
def keep(f,v):
    if not f.exists():save(f,v)
    if read(f)!=v:raise ValueError('已登记内容变化 '+f.name)
def files(paths):return {str(p.relative_to(ROOT)):filehash(p) for p in paths}
