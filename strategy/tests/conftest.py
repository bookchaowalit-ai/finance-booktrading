"""
Pytest configuration for test discovery.
"""
import sys
from pathlib import Path

import pytest

# Add /app to sys.path so imports like `from app.polymarket...` work
sys.path.insert(0, str(Path(__file__).parent.parent))


@pytest.fixture(autouse=True)
def _paper_journal_in_tmp(tmp_path, monkeypatch):
    """Paper-bot journal lines from tests go to a temp file, not ./data."""
    monkeypatch.setenv("POLY_JOURNAL_PATH", str(tmp_path / "poly_paper_journal.jsonl"))
