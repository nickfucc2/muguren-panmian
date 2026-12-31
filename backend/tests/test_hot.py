import asyncio
import time

from app.market import Hub, _hot_note_for_code, _hot_public_item, attach_hot_notes, get_hot
from app.parsers import is_low_value_hot_concept, pick_hot_concepts


def test_hot_public_item_prefers_scored_quote():
    raw = {"rank": 1, "code": "002242", "name": "", "heat": 1.2, "hint": "人气", "pct": None}
    scored = {
        "name": "九阳股份",
        "pct": -10.01,
        "score": 66.5,
        "adapt": {"score": 66.5, "coverage": 0.7, "version": "sy-adapt-1"},
    }
    item = _hot_public_item(raw, scored)
    assert item["name"] == "九阳股份"
    assert item["pct"] == -10.01
    assert item["score"] == 66.5
    assert item["adapt"]["score"] == 66.5


def test_hot_public_item_falls_back_without_score():
    raw = {"rank": 2, "code": "600410", "name": "华胜天成", "heat": None, "hint": None, "pct": 3.2}
    item = _hot_public_item(raw, None)
    assert item["name"] == "华胜天成"
    assert item["pct"] == 3.2
    assert item["score"] is None


def test_low_value_hot_concepts_are_filtered():
    dropped = [
        "昨日涨停",
        "昨日涨停_含一字",
        "昨日连板",
        "昨日触板",
        "融资融券",
        "沪股通",
        "深股通",
        "创业板综",
        "陕西板块",
        "北京板块",
        "广东板块",
        "计算机",
        "照明设备Ⅲ",
        "IT服务Ⅱ",
        "标准普尔",
        "富时罗素",
        "社保重仓",
        "基金减仓",
        "2026中报预减",
        "HS300_",
        "趋势股",
        "深圳特区",
        "连续亏损",
        "高市盈率",
        "高市净率",
        "股权分散",
        "破增发价股",
    ]
    kept = ["网络安全", "人工智能", "华为概念", "军工", "数据安全", "西部大开发", "雄安新区"]
    for name in dropped:
        assert is_low_value_hot_concept(name), name
    for name in kept:
        assert not is_low_value_hot_concept(name), name
    assert is_low_value_hot_concept("软件开发", {"软件开发", "横向通用软件"})


def test_pick_hot_concepts_skips_industry_and_ranks_by_today_pct():
    concepts = [
        {"code": "BK0448", "name": "通信设备", "pct": 2.3},
        {"code": "BK1215", "name": "通信", "pct": 2.5},
        {"code": "BK1593", "name": "通信终端及配件", "pct": 2.9},
        {"code": "BK0153", "name": "广东板块", "pct": 2.1},
        {"code": "BK0596", "name": "融资融券", "pct": 2.0},
        {"code": "BK0655", "name": "网络安全", "pct": 6.3},
        {"code": "BK0714", "name": "5G概念", "pct": 2.4},
        {"code": "BK0804", "name": "深股通", "pct": 2.2},
        {"code": "BK1047", "name": "数据安全", "pct": 8.2},
        {"code": "BK1104", "name": "信创", "pct": 5.7},
        {"code": "BK0665", "name": "电商概念", "pct": 1.7},
    ]
    picked = pick_hot_concepts(concepts, limit=3)
    assert [item["name"] for item in picked] == ["数据安全", "网络安全", "信创"]
    assert picked[0]["pct"] == 8.2


def test_hot_note_prefers_limit_reason_and_falls_back_for_broken_board():
    zt = {"002583": {"code": "002583", "reason": "量子科技+应急通信", "board_label": "3天3板"}}
    zb = {"002268": {"code": "002268", "board_label": None, "days": 0, "count_in_days": 0}}
    concepts = [
        {"name": "计算机", "pct": 5.2},
        {"name": "计算机设备", "pct": 4.0},
        {"name": "其他计算机设备", "pct": 3.6},
        {"name": "VPN", "pct": 7.6},
        {"name": "数字货币", "pct": 5.9},
        {"name": "华为概念", "pct": 3.2},
        {"name": "深股通", "pct": 2.1},
    ]
    limit_note = _hot_note_for_code(
        "002583",
        zt_map=zt,
        zb_map=zb,
        reasons={},
        concepts=None,
        industry_names=None,
    )
    assert limit_note["note_kind"] == "limit"
    assert limit_note["reason"] == "量子科技+应急通信"
    assert limit_note["board_label"] == "3天3板"

    broken = _hot_note_for_code(
        "002268",
        zt_map=zt,
        zb_map=zb,
        reasons={},
        concepts=concepts,
        industry_names=None,
    )
    assert broken["note_kind"] == "concept"
    assert [item["name"] for item in broken["concepts"]] == ["VPN", "数字货币", "华为概念"]

    missing = _hot_note_for_code(
        "000001",
        zt_map=zt,
        zb_map=zb,
        reasons={},
        concepts=None,
        industry_names=None,
    )
    assert missing["note_kind"] == ""
    assert missing["concepts"] == []


