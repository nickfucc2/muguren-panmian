import asyncio
import time

from app.cache import UpstreamError
from app.hithink import (
    concept_catalog_params,
    concept_constituent_params,
    concept_member_rows,
    dragon_tiger_rows,
    hithink_api_key,
    hithink_get,
    hot_stock_items,
    hot_stock_params,
    limit_up_pool_params,
    merge_lhb_reasons,
    official_limit_up_pages,
    official_limit_up_reasons,
    resolve_concept_thscode,
    shanghai_midnight_ms,
)
from app.market import (
    Hub,
    _hot_ths,
    _pool_sort,
    _ths_concept_members,
    _zt,
    get_limits,
    get_lhb,
    get_stock_list,
)


class _Response:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


class _Http:
    def __init__(self, status, payload):
        self.status = status
        self.payload = payload
        self.calls = []

    async def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "headers": headers})
        return _Response(self.status, self.payload)


def test_api_key_blank_is_absent(monkeypatch):
    monkeypatch.delenv("HITHINK_FINANCE_API_KEY", raising=False)
    assert hithink_api_key() is None
    monkeypatch.setenv("HITHINK_FINANCE_API_KEY", "   ")
    assert hithink_api_key() is None


def test_hithink_get_needs_http_200_and_code_0(monkeypatch):
    monkeypatch.setenv("HITHINK_FINANCE_API_KEY", "unit-test-token")
    http = _Http(200, {"code": 0, "data": {"item": [{"ticker": "000001"}]}})
    data = asyncio.run(hithink_get(http, "/api/a-share/special-data/hot-stock-list", {"period": "hour"}))
    assert data["item"][0]["ticker"] == "000001"
    assert http.calls[0]["headers"]["X-api-key"] == "unit-test-token"
    assert http.calls[0]["url"] == "https://fuyao.aicubes.cn/api/a-share/special-data/hot-stock-list"
    assert "unit-test-token" not in http.calls[0]["url"]

    denied = _Http(200, {"code": 1002, "message": "bad", "data": {}})
    try:
        asyncio.run(hithink_get(denied, "/api/x", None))
    except UpstreamError as exc:
        assert "unit-test-token" not in str(exc)
    else:
        raise AssertionError("code 不是 0 时应失败")

    broken = _Http(503, {"code": 0, "data": {}})
    try:
        asyncio.run(hithink_get(broken, "/api/x", None))
    except UpstreamError as exc:
        assert "unit-test-token" not in str(exc)
    else:
        raise AssertionError("HTTP 不是 200 时应失败")

    monkeypatch.delenv("HITHINK_FINANCE_API_KEY", raising=False)
    quiet = _Http(200, {"code": 0, "data": {}})
    try:
        asyncio.run(hithink_get(quiet, "/api/x", None))
    except UpstreamError:
        pass
    else:
        raise AssertionError("没有密钥时不应请求")
    assert quiet.calls == []


def test_concept_thscode_uses_platecode_or_name_not_cid():
    assert concept_catalog_params() == {"tag": "cn_concept"}
    assert concept_constituent_params("885333.TI") == {"thscode": "885333.TI"}
    assert resolve_concept_thscode("885333", "移动支付", None) == "885333.TI"
    catalog = [{"thscode": "885777.TI", "name": "WiFi6"}]
    assert resolve_concept_thscode("", "WiFi 6", catalog) == "885777.TI"
    assert resolve_concept_thscode("300188", "移动支付", catalog) == "300188.TI"
    ambiguous = [{"thscode": "885001.TI", "name": "WiFi6"}, {"thscode": "885002.TI", "name": "WiFi 6"}]
    assert resolve_concept_thscode("", "WiFi 6", ambiguous) is None
    assert resolve_concept_thscode("", "没有这个概念", catalog) is None
    rows = concept_member_rows({"item": [
        {"thscode": "600519.SH", "name": "贵州茅台"},
        {"ticker": "000001", "name": "平安银行"},
        {"ticker": "000001", "name": "重复"},
    ]})
    assert [row["code"] for row in rows] == ["600519", "000001"]
    assert rows[0]["pct"] is None
    assert rows[0]["price"] is None


