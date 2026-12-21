"""两市成交额：5 分钟柱按结束时刻对齐，缺数据时留空。"""

import json
from datetime import date, datetime, time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.cache import UpstreamError
from app.clock import SH, now_sh
from app.main import app
from app.market import Hub, get_market_turnover
from app.parsers import parse_tencent_quotes
from app.turnover import (
    KBar,
    SESSION_BAR_ENDS,
    TURNOVER_SYMBOLS,
    compose_turnover,
    cumulative_same_time,
    full_day_amount,
    parse_sina_kline,
)


def _bars(day: date, amount: float = 1e9, drop: set[time] | None = None) -> list[KBar]:
    skipped = drop or set()
    return [
        KBar(datetime(day.year, day.month, day.day, end.hour, end.minute, tzinfo=SH), amount)
        for end in SESSION_BAR_ENDS
        if end not in skipped
    ]


def _live(day: str, each: float, clock: str) -> dict:
    stamp = f"{day} {clock}"
    return {
        "sh000001": {"amount": each, "quote_date": day, "quote_time": stamp},
        "sz399106": {"amount": each, "quote_date": day, "quote_time": stamp},
    }


def test_bar_ends_are_session_close_times():
    assert len(SESSION_BAR_ENDS) == 48
    assert SESSION_BAR_ENDS[0] == time(9, 35)
    assert time(11, 30) in SESSION_BAR_ENDS
    assert time(13, 0) not in SESSION_BAR_ENDS
    assert SESSION_BAR_ENDS[24] == time(13, 5)
    assert SESSION_BAR_ENDS[-1] == time(15, 0)
    assert "sz399001" not in TURNOVER_SYMBOLS
    assert TURNOVER_SYMBOLS == ("sh000001", "sz399106")


def test_parse_sina_kline_amount_is_yuan_and_dedupes():
    payload = [
        {"day": "2026-12-18 09:35:00", "amount": "67344044032.0000"},
        {"day": "bad", "amount": "1"},
        {"day": "2026-12-18 09:40:00", "amount": "—"},
    ]
    bars = parse_sina_kline(payload)
    assert len(bars) == 1
    assert bars[0].end.hour == 9 and bars[0].end.minute == 35
    assert bars[0].amount == 67344044032.0
    with pytest.raises(ValueError):
        parse_sina_kline({"day": "2026-12-18 09:35:00"})


def test_tencent_index_amount_unit_is_wan_yuan():
    fields = ["0"] * 58
    fields[1] = "上证指数"
    fields[2] = "000001"
    fields[3] = "3626"
    fields[30] = "20261221143000"
    fields[31] = "6"
    fields[32] = "0.17"
    fields[33] = "3635"
    fields[34] = "3613"
    fields[57] = "55207225.4591"
    text = 'v_sh000001="' + "~".join(fields) + '";'
    row = parse_tencent_quotes(text)[0]
    assert row["amount"] == pytest.approx(552072254591.0)


def test_same_time_at_bar_end_excludes_the_next_bar():
    day = {end: 1e9 for end in SESSION_BAR_ENDS}
    through_1430 = cumulative_same_time(day, time(14, 30))
    assert through_1430 == pytest.approx(42 * 1e9)
    assert cumulative_same_time(day, time(14, 33)) == pytest.approx(42 * 1e9 + 0.6 * 1e9)
    assert cumulative_same_time(day, time(11, 30)) == pytest.approx(24 * 1e9)
    assert cumulative_same_time(day, time(12, 10)) == pytest.approx(24 * 1e9)
    assert cumulative_same_time(day, time(15, 0)) == pytest.approx(full_day_amount(day))
    assert cumulative_same_time(day, time(9, 30)) is None


def test_missing_bar_is_none_not_zero():
    day = {end: 1e9 for end in SESSION_BAR_ENDS if end != time(14, 30)}
    assert cumulative_same_time(day, time(14, 33)) is None
    assert cumulative_same_time(day, time(14, 30)) is None