def test_attach_hot_notes_returns_before_slow_concepts(monkeypatch):
    import app.market as market

    async def fake_limits(_hub):
        return {
            "zt": [{"code": "002583", "reason": "量子科技+应急通信", "board_label": "3天3板"}],
            "zb": [],
        }, False

    async def fake_date(_hub):
        return "20261221"

    async def fake_reasons(_hub, _trade_date):
        return {}, ""

    async def slow_concepts(_hub, code):
        await asyncio.sleep(0.4)
        return [
            {"code": "BK1", "name": "通信设备", "pct": 1.0},
            {"code": "BK2", "name": "通信", "pct": 1.1},
            {"code": "BK3", "name": "通信终端", "pct": 1.2},
            {"code": "BK4", "name": "网络安全", "pct": 6.3},
            {"code": "BK5", "name": "5G概念", "pct": 2.4},
            {"code": "BK6", "name": "融资融券", "pct": 2.0},
        ]

    monkeypatch.setattr(market, "get_limits", fake_limits)
    monkeypatch.setattr(market, "_pool_date", fake_date)
    monkeypatch.setattr(market, "_limit_up_reason_map", fake_reasons)
    monkeypatch.setattr(market, "_fetch_hot_stock_concepts", slow_concepts)
    monkeypatch.setattr(market, "_load_em_industry_names", lambda hub: asyncio.sleep(0))

    payload = {
        "columns": [{"id": "eastmoney", "name": "东财人气", "note": "", "items": [
            {"rank": 1, "code": "002583", "name": "海能达", "pct": 10.0},
            {"rank": 2, "code": "002017", "name": "东信和平", "pct": 4.8},
        ]}],
        "merged": [
            {"code": "002583", "name": "海能达", "pct": 10.0},
            {"code": "002017", "name": "东信和平", "pct": 4.8},
        ],
        "errors": [],
        "note": "",
        "node": None,
    }

    async def scenario():
        hub = Hub()
        try:
            started = time.perf_counter()
            first = await attach_hot_notes(hub, payload)
            elapsed = time.perf_counter() - started
            assert elapsed < 0.2
            assert first["notes_pending"] is True
            by_code = {row["code"]: row for row in first["merged"]}
            assert by_code["002583"]["reason"] == "量子科技+应急通信"
            assert by_code["002583"]["board_label"] == "3天3板"
            assert by_code["002017"]["note_kind"] == ""
            await asyncio.sleep(0.55)
            second = await attach_hot_notes(hub, payload)
            filled = {row["code"]: row for row in second["merged"]}
            assert second["notes_pending"] is False
            assert filled["002017"]["note_kind"] == "concept"
            assert [item["name"] for item in filled["002017"]["concepts"]] == ["网络安全", "5G概念"]
        finally:
            await hub.aclose()

    asyncio.run(scenario())


def test_get_hot_stays_available_when_one_concept_fails(monkeypatch):
    import app.market as market

    async def fake_eastmoney(_hub, limit=15):
        return {"id": "eastmoney", "name": "东财人气", "note": "", "items": [
            {"rank": 1, "code": "002583", "name": "", "heat": None, "hint": None},
        ]}

    async def fake_guba(_hub, limit=15):
        return {"id": "guba", "name": "股吧热股", "note": "", "items": [
            {"rank": 1, "code": "002017", "name": "", "heat": None, "hint": None},
        ]}

    async def fake_ths(_hub, limit=15):
        return {"id": "ths", "name": "同花顺热榜", "note": "", "items": []}

    async def fake_stocks(_hub, node=None, codes=None, scope="codes"):
        return {"items": [
            {"code": "002583", "name": "海能达", "pct": 10.0, "score": 70, "adapt": {"score": 70}},
            {"code": "002017", "name": "东信和平", "pct": 4.8, "score": 60, "adapt": {"score": 60}},
        ]}, False

    async def fake_limits(_hub):
        return {"zt": [{"code": "002583", "reason": "量子科技", "board_label": "3天3板"}], "zb": []}, False

    async def fake_date(_hub):
        return "20261221"

    async def fake_reasons(_hub, _trade_date):
        return {}, ""

    async def boom(_hub, _code):
        raise market.UpstreamError("东方财富板块", "失败")

    monkeypatch.setattr(market, "_hot_eastmoney", fake_eastmoney)
    monkeypatch.setattr(market, "_hot_guba", fake_guba)
    monkeypatch.setattr(market, "_hot_ths", fake_ths)
    monkeypatch.setattr(market, "get_stock_list", fake_stocks)
    monkeypatch.setattr(market, "get_limits", fake_limits)
    monkeypatch.setattr(market, "_pool_date", fake_date)
    monkeypatch.setattr(market, "_limit_up_reason_map", fake_reasons)
    monkeypatch.setattr(market, "_fetch_hot_stock_concepts", boom)
    monkeypatch.setattr(market, "_load_em_industry_names", lambda hub: asyncio.sleep(0))

    async def scenario():
        hub = Hub()
        try:
            data, _stale = await get_hot(hub)
            assert len(data["merged"]) == 2
            zt = next(row for row in data["merged"] if row["code"] == "002583")
            other = next(row for row in data["merged"] if row["code"] == "002017")
            assert zt["reason"] == "量子科技"
            await asyncio.sleep(0.1)
            again, _stale = await get_hot(hub)
            other = next(row for row in again["merged"] if row["code"] == "002017")
            assert other["note_kind"] == ""
            assert other["concepts"] == []
            assert again["merged"][0]["name"]
        finally:
            await hub.aclose()

    asyncio.run(scenario())


