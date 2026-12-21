import asyncio
import time

from app.cache import UpstreamError
from app.market import Hub, _enrich_tencent, _score_rows, get_stock_list
from app.tape import Tape


def _quote_text(**overrides) -> str:
    fields = [""] * 60
    fields[1] = overrides.get("name", "拓尔思")
    fields[2] = overrides.get("code", "300229")
    fields[3] = str(overrides.get("price", 14.64))
    fields[4] = str(overrides.get("prev", 12.20))
    fields[5] = str(overrides.get("open", 12.39))
    fields[30] = "20261221133236"
    fields[31] = str(overrides.get("change", 2.44))
    fields[32] = str(overrides.get("pct", 20.00))
    fields[33] = str(overrides.get("high", 14.64))
    fields[34] = str(overrides.get("low", 12.30))
    fields[37] = str(overrides.get("amount_wan", 115173))
    fields[38] = "" if overrides.get("turnover", 9.49) is None else str(overrides.get("turnover", 9.49))
    fields[43] = str(overrides.get("amplitude", 19.18))
    fields[44] = "" if overrides.get("float_yi", 127.81) is None else str(overrides.get("float_yi", 127.81))
    fields[45] = str(overrides.get("total_yi", 127.90))
    fields[49] = str(overrides.get("volume_ratio", 7.21))
    fields[57] = str(overrides.get("amount_wan", 115173))
    symbol = overrides.get("symbol", "sz300229")
    return f'v_{symbol}="' + "~".join(fields) + '";'


def test_enrich_fills_missing_concept_quote_fields(monkeypatch):
    async def fake_request(hub, url, params, timeout, source, prefer="utf-8"):
        assert "qt.gtimg.cn" in url
        return _quote_text()

    monkeypatch.setattr("app.market._request", fake_request)
    row = {
        "code": "300229",
        "name": "拓尔思",
        "price": None,
        "pct": None,
        "change": None,
        "amount": None,
        "turnover": None,
        "float_mv": None,
        "total_mv": None,
        "amplitude": None,
        "volume_ratio": None,
        "open": None,
    }

    async def run():
        hub = Hub()
        try:
            await _enrich_tencent(hub, [row])
        finally:
            await hub.aclose()

    asyncio.run(run())
    assert row["price"] == 14.64
    assert row["pct"] == 20.0
    assert row["turnover"] == 9.49
    assert abs(row["amount"] - 115173 * 10000) < 1
    assert row["float_mv"] == 127.81 * 1e8
    assert row["volume_ratio"] == 7.21
    assert row["amplitude"] == 19.18
    assert row["open"] == 12.39


def test_enrich_leaves_blank_when_tencent_has_no_turnover(monkeypatch):
    async def fake_request(hub, url, params, timeout, source, prefer="utf-8"):
        return _quote_text(turnover=None, float_yi=None)

    monkeypatch.setattr("app.market._request", fake_request)
    row = {
        "code": "300229",
        "name": "拓尔思",
        "price": None,
        "amount": None,
        "turnover": None,
        "float_mv": None,
        "volume_ratio": None,
        "amplitude": None,
    }

    async def run():
        hub = Hub()
        try:
            await _enrich_tencent(hub, [row])
        finally:
            await hub.aclose()

    asyncio.run(run())
    assert row["turnover"] is None
    assert row["float_mv"] is None
    assert row["amount"] is not None


def test_enrich_refreshes_stale_price_but_keeps_existing_turnover(monkeypatch):
    async def fake_request(hub, url, params, timeout, source, prefer="utf-8"):
        return _quote_text(price=16.12, pct=13.44, change=1.91, turnover=16.54)

    monkeypatch.setattr("app.market._request", fake_request)
    row = {
        "code": "300229",
        "name": "绿盟科技",
        "price": 16.05,
        "pct": 12.95,
        "change": 1.84,
        "turnover": 15.10,
        "amount": 2.0e9,
        "float_mv": 1.3e10,
        "volume_ratio": 2.05,
        "amplitude": 16.75,
        "open": 14.70,
    }

    async def run():
        hub = Hub()
        try:
            await _enrich_tencent(hub, [row])
        finally:
            await hub.aclose()

    asyncio.run(run())
    assert row["price"] == 16.12
    assert row["pct"] == 13.44
    assert row["turnover"] == 15.10
    assert row["amount"] == 2.0e9
    assert row["float_mv"] == 1.3e10


