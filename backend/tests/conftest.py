"""Keep every test away from the real product-memory file, and from real keys."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import memory


@pytest.fixture(autouse=True)
def isolated_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "PATH", tmp_path / "product_memory.json")
    monkeypatch.delenv("PRODUCT_MEMORY", raising=False)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