def test_intraday_change_matches_reference_shape():
    prev = date(2026, 12, 18)
    now = datetime(2026, 12, 21, 14, 30, tzinfo=SH)
    # 42 根已结束柱 × 两市。今天多出来的 487 亿就是较昨同期。
    each = (42 * 2e9 + 487 * 1e8) / 2
    result = compose_turnover(_bars(prev), _bars(prev), _live("2026-12-21", each, "14:30:00"), now)
    assert result["mode"] == "same_time"
    assert result["compare_at"] == "14:30:00"
    assert result["prev_date"] == "2026-12-18"
    assert result["symbols"] == ["sh000001", "sz399106"]
    assert round(result["change"] / 1e8) == 487
    assert result["amount"] == pytest.approx(42 * 2e9 + 487 * 1e8)


def test_mid_bar_prorates_previous_session():
    prev = date(2026, 12, 18)
    now = datetime(2026, 12, 21, 14, 33, tzinfo=SH)
    today = 42 * 2e9
    result = compose_turnover(_bars(prev), _bars(prev), _live("2026-12-21", today / 2, "14:33:00"), now)
    assert result["change"] == pytest.approx(-0.6 * 2e9)
    assert round(result["change"] / 1e8) == -12


def test_lunch_aligns_to_morning_close():
    prev = date(2026, 12, 18)
    now = datetime(2026, 12, 21, 12, 10, tzinfo=SH)
    morning = 24 * 2e9
    result = compose_turnover(_bars(prev), _bars(prev), _live("2026-12-21", morning / 2, "12:10:00"), now)
    assert result["mode"] == "same_time"
    assert result["compare_at"] == "11:30:00"
    assert result["change"] == pytest.approx(0)


def test_opening_bar_is_unavailable():
    prev = date(2026, 12, 18)
    now = datetime(2026, 12, 21, 9, 32, tzinfo=SH)
    result = compose_turnover(_bars(prev), _bars(prev), _live("2026-12-21", 1e10, "09:32:00"), now)
    assert result["mode"] == "unavailable"
    assert result["amount"] is None
    assert result["change"] is None


def test_preopen_compares_previous_full_sessions():
    older = date(2026, 12, 17)
    prev = date(2026, 12, 18)
    now = datetime(2026, 12, 21, 8, 0, tzinfo=SH)
    live_total = 100 * 1e8
    result = compose_turnover(
        _bars(older, 1e9) + _bars(prev, 2e9),
        _bars(older, 1e9) + _bars(prev, 2e9),
        _live("2026-12-18", live_total / 2, "15:00:00"),
        now,
    )
    assert result["mode"] == "full_day"
    assert result["compare_at"] == "15:00:00"
    assert result["prev_date"] == "2026-12-17"
    assert result["amount"] == pytest.approx(live_total)
    assert result["prev_amount"] == pytest.approx(48 * 2e9)


def test_after_close_uses_full_day_not_partial():
    prev = date(2026, 12, 18)
    today = date(2026, 12, 21)
    now = datetime(2026, 12, 21, 15, 10, tzinfo=SH)
    live_total = 13000 * 1e8
    result = compose_turnover(
        _bars(prev, 1e9) + _bars(today, 1e9),
        _bars(prev, 1e9) + _bars(today, 1e9),
        _live("2026-12-21", live_total / 2, "15:00:05"),
        now,
    )
    assert result["mode"] == "full_day"
    assert result["amount"] == pytest.approx(live_total)
    assert result["prev_amount"] == pytest.approx(48 * 2e9)
    assert result["prev_date"] == "2026-12-18"


def test_holiday_without_today_quote_keeps_last_full_day():
    older = date(2026, 12, 17)
    prev = date(2026, 12, 18)
    now = datetime(2026, 12, 23, 10, 0, tzinfo=SH)
    result = compose_turnover(
        _bars(older, 1e9) + _bars(prev, 3e9),
        _bars(older, 1e9) + _bars(prev, 3e9),
        _live("2026-12-18", 3e9, "15:00:00"),
        now,
    )
    assert result["mode"] == "full_day"
    assert result["amount"] == pytest.approx(6e9)
    assert result["prev_date"] == "2026-12-17"