def test_hot_hour_items_have_no_invented_hint():
    params = hot_stock_params(15)
    assert params == {"period": "hour", "limit": 15}
    assert params["period"] != "day"
    items = hot_stock_items({
        "item": [{
            "ticker": "603822",
            "name": "嘉澳环保",
            "rank": 1,
            "heat": "1941909",
            "analyse": "不该被编成旁注",
        }]
    }, 15)
    assert items == [{
        "rank": 1,
        "code": "603822",
        "name": "嘉澳环保",
        "heat": 1941909.0,
        "hint": None,
    }]


def test_dragon_tiger_collapses_ranges_and_ignores_theme_reason():
    rows = dragon_tiger_rows({
        "trade_date": "2026-12-16",
        "stock_items": [
            {
                "ticker": "002407",
                "name": "多氟多",
                "change": 0.09994,
                "net_value": 10,
                "buy_value": 30,
                "sell_value": 20,
                "limit_reason": "半导体级氢氟酸",
                "range_days": 3,
            },
            {
                "ticker": "002407",
                "name": "多氟多",
                "change": 0.05,
                "net_value": 100,
                "buy_value": 150,
                "sell_value": 50,
                "limit_reason": "另一条题材",
                "range_days": 1,
            },
            {
                "ticker": "600519",
                "name": "贵州茅台",
                "change": -0.01,
                "net_value": 5,
                "buy_value": 8,
                "sell_value": 3,
                "limit_reason": "不该当上榜原因",
                "range_days": 1,
            },
        ],
    })
    assert [row["code"] for row in rows] == ["002407", "600519"]
    assert rows[0]["net"] == 100
    assert rows[0]["buy"] == 150
    assert rows[0]["sell"] == 50
    assert rows[0]["pct"] == 5
    assert rows[0]["close"] is None
    assert rows[0]["reason"] == ""
    assert "氢氟酸" not in str(rows)
    merged = merge_lhb_reasons(rows, [{
        "code": "002407",
        "reason": "日涨幅偏离值达到7%",
        "close": 12.3,
    }])
    assert merged[0]["reason"] == "日涨幅偏离值达到7%"
    assert merged[0]["close"] == 12.3
    assert merged[1]["reason"] == ""
    assert merged[1]["close"] is None
    assert "氢氟酸" not in str(merged)


def test_pool_sort_only_changes_limit_down():
    assert _pool_sort("zt") == "fbt:asc"
    assert _pool_sort("zb") == "fbt:asc"
    assert _pool_sort("dt") == "lbt:asc"


def _patch(module, **names):
    saved = {name: getattr(module, name) for name in names}
    for name, value in names.items():
        setattr(module, name, value)
    return saved


def _restore(module, saved):
    for name, value in saved.items():
        setattr(module, name, value)


def test_limit_down_request_uses_lbt_sort():
    import app.market as market

    captured = []

    async def fake_json(hub, url, params, timeout, source, prefer="utf-8"):
        captured.append((url, params["sort"]))
        return {
            "rc": 0,
            "data": {
                "tc": 1,
                "qdate": 20261217,
                "pool": [{
                    "c": "000001",
                    "n": "平安银行",
                    "p": 10000,
                    "zdp": 10,
                    "fbt": 92500,
                    "lbt": 92500,
                    "fund": 1,
                    "hybk": "银行",
                }],
            },
        }

    async def fake_date(hub):
        return "20261217"

    async def scenario():
        hub = Hub()
        saved = _patch(market, _json=fake_json, _pool_date=fake_date)
        try:
            await _zt(hub, "zt", "/getTopicZTPool")
            await _zt(hub, "zb", "/getTopicZBPool")
            dt = await _zt(hub, "dt", "/getTopicDTPool")
        finally:
            _restore(market, saved)
            await hub.aclose()
        return dt

    dt = asyncio.run(scenario())
    assert captured[0][1] == "fbt:asc" and "ZTPool" in captured[0][0]
    assert captured[1][1] == "fbt:asc" and "ZBPool" in captured[1][0]
    assert captured[2][1] == "lbt:asc" and "DTPool" in captured[2][0]
    assert dt["rows"]