def test_concept_list_fills_amount_rank_and_does_not_mutate_member_cache(monkeypatch):
    import app.market as market

    members = [
        {
            "code": "300229",
            "name": "拓尔思",
            "price": None,
            "pct": None,
            "amount": None,
            "turnover": None,
            "float_mv": None,
            "volume_ratio": None,
            "amplitude": None,
        },
        {
            "code": "300369",
            "name": "绿盟科技",
            "price": None,
            "pct": None,
            "amount": None,
            "turnover": None,
            "float_mv": None,
            "volume_ratio": None,
            "amplitude": None,
        },
    ]

    async def fake_members(hub, cid, max_pages=None):
        hub.member_origin[f"ths_{cid}"] = "hithink"
        hub.sw_members[f"ths_{cid}"] = (time.monotonic(), members, False, 1)
        return members, False

    async def fake_request(hub, url, params, timeout, source, prefer="utf-8"):
        parts = []
        if "300229" in url:
            parts.append(_quote_text())
        if "300369" in url:
            parts.append(_quote_text(
                symbol="sz300369",
                code="300369",
                name="绿盟科技",
                price=16.12,
                pct=13.44,
                change=1.91,
                amount_wan=211223,
                turnover=16.54,
                float_yi=132.04,
                volume_ratio=2.05,
                amplitude=16.75,
            ))
        return "".join(parts)

    async def no_pools(hub):
        raise UpstreamError("东方财富", "skip")

    monkeypatch.setattr(market, "_ths_concept_members", fake_members)
    monkeypatch.setattr(market, "_request", fake_request)
    monkeypatch.setattr(market, "get_pools", no_pools)
    monkeypatch.setattr(market, "_attach_level3", lambda *args, **kwargs: asyncio.sleep(0))

    async def run():
        hub = Hub()
        hub.board_meta["ths_309059"] = {"id": "ths_309059", "name": "MLOps概念", "pct": 7.64, "kind": "concept"}
        try:
            data, _stale = await get_stock_list(hub, node="ths_309059", codes=None, scope="board")
        finally:
            await hub.aclose()
        return data

    data = asyncio.run(run())
    by_code = {row["code"]: row for row in data["items"]}
    assert by_code["300229"]["turnover"] == 9.49
    assert by_code["300369"]["turnover"] == 16.54
    assert by_code["300369"]["amount_rank"] == 1
    assert by_code["300229"]["amount_rank"] == 2
    assert members[0]["turnover"] is None
    assert members[0]["price"] is None
    assert "换手" in data["slice_note"]


def test_tape_speed_uses_refreshed_price_not_zero_placeholder():
    tape = Tape()
    tape.record_stock("300369", "绿盟科技", 16.05, 12.95, None, 2.0, True, now=1000)
    tape.record_stock("300369", "绿盟科技", 16.12, 13.44, None, 2.0, True, now=1060)
    speed = tape.stock_speed("300369", True)
    assert speed is not None
    assert abs(speed - (16.12 / 16.05 - 1) * 100) < 1e-9

    frozen = Tape()
    frozen.record_stock("300369", "绿盟科技", 16.05, 12.95, None, 2.0, True, now=1000)
    frozen.record_stock("300369", "绿盟科技", 16.05, 12.95, None, 2.0, True, now=1060)
    assert frozen.stock_speed("300369", True) == 0.0

    empty = Tape()
    assert empty.stock_speed("300369", True) is None
    empty.record_stock("300369", "绿盟科技", 16.05, 12.95, None, 2.0, True, now=1000)
    assert empty.stock_speed("300369", True) is None


def test_score_rows_ranks_amount_after_quotes_are_filled():
    hub = Hub()
    rows = [
        {"code": "300369", "name": "绿盟科技", "price": 16.12, "pct": 13.44, "amount": 2.1e9, "turnover": 16.5, "volume_ratio": 2.0, "amplitude": 16.7, "float_mv": 1.3e10},
        {"code": "300229", "name": "拓尔思", "price": 14.64, "pct": 20.0, "amount": 1.1e9, "turnover": 9.5, "volume_ratio": 7.2, "amplitude": 19.2, "float_mv": 1.2e10},
        {"code": "688036", "name": "传音控股", "price": 10.8, "pct": 1.0, "amount": None, "turnover": None, "volume_ratio": 0.84, "amplitude": 2.23, "float_mv": None},
    ]
    try:
        _score_rows(hub, rows, None, 7.64, "同花顺概念", "300229", "ths_309059")
    finally:
        asyncio.run(hub.aclose())
    assert rows[0]["amount_rank"] == 1
    assert rows[1]["amount_rank"] == 2
    assert rows[2]["amount_rank"] is None
