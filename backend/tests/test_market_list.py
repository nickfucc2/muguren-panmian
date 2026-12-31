import asyncio
import time

from app.cache import UpstreamError
from fastapi.testclient import TestClient

from app.main import app
from app.market import Hub, _score_rows, get_market_public_list, get_stock_list, stock_public
import app.market as market


def _sina_row(code: str, name: str, pct: float, amount: float) -> dict:
    symbol = ("sh" if code.startswith("6") else "sz") + code
    return {
        "symbol": symbol,
        "code": code,
        "name": name,
        "trade": "10.00",
        "pricechange": pct / 10,
        "changepercent": pct,
        "settlement": "9.50",
        "open": "9.60",
        "high": "10.20",
        "low": "9.40",
        "amount": amount,
        "turnoverratio": 2.5,
        "nmc": 100000,
        "mktcap": 120000,
        "ticktime": "15:00:00",
    }


def test_market_scope_returns_every_page_not_top_100(monkeypatch):
    pages = {
        1: [_sina_row(f"{600000 + index:06d}", f"股票{index}", 9.5 - index * 0.01, 1_000_000 + index) for index in range(100)],
        2: [_sina_row(f"{600100 + index:06d}", f"续{index}", 1.2, 2_000_000 + index) for index in range(40)],
    }
    requested: list[int] = []

    async def fake_count(hub, node):
        assert node == "hs_a"
        return 140

    async def fake_page(hub, node, page, num, sort):
        requested.append(page)
        assert node == "hs_a"
        assert num == 100
        assert sort == "symbol"
        return list(pages.get(page) or [])

    async def fake_enrich(hub, rows):
        for row in rows:
            row["volume_ratio"] = 1.2

    async def no_pools(hub):
        raise UpstreamError("东方财富", "skip")

    async def fake_contexts(hub, codes, preferred_node):
        assert preferred_node is None
        return {
            code: {
                "industry_pct": 1.5,
                "industry_note": "电子",
                "leader_code": "600000",
                "board_id": "sw1_270000",
                "board_name": "电子",
            }
            for code in codes
        }

    monkeypatch.setattr(market, "_sina_node_count", fake_count)
    monkeypatch.setattr(market, "_sina_page", fake_page)
    monkeypatch.setattr(market, "_enrich_tencent", fake_enrich)
    monkeypatch.setattr(market, "get_pools", no_pools)
    monkeypatch.setattr(market, "_watch_adapt_contexts", fake_contexts)

    async def run():
        hub = Hub()
        try:
            data, _stale = await get_stock_list(hub, node="hs_a", codes=None, scope="market")
        finally:
            await hub.aclose()
        return data

    data = asyncio.run(run())
    assert data["scope"] == "market"
    assert data["name"] == "全市场"
    assert data["truncated"] is False
    assert len(data["items"]) == 140
    assert data["summary"]["count"] == 140
    assert {row["code"] for row in data["items"]} >= {"600000", "600099", "600100", "600139"}
    assert "只取该市场涨幅排序的前 100 只" not in data["slice_note"]
    assert "全部 140" in data["slice_note"]
    assert "申万一级" in data["slice_note"]
    assert sorted(requested) == [1, 2]
    scored = next(row for row in data["items"] if row["code"] == "600000")
    assert scored["compare_board"] == "电子"
    assert scored["compare_pct"] == 1.5
    assert scored["adapt"]["score"] is not None
    assert "相对行业" not in "".join(scored["adapt"]["missing"])
    ranks = {row["code"]: row["amount_rank"] for row in data["items"]}
    assert ranks["600139"] == 1
    assert ranks["600000"] == 140


def test_market_score_matches_same_industry_context_not_slice():
    hub = Hub()
    pools = {"zt": {"rows": []}, "zb": {"rows": []}, "dt": {"rows": []}}
    row = {
        "code": "600000",
        "name": "浦发银行",
        "pct": 3.2,
        "turnover": 2.4,
        "volume_ratio": 1.6,
        "amount": 8.5e8,
        "amplitude": 4.1,
        "float_mv": 2.0e11,
        "price": 10.0,
    }
    board_rows = [dict(row)]
    market_rows = [dict(row), {**row, "code": "000001", "name": "平安银行", "amount": 9.1e8}]
    contexts = {
        "600000": {
            "industry_pct": 1.1,
            "industry_note": "银行",
            "leader_code": "600000",
            "board_id": "sw1_480000",
            "board_name": "银行",
        },
        "000001": {
            "industry_pct": 1.1,
            "industry_note": "银行",
            "leader_code": "600000",
            "board_id": "sw1_480000",
            "board_name": "银行",
        },
    }
    _score_rows(hub, board_rows, pools, 1.1, "银行", "600000", "sw1_480000")
    _score_rows(hub, market_rows, pools, None, None, None, None, contexts=contexts)
    assert board_rows[0]["score"] == market_rows[0]["score"]
    sliced = [dict(row)]
    _score_rows(hub, sliced, pools, None, None, None, None)
    assert sliced[0]["score"] != board_rows[0]["score"]
    assert market_rows[0]["amount_rank"] == 2
    assert market_rows[1]["amount_rank"] == 1


