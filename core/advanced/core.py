from backend.phase4 import Studio
from backend.graph import Database
from .cloud import LocalBudget
from .planning import Linker
from .evidence import Sources

class Base(Studio):
    def __init__(self,db=None):
        super().__init__(db or Database('cma_catalogue'),LocalBudget())
        self.sources=Sources(self.passages)
        self.linker=Linker(self.passages)
        self.info.update(phase=8,occurrences=self.sources.size)

