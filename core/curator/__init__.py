"""Unified catalogue question service. No project experiments are started on import."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".runtime/curator"