def test_concept_members_prefer_hithink_and_cache(tmp_path, monkeypatch):
    import app.market as market

    monkeypatch.setattr(market, "CACHE_DIR", tmp_path)

    calls = {"n": 0, "params": None}

    async def fake_get(http, path, params=None):
        calls["n"] += 1
        calls["params"] = params
        assert path == market.CONSTITUENTS_PATH
        return {"item": [
            {"ticker": "600000", "name": "浦发银行", "thscode": "600000.SH"},
            {"ticker": "000001", "name": "平安银行", "thscode": "000001.SZ"},
        ]}

    async def fake_page(*args, **kwargs):
        raise AssertionError("有官方成分时不应再翻网页")

    async def scenario():
        hub = Hub()
        hub.ths_concepts = [{
            "id": "ths_300188",
            "cid": "300188",
            "platecode": "885333",
            "name": "移动支付",
        }]
        saved = _patch(
            market,
            hithink_api_key=lambda: "unit-test-token",
            hithink_get=fake_get,
            _ths_concept_page=fake_page,
        )
        try:
            rows, truncated = await _ths_concept_members(hub, "300188")
            again, _truncated_again = await _ths_concept_members(hub, "300188")
            node = "ths_300188"
            hub.sw_members[node] = (0, hub.sw_members[node][1], False, 1)
            third, _third_truncated = await _ths_concept_members(hub, "300188")
        finally:
            _restore(market, saved)
            await hub.aclose()
        return rows, truncated, again, third

    rows, truncated, again, third = asyncio.run(scenario())
    assert truncated is False
    assert [row["code"] for row in rows] == ["600000", "000001"]
    assert rows[0]["pct"] is None
    assert calls["params"] == {"thscode": "885333.TI"}
    assert calls["n"] == 1
    assert [row["code"] for row in again] == ["600000", "000001"]
    assert [row["code"] for row in third] == ["600000", "000001"]


def test_concept_without_platecode_maps_wifi_name(tmp_path, monkeypatch):
    import app.market as market

    monkeypatch.setattr(market, "CACHE_DIR", tmp_path)

    async def fake_search(hub):
        return [{"id": "ths_309999", "cid": "309999", "platecode": "", "name": "WiFi 6"}]

    async def fake_get(http, path, params=None):
        if path == market.CATALOG_PATH:
            assert params == {"tag": "cn_concept"}
            items = [{"thscode": f"88{index:04d}.TI", "name": f"概念{index}"} for index in range(50)]
            items.append({"thscode": "885777.TI", "name": "WiFi6"})
            return {"item": items}
        assert params == {"thscode": "885777.TI"}
        return {"item": [{"ticker": "300001", "name": "某股份"}]}

    async def scenario():
        hub = Hub()
        saved = _patch(
            market,
            hithink_api_key=lambda: "unit-test-token",
            hithink_get=fake_get,
            _concept_search_index=fake_search,
        )
        try:
            rows, truncated = await _ths_concept_members(hub, "309999")
        finally:
            _restore(market, saved)
            await hub.aclose()
        return rows, truncated

    rows, truncated = asyncio.run(scenario())
    assert truncated is False
    assert rows[0]["code"] == "300001"
    assert rows[0]["name"] == "某股份"