def test_market_member_cache_avoids_repaging(monkeypatch):
    calls = {"pages": 0}

    async def fake_count(hub, node):
        return 2

    async def fake_page(hub, node, page, num, sort):
        calls["pages"] += 1
        if page == 1:
            return [
                _sina_row("600000", "浦发银行", 1.0, 3_000_000),
                _sina_row("000001", "平安银行", 0.5, 4_000_000),
            ]
        return []

    async def fake_enrich(hub, rows):
        return None

    async def no_pools(hub):
        raise UpstreamError("东方财富", "skip")

    async def fake_contexts(hub, codes, preferred_node):
        return {}

    monkeypatch.setattr(market, "_sina_node_count", fake_count)
    monkeypatch.setattr(market, "_sina_page", fake_page)
    monkeypatch.setattr(market, "_enrich_tencent", fake_enrich)
    monkeypatch.setattr(market, "get_pools", no_pools)
    monkeypatch.setattr(market, "_watch_adapt_contexts", fake_contexts)

    async def run():
        hub = Hub()
        try:
            first, _ = await get_stock_list(hub, node="hs_a", codes=None, scope="market")
            hub.store._data.clear()
            second, _ = await get_stock_list(hub, node="hs_a", codes=None, scope="market")
            cached_at = hub.market_members["hs_a"][0]
        finally:
            await hub.aclose()
        return first, second, cached_at

    first, second, cached_at = asyncio.run(run())
    assert len(first["items"]) == 2
    assert len(second["items"]) == 2
    assert calls["pages"] == 1
    assert time.monotonic() - cached_at < 5


def _patch_market_sources(monkeypatch, pages, count):
    requested = {"pages": 0, "enrich": 0}

    async def fake_count(hub, node):
        return count

    async def fake_page(hub, node, page, num, sort):
        requested["pages"] += 1
        return list(pages.get(page) or [])

    async def fake_enrich(hub, rows):
        requested["enrich"] += 1
        for row in rows:
            row["volume_ratio"] = 1.2

    async def no_pools(hub):
        raise UpstreamError("东方财富", "skip")

    async def fake_contexts(hub, codes, preferred_node):
        return {
            code: {
                "industry_pct": 1.5,
                "industry_note": "电子",
                "leader_code": "600000",
                "board_id": "sw1_270000",
                "board_name": "电子",
            }
            for code in codes
        }

    async def no_themes(hub, rows, **kwargs):
        return None

    monkeypatch.setattr(market, "_sina_node_count", fake_count)
    monkeypatch.setattr(market, "_sina_page", fake_page)
    monkeypatch.setattr(market, "_enrich_tencent", fake_enrich)
    monkeypatch.setattr(market, "get_pools", no_pools)
    monkeypatch.setattr(market, "_watch_adapt_contexts", fake_contexts)
    monkeypatch.setattr(market, "attach_stock_themes", no_themes)
    return requested


def test_market_snapshot_reuses_finished_result(monkeypatch):
    pages = {
        1: [
            _sina_row("600000", "浦发银行", 1.0, 3_000_000),
            _sina_row("000001", "平安银行", 0.5, 4_000_000),
        ],
    }
    requested = _patch_market_sources(monkeypatch, pages, 2)

    async def run():
        hub = Hub()
        try:
            first, stale_first = await get_stock_list(hub, node="hs_a", codes=None, scope="market")
            second, stale_second = await get_stock_list(hub, node="hs_a", codes=None, scope="market")
            public, _ = await get_market_public_list(hub, "hs_a")
            snap = hub.market_snaps["hs_a"]
        finally:
            await hub.aclose()
        return first, stale_first, second, stale_second, public, snap

    first, stale_first, second, stale_second, public, snap = asyncio.run(run())
    assert stale_first is False
    assert stale_second is False
    assert requested["pages"] == 1
    assert requested["enrich"] == 1
    assert first["items"][0]["score"] == second["items"][0]["score"]
    assert first["items"][0]["adapt"]["parts"]
    slim = public["items"][0]["adapt"]
    assert slim["score"] == first["items"][0]["score"]
    assert slim["coverage"] == first["items"][0]["adapt"]["coverage"]
    assert "parts" not in slim
    assert "groups" not in slim
    assert "penalties" not in slim
    assert "missing" not in slim
    assert snap["adapt"]["600000"]["parts"]


