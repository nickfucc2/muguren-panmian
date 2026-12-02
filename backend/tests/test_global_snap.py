import json
from pathlib import Path

from app import market


def test_global_snap_roundtrip(tmp_path, monkeypatch):
    snap = tmp_path / "global.json"
    monkeypatch.setattr(market, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(market, "GLOBAL_SNAP_PATH", snap)
    payload = {
        "items": [{"symbol": "NDX", "name": "纳指", "price": 1.0, "pct": 0.5, "change": 0.1}],
        "source": "东方财富",
    }
    market._write_global_snap(payload)
    assert snap.exists()
    loaded = market._read_global_snap()
    assert loaded is not None
    assert loaded["items"][0]["name"] == "纳指"
    assert json.loads(Path(snap).read_text(encoding="utf-8"))["source"] == "东方财富"


def test_read_global_snap_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(market, "GLOBAL_SNAP_PATH", tmp_path / "missing.json")
    assert market._read_global_snap() is None
