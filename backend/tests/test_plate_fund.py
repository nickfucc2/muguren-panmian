import asyncio
from datetime import datetime

from fastapi.testclient import TestClient

from app import market, plate_fund
from app.cache import UpstreamError
from app.clock import SH
from app.main import app


def _row(code: str, name: str, net: float) -> dict:
    return {"code": code, "name": name, "net": net}


def test_parse_plate_rows_reads_main_fund_diff():
    payload = {
        "code": 200,
        "data": {
            "plate_data": [
                {"secu_code": "cls82187", "secu_name": "机械设备", "main_fund_diff": 4092304986},
                {"secu_code": "cls80001", "secu_name": "家用电器", "main_fund_diff": -2336488229},
                {"secu_code": "", "secu_name": "无效", "main_fund_diff": 1},
            ]
        },
    }
    rows = plate_fund.parse_plate_rows(payload)
    assert [row["name"] for row in rows] == ["机械设备", "家用电器"]
    assert rows[0]["net"] == 4092304986


def test_rank_top_bottom_skips_zeros_and_caps_at_ten():
    rows = [_row(f"in{i}", f"流入{i}", 100 - i) for i in range(12)]
    rows += [_row(f"out{i}", f"流出{i}", -(50 - i)) for i in range(12)]
    rows.append(_row("flat", "平", 0))
    inflow, outflow = plate_fund.rank_top_bottom(rows)
    assert len(inflow) == 10
    assert len(outflow) == 10
    assert inflow[0]["name"] == "流入0"
    assert outflow[0]["name"] == "流出0"
    assert all(row["net"] > 0 for row in inflow)
    assert all(row["net"] < 0 for row in outflow)


def test_display_set_follows_latest_snapshot_but_keeps_history():
    state = plate_fund.empty_day("2026-12-24")
    first = [_row("a", "甲", 30e8), _row("b", "乙", 20e8), _row("c", "丙", -10e8), _row("d", "丁", -40e8)]
    second = [_row("a", "甲", 5e8), _row("b", "乙", 40e8), _row("c", "丙", -50e8), _row("d", "丁", -8e8)]
    plate_fund.record_snapshot(state, "industry", first, "09:31", "t1")
    plate_fund.record_snapshot(state, "industry", second, "09:32", "t2")
    chart = plate_fund.series_for_chart(state["kinds"]["industry"])
    names = [item["name"] for item in chart["series"]]
    assert names[0] == "乙"
    assert "甲" in names
    yi = next(item for item in chart["series"] if item["code"] == "b")
    assert yi["values"] == [20.0, 40.0]
    assert names == ["乙", "甲", "丙", "丁"]


def test_plate_dropping_out_of_latest_top_bottom_is_hidden():
    state = plate_fund.empty_day("2026-12-24")
    first = [_row(f"in{i}", f"流入{i}", (20 - i) * 1e8) for i in range(11)]
    first += [_row(f"out{i}", f"流出{i}", -(20 - i) * 1e8) for i in range(11)]
    second = [_row(f"in{i}", f"流入{i}", (30 - i) * 1e8) for i in range(1, 12)]
    second += [_row("in0", "流入0", 1e8)]
    second += [_row(f"out{i}", f"流出{i}", -(30 - i) * 1e8) for i in range(1, 12)]
    second += [_row("out0", "流出0", -1e8)]
    plate_fund.record_snapshot(state, "industry", first, "09:31", "t1")
    plate_fund.record_snapshot(state, "industry", second, "09:32", "t2")
    chart = plate_fund.series_for_chart(state["kinds"]["industry"])
    codes = [item["code"] for item in chart["series"]]
    assert "in0" not in codes
    assert "out0" not in codes
    assert "in1" in codes
    kept = next(item for item in chart["series"] if item["code"] == "in1")
    assert kept["values"] == [19.0, 29.0]
    assert len(chart["series"]) == 20


def test_missing_minute_stays_null_and_is_not_filled():
    state = plate_fund.empty_day("2026-12-24")
    plate_fund.record_snapshot(state, "industry", [_row("a", "甲", 2_0000_0000)], "09:31", "t1")
    plate_fund.record_snapshot(state, "industry", [_row("a", "甲", 3_0000_0000)], "09:33", "t3")
    chart = plate_fund.series_for_chart(state["kinds"]["industry"])
    assert chart["minutes"] == ["09:31", "09:33"]
    assert chart["series"][0]["values"] == [2.0, 3.0]


