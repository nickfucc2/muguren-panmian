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


def test_read_global_snap_falls_back_to_seed(tmp_path, monkeypatch):
    monkeypatch.setattr(market, "GLOBAL_SNAP_PATH", tmp_path / "missing.json")
    loaded = market._read_global_snap()
    assert loaded is not None
    assert loaded["items"]
    assert loaded["items"][0]["name"] == "纳指"


def test_store_seed_stale_survives_cooldown():
    import asyncio
    from app.cache import Store, UpstreamError

    async def main():
        store = Store()
        store.seed_stale("g", {"items": [1]}, stale=60)

        async def boom():
            raise UpstreamError("东方财富外围指数", "上游暂时没有返回")

        # 先失败一次进入 cooldown
        try:
            await store.fetch("g", ttl=0.01, factory=boom, stale=60, prefer_stale=False, fail_cooldown=30)
        except UpstreamError:
            pass
        value, stale = await store.fetch("g", ttl=0.01, factory=boom, stale=60, prefer_stale=True, fail_cooldown=30)
        assert stale is True
        assert value == {"items": [1]}

    asyncio.run(main())
