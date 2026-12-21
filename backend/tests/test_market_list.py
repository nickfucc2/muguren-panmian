import asyncio
import time

from app.cache import UpstreamError
from app.market import Hub, _score_rows, get_stock_list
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
