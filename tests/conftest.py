"""Test setup: run the trading logic offline (no OpenD, account or secrets)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import offline  # noqa: E402

offline.install()