def test_concept_members_without_key_or_on_failure_use_web(tmp_path, monkeypatch):
    import app.market as market

    monkeypatch.setattr(market, "CACHE_DIR", tmp_path)

    async def fake_page(hub, cid, page=1):
        return [{"code": "600000", "name": "浦发银行", "pct": 3.2}], 1

    async def forbid_get(*args, **kwargs):
        raise AssertionError("没有密钥时不应请求官方接口")

    async def fail_get(*args, **kwargs):
        raise UpstreamError("同花顺官方", "失败")

    async def no_key():
        hub = Hub()
        saved = _patch(market, hithink_api_key=lambda: None, hithink_get=forbid_get, _ths_concept_page=fake_page)
        try:
            rows, truncated = await _ths_concept_members(hub, "300188")
            origin = hub.member_origin["ths_300188"]
        finally:
            _restore(market, saved)
            await hub.aclose()
        return rows, truncated, origin

    async def failed():
        hub = Hub()
        hub.ths_concepts = [{"id": "ths_300188", "cid": "300188", "platecode": "885333", "name": "移动支付"}]
        saved = _patch(market, hithink_api_key=lambda: "unit-test-token", hithink_get=fail_get, _ths_concept_page=fake_page)
        try:
            rows, truncated = await _ths_concept_members(hub, "300188")
            origin = hub.member_origin["ths_300188"]
        finally:
            _restore(market, saved)
            await hub.aclose()
        return rows, truncated, origin

    rows, truncated, origin = asyncio.run(no_key())
    assert rows[0]["code"] == "600000"
    assert truncated is False
    assert origin == "web"
    rows, truncated, origin = asyncio.run(failed())
    assert rows[0]["name"] == "浦发银行"
    assert origin == "web"


def test_fresh_web_cache_does_not_block_official_constituents(tmp_path, monkeypatch):
    import app.market as market

    monkeypatch.setattr(market, "CACHE_DIR", tmp_path)

    calls = {"web": 0}

    async def fake_get(http, path, params=None):
        assert params == {"thscode": "885333.TI"}
        return {"item": [{"ticker": "600000", "name": "浦发银行"}, {"ticker": "000001", "name": "平安银行"}]}

    async def fake_page(*args, **kwargs):
        calls["web"] += 1
        raise AssertionError("已有网页缓存时，官方失败才用它，不应再翻页")

    async def scenario():
        hub = Hub()
        hub.ths_concepts = [{"id": "ths_300188", "cid": "300188", "platecode": "885333", "name": "移动支付"}]
        hub.sw_members["ths_300188"] = (time.monotonic(), [{"code": "600000", "name": "只有一只"}], True, 8)
        hub.member_origin["ths_300188"] = "web"
        saved = _patch(
            market,
            hithink_api_key=lambda: "unit-test-token",
            hithink_get=fake_get,
            _ths_concept_page=fake_page,
        )
        try:
            rows, truncated = await _ths_concept_members(hub, "300188")
        finally:
            _restore(market, saved)
            await hub.aclose()
        return rows, truncated

    rows, truncated = asyncio.run(scenario())
    assert truncated is False
    assert [row["code"] for row in rows] == ["600000", "000001"]
    assert calls["web"] == 0

    async def fail_get(*args, **kwargs):
        raise UpstreamError("同花顺官方", "失败")

    async def keep_web():
        hub = Hub()
        hub.ths_concepts = [{"id": "ths_300188", "cid": "300188", "platecode": "885333", "name": "移动支付"}]
        hub.sw_members["ths_300188"] = (time.monotonic(), [{"code": "600000", "name": "只有一只"}], True, 8)
        hub.member_origin["ths_300188"] = "web"
        saved = _patch(
            market,
            hithink_api_key=lambda: "unit-test-token",
            hithink_get=fail_get,
            _ths_concept_page=fake_page,
        )
        try:
            kept, kept_truncated = await _ths_concept_members(hub, "300188")
        finally:
            _restore(market, saved)
            await hub.aclose()
        return kept, kept_truncated

    kept, kept_truncated = asyncio.run(keep_web())
    assert kept_truncated is True
    assert [row["code"] for row in kept] == ["600000"]
    assert calls["web"] == 0