def test_incomplete_previous_day_is_blank():
    prev = date(2026, 12, 18)
    now = datetime(2026, 12, 21, 14, 30, tzinfo=SH)
    result = compose_turnover(
        _bars(prev, drop={time(10, 0)}),
        _bars(prev),
        _live("2026-12-21", 1e11, "14:30:00"),
        now,
    )
    assert result["amount"] is None
    assert result["change"] is None


def _tencent(symbol: str, name: str, amount_wan: str, stamp: str) -> str:
    fields = ["0"] * 58
    fields[1] = name
    fields[2] = symbol[2:]
    fields[3] = "1"
    fields[30] = stamp
    fields[31] = "1"
    fields[32] = "0.1"
    fields[33] = "1"
    fields[34] = "1"
    fields[57] = amount_wan
    return f'v_{symbol}="' + "~".join(fields) + '";'


class _Http:
    def __init__(self, payload: bytes, text: str, fail: bool = False) -> None:
        self.payload = payload
        self.text = text
        self.fail = fail
        self.calls: list[tuple[str, dict | None]] = []

    async def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params))
        if self.fail:
            raise httpx.ConnectError("down")

        class Resp:
            def raise_for_status(self):
                return None

        resp = Resp()
        if "getKLineData" in url:
            resp.content = self.payload
        else:
            resp.content = self.text.encode("gbk")
        return resp


def _kline_bytes(days: list[date]) -> bytes:
    rows = []
    for day in days:
        for end in SESSION_BAR_ENDS:
            rows.append({"day": f"{day.isoformat()} {end.strftime('%H:%M:%S')}", "open": "1", "close": "1", "amount": "1000000000.0000"})
    return json.dumps(rows).encode()


def test_turnover_cache_does_not_reload_kline_history(monkeypatch):
    frozen = datetime(2026, 12, 21, 14, 30, tzinfo=SH)
    monkeypatch.setattr("app.market.now_sh", lambda now=None: frozen if now is None else now_sh(now))
    today = date(2026, 12, 21)
    prev = date(2026, 12, 18)
    older = date(2026, 12, 17)
    stamp = "20261221143000"
    text = _tencent("sh000001", "上证指数", "60000000", stamp) + _tencent("sz399106", "深证综指", "60000000", stamp)
    http = _Http(_kline_bytes([older, prev, today]), text)
    hub = Hub()
    real = hub.http
    hub.http = http

    async def run():
        try:
            first, _stale = await get_market_turnover(hub)
            sina_calls = [url for url, _params in http.calls if "getKLineData" in url]
            assert len(sina_calls) == 2
            assert all("sz399001" not in url for url, _params in http.calls)
            assert all((params or {}).get("symbol") != "sz399001" for _url, params in http.calls)
            joined = ",".join(url for url, _params in http.calls)
            assert "sh000001,sz399106" in joined
            assert "sz399001" not in joined
            second, _stale2 = await get_market_turnover(hub)
            sina_again = [url for url, _params in http.calls if "getKLineData" in url]
            assert len(sina_again) == 2
            assert second["amount"] == first["amount"]
            assert first["amount"] is not None
            assert first["change"] is not None
        finally:
            await real.aclose()

    import asyncio

    asyncio.run(run())


def test_turnover_failure_returns_blank_without_raising():
    hub = Hub()
    real = hub.http
    hub.http = _Http(b"[]", "", fail=True)

    async def run():
        try:
            payload, _stale = await get_market_turnover(hub)
        finally:
            await real.aclose()
        assert payload["amount"] is None
        assert payload["change"] is None
        assert payload["mode"] == "unavailable"

    import asyncio

    asyncio.run(run())


def test_turnover_route_failure_does_not_fail_the_request(monkeypatch):
    async def boom(_hub):
        raise UpstreamError("新浪K线", "超时")

    monkeypatch.setattr("app.api_router.get_market_turnover", boom)
    with TestClient(app) as client:
        response = client.get("/api/turnover")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["data"]["amount"] is None
    assert body["data"]["change"] is None