def test_market_api_serves_slim_cached_snapshot_and_adapt_breakdown():
    adapt = {
        "score": 48.0,
        "coverage": 0.81,
        "parts": [{"id": "excess", "label": "相对行业", "earned": 12, "max": 24, "note": "超额 2.0"}],
        "groups": [{"id": "strength", "label": "相对强度", "earned": 12, "max": 24}],
        "penalties": [{"id": "thin", "label": "成交过小", "points": 5, "note": "成交额低于 2 千万"}],
        "missing": ["相对涨速"],
        "version": "sy-adapt-1",
    }
    row = {
        "code": "600000",
        "name": "浦发银行",
        "price": 10.0,
        "pct": 1.2,
        "change": 0.12,
        "speed": None,
        "turnover": 1.5,
        "volume_ratio": 1.1,
        "amplitude": 2.0,
        "float_mv": 1e11,
        "amount": 3e8,
        "amount_rank": 1,
        "limit_text": None,
        "limit_tag": None,
        "industry_name": "",
        "industry_id": "",
        "theme_tags": [],
        "theme_others": [],
        "market": "sh",
        "st": False,
        "score": 48.0,
        "adapt": adapt,
        "compare_pct": 1.5,
        "compare_board": "银行",
        "compare_leader": True,
        "open": 9.9,
        "high": 10.2,
        "low": 9.8,
        "prev_close": 9.88,
        "time": "15:00:00",
        "vs_open": 1.0,
    }
    public_row = stock_public(row, slim_adapt=True)
    payload = {
        "scope": "market",
        "node": "hs_a",
        "name": "全市场",
        "industry_pct": None,
        "industry_note": None,
        "leader_code": None,
        "truncated": False,
        "slice_note": "覆盖该市场全部 1 只。",
        "summary": {"up": 1, "down": 0, "flat": 0, "vs_open": None, "limit_up": None, "broken": None, "limit_down": None, "count": 1},
        "items": [row],
        "source": "新浪行情 + 腾讯行情",
    }

    with TestClient(app) as client:
        hub = app.state.hub
        hub.market_snaps["hs_a"] = {
            "built_at": time.monotonic(),
            "data": payload,
            "public": {**payload, "items": [public_row]},
            "adapt": {"600000": adapt},
        }
        listed = client.get("/api/stocks?scope=market&node=hs_a")
        assert listed.status_code == 200
        body = listed.json()
        assert body["ok"] is True
        item = body["data"]["items"][0]
        assert item["score"] == 48.0
        assert item["adapt"]["score"] == 48.0
        assert item["adapt"]["coverage"] == 0.81
        assert "parts" not in item["adapt"]
        assert "groups" not in item["adapt"]
        assert "penalties" not in item["adapt"]
        assert "missing" not in item["adapt"]
        assert "notes" not in item["adapt"]

        detail = client.get("/api/adapt?code=600000&scope=market&node=hs_a")
        assert detail.status_code == 200
        breakdown = detail.json()["data"]["adapt"]
        assert breakdown["score"] == 48.0
        assert breakdown["parts"][0]["label"] == "相对行业"
        assert breakdown["groups"][0]["label"] == "相对强度"
        assert breakdown["penalties"][0]["label"] == "成交过小"
        assert breakdown["missing"] == ["相对涨速"]


def test_hub_market_snapshot_is_lazy_and_evicts_when_idle():
    async def run():
        hub = Hub()
        try:
            # 启动时不预埋全市场节点，避免无人查看时在后台重算 5000 股
            assert hub.market_snap_nodes == set()
            hub.market_snaps["hs_a"] = {"built_at": time.monotonic(), "public": {"items": []}, "adapt": {}}
            hub.market_snap_nodes.add("hs_a")
            hub.market_snap_last_access["hs_a"] = time.monotonic() - (market.MARKET_SNAP_EVICT_AFTER + 10)

            removed = hub.sweep_memory()
            assert removed >= 1
            assert "hs_a" not in hub.market_snaps
            assert "hs_a" not in hub.market_snap_nodes

            hub.note_request()
            assert hub.last_request_at > 0
            assert hub._warm_wake.is_set()
        finally:
            await hub.aclose()

    asyncio.run(run())


def test_api_etag_returns_304_on_unchanged_payload():
    with TestClient(app) as client:
        first = client.get("/api/score/spec", headers={"Accept-Encoding": "gzip"})
        assert first.status_code == 200
        etag = first.headers.get("etag")
        assert etag and etag.startswith('W/"')
        assert first.headers.get("cache-control") == "no-cache"

        second = client.get(
            "/api/score/spec",
            headers={"Accept-Encoding": "gzip", "If-None-Match": etag},
        )
        assert second.status_code == 304
        assert second.content == b""

        # /api/health 与 /api/session 带时间戳，不加 ETag
        health = client.get("/api/health")
        assert health.status_code == 200
        assert "etag" not in health.headers