def test_hithink_concept_list_sorts_by_quote_pct():
    import app.market as market

    async def members(hub, cid, max_pages=None):
        hub.member_origin[f"ths_{cid}"] = "hithink"
        return [
            {"code": "000001", "name": "甲", "pct": None, "price": None},
            {"code": "000002", "name": "乙", "pct": None, "price": None},
        ], False

    async def enrich(hub, rows):
        rows[0]["pct"] = 1.0
        rows[0]["price"] = 10
        rows[1]["pct"] = 8.5
        rows[1]["price"] = 20

    async def pools(hub):
        raise UpstreamError("东方财富", "skip")

    async def scenario(origin):
        hub = Hub()
        hub.board_meta["ths_300188"] = {"id": "ths_300188", "name": "移动支付", "pct": 2.0, "kind": "concept"}

        async def tagged(hub, cid, max_pages=None):
            rows, truncated = await members(hub, cid, max_pages)
            hub.member_origin[f"ths_{cid}"] = origin
            return rows, truncated

        saved = _patch(market, _ths_concept_members=tagged, _enrich_tencent=enrich, get_pools=pools)
        try:
            data, _stale = await get_stock_list(hub, node="ths_300188", codes=None, scope="board")
        finally:
            _restore(market, saved)
            await hub.aclose()
        return data

    official = asyncio.run(scenario("hithink"))
    assert [item["code"] for item in official["items"]] == ["000002", "000001"]
    assert "官方接口" in official["slice_note"]
    web = asyncio.run(scenario("web"))
    assert [item["code"] for item in web["items"]] == ["000001", "000002"]
    assert "概念节点" in web["slice_note"]


def test_hot_official_hour_list_is_cached_and_falls_back():
    import app.market as market

    calls = {"n": 0}

    async def fake_get(http, path, params=None):
        calls["n"] += 1
        assert path == market.HOT_PATH
        assert params["period"] == "hour"
        return {"item": [{"ticker": "603822", "name": "嘉澳环保", "rank": 1, "heat": "1941909"}]}

    async def fake_web(hub, limit=15):
        return {
            "id": "ths",
            "name": "同花顺热榜",
            "note": "web",
            "items": [{"rank": 1, "code": "000001", "name": "平安银行", "heat": 1.2, "hint": "老旁注", "pct": 1}],
        }

    async def official():
        hub = Hub()
        saved = _patch(market, hithink_api_key=lambda: "unit-test-token", hithink_get=fake_get, _hot_ths_web=fake_web)
        try:
            first = await _hot_ths(hub)
            second = await _hot_ths(hub)
        finally:
            _restore(market, saved)
            await hub.aclose()
        return first, second

    async def missing():
        hub = Hub()

        async def forbid(*args, **kwargs):
            raise AssertionError("没有密钥时不应请求官方热榜")

        saved = _patch(market, hithink_api_key=lambda: None, hithink_get=forbid, _hot_ths_web=fake_web)
        try:
            column = await _hot_ths(hub)
        finally:
            _restore(market, saved)
            await hub.aclose()
        return column

    async def failed():
        hub = Hub()

        async def boom(*args, **kwargs):
            raise UpstreamError("同花顺官方", "失败")

        saved = _patch(market, hithink_api_key=lambda: "unit-test-token", hithink_get=boom, _hot_ths_web=fake_web)
        try:
            column = await _hot_ths(hub)
        finally:
            _restore(market, saved)
            await hub.aclose()
        return column

    first, second = asyncio.run(official())
    assert calls["n"] == 1
    assert first["items"][0]["hint"] is None
    assert first["items"][0]["code"] == "603822"
    assert "pct" not in first["items"][0]
    assert second["items"][0]["code"] == "603822"
    assert asyncio.run(missing())["items"][0]["hint"] == "老旁注"
    assert asyncio.run(failed())["items"][0]["hint"] == "老旁注"