def test_get_hot_reuses_per_source_cache_and_falls_back_to_ths_concepts(monkeypatch):
    import app.market as market

    calls = {"guba": 0}

    async def fake_eastmoney(_hub, limit=15):
        return {"id": "eastmoney", "name": "东财人气", "note": "", "items": [
            {"rank": 1, "code": "002212", "name": "", "heat": None, "hint": None},
        ]}

    async def fake_guba(_hub, limit=15):
        calls["guba"] += 1
        if calls["guba"] >= 2:
            raise market.UpstreamError("股吧热股", "超时")
        return {"id": "guba", "name": "股吧热股", "note": "", "items": [
            {"rank": 1, "code": "002017", "name": "", "heat": 99.0, "hint": None},
        ]}

    async def fake_ths(_hub, limit=15):
        return {"id": "ths", "name": "同花顺热榜", "note": "", "items": [
            {"rank": 1, "code": "002212", "name": "天融信", "heat": None, "hint": None},
        ]}

    async def fake_stocks(_hub, node=None, codes=None, scope="codes"):
        return {"items": [
            {"code": "002212", "name": "天融信", "pct": 9.97, "score": 80, "adapt": {"score": 80}},
            {"code": "002017", "name": "东信和平", "pct": 4.8, "score": 65, "adapt": {"score": 65}},
        ]}, False

    async def fake_limits(_hub):
        # 涨停股有板数但暂缺涨停原因
        return {"zt": [{"code": "002212", "reason": "", "board_label": "12天7板"}], "zb": []}, False

    async def fake_date(_hub):
        return "20261231"

    async def fake_reasons(_hub, _trade_date):
        return {}, ""

    async def boom(_hub, _code):
        raise market.UpstreamError("东方财富板块", "失败")

    monkeypatch.setattr(market, "_hot_eastmoney", fake_eastmoney)
    monkeypatch.setattr(market, "_hot_guba", fake_guba)
    monkeypatch.setattr(market, "_hot_ths", fake_ths)
    monkeypatch.setattr(market, "get_stock_list", fake_stocks)
    monkeypatch.setattr(market, "get_limits", fake_limits)
    monkeypatch.setattr(market, "_pool_date", fake_date)
    monkeypatch.setattr(market, "_limit_up_reason_map", fake_reasons)
    monkeypatch.setattr(market, "_fetch_hot_stock_concepts", boom)
    monkeypatch.setattr(market, "_load_em_industry_names", lambda hub: asyncio.sleep(0))

    async def scenario():
        hub = Hub()
        try:
            now = time.monotonic()
            hub.ths_concepts = [
                {"cid": "300830", "name": "量子科技", "pct": 5.2},
                {"cid": "300831", "name": "网络安全", "pct": 7.1},
            ]
            hub.theme_members["002212"] = (now, [{"cid": "300830", "name": "量子科技"}, {"cid": "300831", "name": "网络安全"}])
            hub.theme_members["002017"] = (now, [{"cid": "300830", "name": "量子科技"}])

            first, _ = await get_hot(hub, None)
            guba_col = next(c for c in first["columns"] if c["id"] == "guba")
            assert len(guba_col["items"]) == 1
            by_code = {r["code"]: r for r in first["merged"]}
            # 涨停股缺涨停原因时，保留板数并附带 F10 兜底概念
            assert by_code["002212"]["board_label"] == "12天7板"
            assert [c["name"] for c in by_code["002212"]["concepts"]] == ["网络安全", "量子科技"]
            # 非涨停股在东财概念失败时，直接回退 F10 概念不留空
            assert by_code["002017"]["note_kind"] == "concept"
            assert [c["name"] for c in by_code["002017"]["concepts"]] == ["量子科技"]

            # 切到另一个板块 node，三源热榜缓存直接复用（不会再请求 guba）
            second, _ = await get_hot(hub, "sw1_801750")
            assert calls["guba"] == 1
            assert len(next(c for c in second["columns"] if c["id"] == "guba")["items"]) == 1
        finally:
            await hub.aclose()

    asyncio.run(scenario())