def test_disk_roundtrip_survives_new_hub(tmp_path, monkeypatch):
    monkeypatch.setattr("app.market.CACHE_DIR", tmp_path)
    state = plate_fund.empty_day("2026-12-24")
    plate_fund.record_snapshot(
        state,
        "concept",
        [_row("cls80201", "机器人概念", 7398545967)],
        "10:01",
        "2026-12-24T10:01:02+08:00",
    )
    plate_fund.write_day(state)

    class Hub:
        plate_fund = None

    loaded = plate_fund.load_today(Hub(), "2026-12-24")
    assert loaded["kinds"]["concept"]["minutes"]["10:01"]["cls80201"] == 7398545967
    assert (tmp_path / "plate-fund-2026-12-24.json").exists()


def test_failed_fetch_keeps_existing_series(tmp_path, monkeypatch):
    monkeypatch.setattr("app.market.CACHE_DIR", tmp_path)

    class Hub:
        plate_fund = None

    hub = Hub()
    now = datetime(2026, 12, 24, 10, 15, tzinfo=SH)
    state = plate_fund.load_today(hub, "2026-12-24")
    plate_fund.record_snapshot(state, "industry", [_row("a", "甲", 1e8)], "10:14", "prev")
    plate_fund.record_snapshot(state, "concept", [_row("b", "乙", -2e8)], "10:14", "prev")
    plate_fund.write_day(state)

    async def boom(_hub, kind):
        raise UpstreamError("财联社", "板块资金榜暂时没有返回")

    async def trade_ok(_hub, _now=None):
        return True

    monkeypatch.setattr(plate_fund, "fetch_plate_rows", boom)
    monkeypatch.setattr(plate_fund, "trade_date_ok", trade_ok)

    after = asyncio.run(plate_fund.collect_once(hub, now))
    assert after["kinds"]["industry"]["minutes"]["10:14"]["a"] == 1e8
    assert "10:15" not in after["kinds"]["industry"]["minutes"]
    payload = plate_fund.chart_payload(hub, "industry", now)
    assert payload["series"][0]["name"] == "甲"
    assert payload["empty_reason"] is None
    assert "保留已记下的分钟" in payload["note"]


def test_after_hours_without_samples_does_not_fake_close_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr("app.market.CACHE_DIR", tmp_path)

    class Hub:
        plate_fund = None

    hub = Hub()
    called = {"n": 0}

    async def fetch(_hub, kind):
        called["n"] += 1
        return [_row("a", "甲", 9e8)]

    monkeypatch.setattr(plate_fund, "fetch_plate_rows", fetch)
    now = datetime(2026, 12, 24, 16, 20, tzinfo=SH)
    asyncio.run(plate_fund.collect_once(hub, now))
    payload = plate_fund.chart_payload(hub, "industry", now)
    assert called["n"] == 0
    assert payload["series"] == []
    assert payload["empty_reason"]
    assert "收盘快照不会被画成分时" in payload["empty_reason"]


def test_collect_window_includes_close_minutes():
    assert plate_fund.in_collect_window(datetime(2026, 12, 24, 9, 30, tzinfo=SH))
    assert plate_fund.in_collect_window(datetime(2026, 12, 24, 11, 30, tzinfo=SH))
    assert plate_fund.in_collect_window(datetime(2026, 12, 24, 15, 0, tzinfo=SH))
    assert not plate_fund.in_collect_window(datetime(2026, 12, 24, 11, 31, tzinfo=SH))
    assert not plate_fund.in_collect_window(datetime(2026, 12, 24, 12, 0, tzinfo=SH))
    assert not plate_fund.in_collect_window(datetime(2026, 12, 26, 10, 0, tzinfo=SH))
    slots = plate_fund.session_slots()
    assert slots[0] == "09:30"
    assert "11:30" in slots
    assert slots[-1] == "15:00"
    assert "12:00" not in slots


def test_chart_payload_defaults_note_and_unit(tmp_path, monkeypatch):
    monkeypatch.setattr("app.market.CACHE_DIR", tmp_path)

    class Hub:
        plate_fund = None

    payload = plate_fund.chart_payload(Hub(), "industry", datetime(2026, 12, 24, 16, 0, tzinfo=SH))
    assert payload["kind"] == "industry"
    assert payload["unit"] == "亿元"
    assert "超大单+大单" in payload["note"]
    assert "公开源没有稳定的板块内主力净流入" not in payload["note"]
    assert payload["series"] == []


def test_flow_api_defaults_to_industry_and_does_not_need_board(tmp_path, monkeypatch):
    monkeypatch.setattr(market, "CACHE_DIR", tmp_path)
    with TestClient(app) as client:
        industry = client.get("/api/flow")
        assert industry.status_code == 200
        body = industry.json()
        assert body["ok"] is True
        data = body["data"]
        assert data["kind"] == "industry"
        assert data["unit"] == "亿元"
        assert "超大单+大单" in data["note"]
        assert "公开源没有稳定的板块内主力净流入" not in (data.get("note") or "")
        concept = client.get("/api/flow?kind=concept")
        assert concept.status_code == 200
        assert concept.json()["data"]["kind"] == "concept"