def test_lhb_official_fills_previous_day_and_keeps_eastmoney_reason():
    import app.market as market

    calls = []

    async def fake_get(http, path, params=None):
        calls.append(dict(params or {}))
        assert path == market.LHB_PATH
        if params and params.get("date"):
            return {"trade_date": params["date"], "stock_items": []}
        return {
            "trade_date": "2026-12-16",
            "stock_items": [{
                "ticker": "002407",
                "name": "多氟多",
                "change": 0.1,
                "net_value": 100,
                "buy_value": 180,
                "sell_value": 80,
                "limit_reason": "题材不该出现",
                "range_days": 1,
            }, {
                "ticker": "002407",
                "name": "多氟多",
                "change": 0.2,
                "net_value": 999,
                "buy_value": 1,
                "sell_value": 1,
                "limit_reason": "3日题材",
                "range_days": 3,
            }],
        }

    async def fake_em(hub, trade_date, page_size=40, pages=1):
        assert trade_date == "2026-12-16"
        return [{"code": "002407", "reason": "日振幅值达到15%", "close": 20.5, "name": "多氟多"}]

    async def fake_quote(hub):
        return "2026-12-17"

    async def scenario():
        hub = Hub()
        saved = _patch(
            market,
            hithink_api_key=lambda: "unit-test-token",
            hithink_get=fake_get,
            _eastmoney_lhb_rows=fake_em,
            _quote_date=fake_quote,
        )
        try:
            data, _stale = await get_lhb(hub)
        finally:
            _restore(market, saved)
            await hub.aclose()
        return data

    data = asyncio.run(scenario())
    assert calls[0]["date"] == "2026-12-17"
    assert "date" not in calls[1]
    assert data["date"] == "2026-12-16"
    assert len(data["items"]) == 1
    assert data["items"][0]["net"] == 100
    assert data["items"][0]["pct"] == 10
    assert data["items"][0]["reason"] == "日振幅值达到15%"
    assert data["items"][0]["close"] == 20.5
    assert "题材" not in data["items"][0]["reason"]
    assert "东方财富上榜原因" in data["source"]


def test_lhb_without_key_or_on_failure_stays_on_eastmoney_today():
    import app.market as market

    async def fake_em(hub, trade_date, page_size=40, pages=1):
        assert page_size == 40
        assert pages == 1
        return [{
            "code": "600519",
            "name": "贵州茅台",
            "reason": "日涨幅偏离值达到7%",
            "pct": 7.2,
            "close": 1400,
            "net": 1,
            "buy": 2,
            "sell": 1,
            "date": trade_date,
        }]

    async def fake_quote(hub):
        return "2026-12-17"

    async def run(key, getter):
        hub = Hub()
        saved = _patch(
            market,
            hithink_api_key=lambda: key,
            hithink_get=getter,
            _eastmoney_lhb_rows=fake_em,
            _quote_date=fake_quote,
        )
        try:
            data, _stale = await get_lhb(hub)
        finally:
            _restore(market, saved)
            await hub.aclose()
        return data

    async def forbid(*args, **kwargs):
        raise AssertionError("没有密钥时不应请求官方龙虎榜")

    async def boom(*args, **kwargs):
        raise UpstreamError("同花顺官方", "失败")

    plain = asyncio.run(run(None, forbid))
    assert plain["source"] == "东方财富龙虎榜"
    assert plain["date"] == "2026-12-17"
    assert plain["items"][0]["code"] == "600519"
    failed = asyncio.run(run("unit-test-token", boom))
    assert failed["source"] == "东方财富龙虎榜"
    assert failed["items"][0]["reason"] == "日涨幅偏离值达到7%"


def test_official_limit_up_reason_uses_code_and_ignores_continue_text():
    assert shanghai_midnight_ms("2026-12-21") == shanghai_midnight_ms("20261221")
    params = limit_up_pool_params("20261221", 2, 500)
    assert params["page"] == 2
    assert params["size"] == 200
    assert params["date_ms"] == shanghai_midnight_ms("20261221")
    reasons = official_limit_up_reasons({
        "item": [
            {
                "ticker": "002212",
                "thscode": "002212.SZ",
                "limit_up_reason": "AI安全+智算云",
                "continue_day_text": "1连板",
            },
            {"ticker": "002212", "limit_up_reason": "不应覆盖"},
            {"ticker": "600000", "limit_up_reason": None},
            {"thscode": "bad", "limit_up_reason": "无效"},
        ]
    })
    assert reasons == {"002212": "AI安全+智算云"}
    assert official_limit_up_pages({"pagination": {"pages": 3}}) == 3
    assert official_limit_up_pages({"pagination": {"pages": 99}}) == 5


