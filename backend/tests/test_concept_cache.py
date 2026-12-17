import asyncio
import time

from app import market
from app.cache import UpstreamError


def _concept_row(index: int, pct: float | None = None) -> dict:
    return {
        "id": f"ths_{300000 + index}",
        "cid": str(300000 + index),
        "platecode": f"{880000 + index}",
        "name": f"概念{index}",
        "kind": "concept",
        "pct": 50 - index if pct is None else pct,
        "pinyin": "",
        "initials": "",
        "source": market.THS_CONCEPT_SOURCE,
        "standard": market.THS_CONCEPT_SOURCE,
        "stat_note": "",
        "level": None,
    }


def test_concept_quote_parses_up_down_and_flat():
    text = 'quotebridge_v2_realhead_48_885525_last({"items":{"37":"48","38":"43","39":"3","199112":"3.43"}})'
    quote = market._concept_quote_from_realhead(text)
    assert quote == {"count": 48, "up": 43, "down": 3, "flat": 2, "pct": 3.43}


def test_concept_board_snap_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(market, "CACHE_DIR", tmp_path)
    items = [_concept_row(index) for index in range(40)]
    market._write_concept_board_snap({"kind": "concept", "source": "同花顺概念", "items": items})
    loaded = market._read_concept_board_snap()
    assert loaded is not None
    assert loaded["items"][0]["name"] == "概念0"
    assert "_sample_codes" not in loaded["items"][0]
    assert len(loaded["items"]) == 40


def test_get_boards_concept_returns_snap_while_refresh_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(market, "CACHE_DIR", tmp_path)
    items = []
    for index in range(40):
        row = _concept_row(index)
        row["name"] = f"旧概念{index}"
        row["up"] = 3
        row["down"] = 1
        row["flat"] = 0
        row["leader_name"] = "龙头"
        items.append(row)
    market._write_concept_board_snap({"kind": "concept", "source": "同花顺概念", "items": items})

    async def slow_payload(_hub, _info):
        await asyncio.sleep(0.35)
        return {
            "kind": "concept",
            "source": "同花顺概念",
            "items": [{**_concept_row(9), "name": "新概念", "pct": 9}],
        }

    monkeypatch.setattr(market, "_concept_board_payload", slow_payload)

    async def main():
        hub = market.Hub()
        try:
            started = time.perf_counter()
            data, stale = await market.get_boards(hub, "concept")
            elapsed = time.perf_counter() - started
            assert elapsed < 0.2
            assert stale is True
            assert data["items"][0]["name"] == "旧概念0"
            assert data["items"][0]["up"] == 3
            await asyncio.sleep(0.5)
            refreshed, refreshed_stale = await market.get_boards(hub, "concept")
            assert refreshed_stale is False
            assert refreshed["items"][0]["name"] == "新概念"
        finally:
            await hub.aclose()

    asyncio.run(main())


def test_cold_concept_board_returns_before_every_quote(tmp_path, monkeypatch):
    monkeypatch.setattr(market, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(market, "CONCEPT_SCREEN", 4)
    catalog = [_concept_row(index) for index in range(45)]

    async def index(_hub):
        return [dict(row) for row in catalog]

    async def quote(_hub, platecode):
        await asyncio.sleep(0.05)
        return {"count": 10, "up": int(platecode[-1]), "down": 1, "flat": 0, "pct": 1.25}

    async def page(_hub, cid, page=1):
        await asyncio.sleep(0.02)
        return ([{"code": "600519", "name": "贵州茅台", "pct": 2.0}], 1)

    async def pools(_hub):
        raise UpstreamError("测", "无")

    monkeypatch.setattr(market, "_load_concept_index", index)
    monkeypatch.setattr(market, "_ths_concept_quote", quote)
    monkeypatch.setattr(market, "_ths_concept_page", page)
    monkeypatch.setattr(market, "get_pools", pools)

    async def main():
        hub = market.Hub()
        try:
            started = time.perf_counter()
            data, stale = await market.get_boards(hub, "concept")
            elapsed = time.perf_counter() - started
            assert stale is False
            assert elapsed < 1.2
            assert len(data["items"]) == 45
            filled = [item for item in data["items"] if item.get("up") is not None]
            assert len(filled) == 4
            assert filled[0]["leader_name"] == "贵州茅台"
            await asyncio.sleep(1.2)
            assert all(item.get("up") is not None for item in data["items"])
            snap = market._read_concept_board_snap()
            assert snap is not None
            assert len(snap["items"]) == 45
            assert all(item.get("up") is not None for item in snap["items"])
        finally:
            await hub.aclose()

    asyncio.run(main())


def test_member_pages_merge_in_page_order(monkeypatch):
    async def page(_hub, _cid, page=1):
        return ([{"code": f"{page:06d}", "name": f"p{page}", "pct": page}], 5)

    monkeypatch.setattr(market, "_ths_concept_page", page)

    async def main():
        hub = market.Hub()
        try:
            rows, truncated, fetched = await market._load_concept_member_pages(hub, "301496", 3)
        finally:
            await hub.aclose()
        assert [row["code"] for row in rows] == ["000001", "000002", "000003"]
        assert truncated is True
        assert fetched == 3

    asyncio.run(main())


def test_fresh_member_snap_skips_upstream(tmp_path, monkeypatch):
    monkeypatch.setattr(market, "CACHE_DIR", tmp_path)
    market._write_concept_members_snap("301496", [{"code": "600519", "name": "贵州茅台"}], False)

    async def page(*_args, **_kwargs):
        raise AssertionError("新鲜快照不应再翻页")

    monkeypatch.setattr(market, "_ths_concept_page", page)

    async def main():
        hub = market.Hub()
        try:
            rows, truncated = await market._ths_concept_members(hub, "301496")
        finally:
            await hub.aclose()
        assert truncated is False
        assert rows[0]["code"] == "600519"

    asyncio.run(main())


def test_stale_member_snap_returns_before_refresh(tmp_path, monkeypatch):
    monkeypatch.setattr(market, "CACHE_DIR", tmp_path)
    market._write_concept_members_snap("301496", [{"code": "600519", "name": "贵州茅台"}], True)
    path = tmp_path / "concept-members-301496.json"
    old = time.time() - 1000
    path.touch()
    import os

    os.utime(path, (old, old))

    async def page(_hub, _cid, page=1):
        await asyncio.sleep(0.25)
        return ([{"code": "000858", "name": "五粮液", "pct": 1}], 1)

    monkeypatch.setattr(market, "_ths_concept_page", page)

    async def main():
        hub = market.Hub()
        try:
            started = time.perf_counter()
            rows, truncated = await market._ths_concept_members(hub, "301496")
            elapsed = time.perf_counter() - started
            assert elapsed < 0.15
            assert truncated is True
            assert rows[0]["code"] == "600519"
            task = hub.ths_member_tasks["ths_301496"]
            await task
            cached = hub.sw_members["ths_301496"]
            assert cached[1][0]["code"] == "000858"
        finally:
            await hub.aclose()

    asyncio.run(main())
