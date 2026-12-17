"""Shared setup for the offline tests (mock LLM, in-memory repository). Run from the project root: python3 -m pytest -q
Missing language toolchains (node, javac, c++) only skip the checks that need them."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