def _limit_pools():
    zt = {
        "total": 1,
        "quote_date": "2026-12-21",
        "rows": [{
            "code": "002212",
            "name": "天融信",
            "pct": 10.06,
            "boards": 1,
            "days": 4,
            "count_in_days": 2,
            "first_time": "10:52:00",
            "industry": "软件开发",
        }],
    }
    empty = {"total": 0, "quote_date": "2026-12-21", "rows": []}
    return {"zt": zt, "zb": empty, "dt": empty}


def test_limits_merge_official_reason_and_keep_days_boards():
    import app.market as market

    async def fake_pools(hub):
        return _limit_pools()

    async def fake_date(hub):
        return "20261221"

    async def fake_catalog(hub):
        return []

    async def fake_get(http, path, params=None, timeout=12.0):
        assert path == market.LIMIT_UP_POOL_PATH
        assert params["date_ms"] == shanghai_midnight_ms("20261221")
        return {
            "pagination": {"pages": 1},
            "item": [{
                "ticker": "002212",
                "limit_up_reason": "AI安全+智算云+千万级中标",
                "continue_day_text": "1连板",
            }],
        }

    async def forbid_public(*args, **kwargs):
        raise AssertionError("官方已有原因时不应再拉公开涨停揭秘")

    async def fake_limit_themes(hub, codes):
        return {}, [], False

    async def scenario():
        hub = Hub()
        saved = _patch(
            market,
            get_pools=fake_pools,
            _pool_date=fake_date,
            _load_catalog=fake_catalog,
            _load_limit_themes=fake_limit_themes,
            hithink_api_key=lambda: "unit-test-token",
            hithink_get=fake_get,
            _ths_limit_up_reasons=forbid_public,
        )
        try:
            data, _stale = await get_limits(hub)
        finally:
            _restore(market, saved)
            await hub.aclose()
        return data

    data = asyncio.run(scenario())
    row = data["zt"][0]
    assert row["board_label"] == "4天2板"
    assert row["reason"] == "AI安全+智算云+千万级中标"
    assert "1连板" not in row["reason"]
    assert "同花顺官方涨停原因" in data["source"]
    assert "unit-test-token" not in str(data)


def test_limits_without_key_or_reason_failure_still_returns_pool():
    import app.market as market

    async def fake_pools(hub):
        return _limit_pools()

    async def fake_date(hub):
        return "20261221"

    async def fake_catalog(hub):
        return []

    async def fake_limit_themes(hub, codes):
        return {}, [], False

    async def public_ok(hub, trade_date):
        assert trade_date == "20261221"
        return {"002212": "公开原因"}

    async def public_boom(hub, trade_date):
        raise UpstreamError("同花顺涨停原因", "失败")

    async def run(key, getter, public):
        hub = Hub()
        saved = _patch(
            market,
            get_pools=fake_pools,
            _pool_date=fake_date,
            _load_catalog=fake_catalog,
            _load_limit_themes=fake_limit_themes,
            hithink_api_key=lambda: key,
            hithink_get=getter,
            _ths_limit_up_reasons=public,
        )
        try:
            data, _stale = await get_limits(hub)
        finally:
            _restore(market, saved)
            await hub.aclose()
        return data

    async def forbid(*args, **kwargs):
        raise AssertionError("没有密钥时不应请求官方涨停池")

    async def boom(*args, **kwargs):
        raise UpstreamError("同花顺官方", "失败")

    public = asyncio.run(run(None, forbid, public_ok))
    assert public["zt"][0]["reason"] == "公开原因"
    assert public["zt"][0]["board_label"] == "4天2板"
    failed = asyncio.run(run("unit-test-token", boom, public_boom))
    assert failed["zt"][0]["code"] == "002212"
    assert failed["zt"][0]["reason"] == ""
    assert failed["zt"][0]["board_label"] == "4天2板"
    assert failed["source"] == "东方财富涨停专题"
