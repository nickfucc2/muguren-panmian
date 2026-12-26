from fastapi.testclient import TestClient

from app import plate_fund
from app.main import app


def _row(code: str, name: str, net: float, pct: float | None = None) -> dict:
    return {
        "code": code,
        "name": name,
        "net": net,
        "net_yi": round(net / plate_fund.YI, 2),
        "pct": pct,
        "up": None,
        "down": None,
        "limit_up": None,
        "limit_down": None,
        "leader": None,
    }


def test_parse_plate_rows_reads_net_pct_counts_and_leader():
    payload = {
        "code": 200,
        "data": {
            "plate_data": [
                {
                    "secu_code": "cls81990",
                    "secu_name": "非银金融",
                    "main_fund_diff": 570943596,
                    "change": 0.0036,
                    "limit_up": 46,
                    "limit_down": 21,
                    "limit_up_num": 1,
                    "limit_down_num": 0,
                    "first_stock": {
                        "secu_code": "sh600120",
                        "secu_name": "浙江东方",
                        "change": 0.0991,
                    },
                },
                {
                    "secu_code": "cls82261",
                    "secu_name": "电子",
                    "main_fund_diff": -14349976802,
                    "change": -0.0463,
                    "limit_up": 22,
                    "limit_down": 514,
                    "limit_up_num": 1,
                    "limit_down_num": 4,
                    "first_stock": {
                        "secu_code": "sz001326",
                        "secu_name": "联域股份",
                        "change": 0.0974,
                    },
                },
                {"secu_code": "", "secu_name": "无效", "main_fund_diff": 1},
            ]
        },
    }
    rows = plate_fund.parse_plate_rows(payload)
    assert [row["name"] for row in rows] == ["非银金融", "电子"]
    assert rows[0]["net"] == 570943596
    assert rows[0]["net_yi"] == 5.71
    assert rows[0]["pct"] == 0.36
    assert rows[0]["up"] == 46
    assert rows[0]["down"] == 21
    assert rows[0]["limit_up"] == 1
    assert rows[0]["limit_down"] == 0
    assert rows[0]["leader"] == {"code": "600120", "name": "浙江东方", "pct": 9.91}
    assert rows[1]["net_yi"] == -143.5
    assert rows[1]["leader"] == {"code": "001326", "name": "联域股份", "pct": 9.74}


def test_rank_top_bottom_skips_zeros_and_caps_at_limit():
    rows = [_row(f"in{i}", f"流入{i}", (100 - i) * 1e7) for i in range(25)]
    rows += [_row(f"out{i}", f"流出{i}", -(50 - i) * 1e7) for i in range(25)]
    rows.append(_row("flat", "平", 0))
    inflow, outflow = plate_fund.rank_top_bottom(rows)
    assert len(inflow) == plate_fund.TOP_N
    assert len(outflow) == plate_fund.TOP_N
    assert inflow[0]["name"] == "流入0"
    assert outflow[0]["name"] == "流出0"
    assert all(row["net"] > 0 for row in inflow)
    assert all(row["net"] < 0 for row in outflow)


def test_summarize_rows_computes_counts_and_totals():
    rows = [
        _row("a", "甲", 10e8, 2.5),
        _row("b", "乙", 5e8, 1.0),
        _row("c", "丙", 0, 0.0),
        _row("d", "丁", -30e8, -3.2),
    ]
    summary = plate_fund.summarize_rows(rows)
    assert summary == {
        "total": 4,
        "inflow_count": 2,
        "outflow_count": 1,
        "flat_count": 1,
        "inflow_yi": 15.0,
        "outflow_yi": -30.0,
        "net_yi": -15.0,
    }


def test_board_payload_structure():
    rows = [_row("a", "非银金融", 6e8, 0.4), _row("b", "电子", -140e8, -4.5)]
    payload = plate_fund.board_payload("industry", rows)
    assert payload["kind"] == "industry"
    assert payload["unit"] == "亿元"
    assert payload["source"] == "财联社"
    assert "超大单+大单" in payload["note"]
    assert len(payload["inflow"]) == 1
    assert len(payload["outflow"]) == 1
    assert payload["summary"]["inflow_count"] == 1
    assert payload["summary"]["outflow_count"] == 1


def test_flow_api_returns_inflow_outflow_and_summary(monkeypatch):
    async def fake_fetch(_hub, kind):
        if kind == "concept":
            return [_row("cls80130", "稀土永磁", 13.77e8, 0.6), _row("cls80457", "芯片产业链", -145.31e8, -3.92)]
        return [_row("cls81990", "非银金融", 5.71e8, 0.36), _row("cls82261", "电子", -143.5e8, -4.63)]

    monkeypatch.setattr(plate_fund, "fetch_plate_rows", fake_fetch)

    with TestClient(app) as client:
        industry = client.get("/api/flow")
        assert industry.status_code == 200
        body = industry.json()
        assert body["ok"] is True
        data = body["data"]
        assert data["kind"] == "industry"
        assert data["unit"] == "亿元"
        assert data["inflow"][0]["name"] == "非银金融"
        assert data["outflow"][0]["name"] == "电子"
        assert data["summary"]["total"] == 2

        concept = client.get("/api/flow?kind=concept")
        assert concept.status_code == 200
        cdata = concept.json()["data"]
        assert cdata["kind"] == "concept"
        assert cdata["inflow"][0]["name"] == "稀土永磁"
        assert cdata["outflow"][0]["name"] == "芯片产业链"
        assert cdata["outflow"][0]["board_id"] == "cls80457"
        assert cdata["outflow"][0]["board_source"] == "cls"


def test_parse_cls_plate_stocks_filters_dedupes_and_caps():
    payload = {
        "code": 200,
        "data": {
            "stocks": [
                {"secu_code": "sz300340", "secu_name": "科恒股份", "is_core": 0, "change": 0.2003, "last_px": 8.21, "cmc": 22e8},
                {"secu_code": "sz300340", "secu_name": "科恒股份", "is_core": 0, "change": 0.2003, "last_px": 8.21, "cmc": 22e8},
                {"secu_code": "sh600111", "secu_name": "北方稀土", "is_core": 1, "change": 0.015, "last_px": 25.0, "cmc": 900e8},
                {"secu_code": "hk00700", "secu_name": "腾讯控股", "is_core": 1, "change": 0.02},
                {"secu_code": "sz000831", "secu_name": "中国稀土", "is_core": 0, "change": -0.02, "last_px": 30.0},
            ]
        },
    }
    rows, truncated = plate_fund.parse_cls_plate_stocks(payload, limit=2)
    assert truncated is True
    assert [row["code"] for row in rows] == ["600111", "300340"]
    assert rows[0]["name"] == "北方稀土"
    assert rows[0]["pct"] == 1.5
    assert rows[1]["pct"] == 20.03


def test_attach_board_targets_prefers_sw_and_ths_then_falls_back_to_cls():
    import asyncio

    class FakeHub:
        board_meta = {
            "sw1_801790": {"name": "非银金融"},
            "sw2_801791": {"name": "证券"},
            "ths_300800": {"name": "稀土永磁"},
            "ths_301200": {"name": "5G"},
        }

    hub = FakeHub()
    ind = asyncio.run(
        plate_fund._attach_board_targets(
            hub,
            "industry",
            [_row("cls81990", "非银金融", 5e8), _row("cls81985", "证券", 3e8), _row("cls99999", "特色赛道", 1e8)],
        )
    )
    assert ind[0]["board_id"] == "sw1_801790" and ind[0]["board_source"] == "sw"
    assert ind[1]["board_id"] == "sw2_801791" and ind[1]["board_source"] == "sw"
    assert ind[2]["board_id"] == "cls99999" and ind[2]["board_source"] == "cls"

    con = asyncio.run(
        plate_fund._attach_board_targets(
            hub,
            "concept",
            [_row("cls80130", "稀土永磁", 13e8), _row("cls80555", "5G概念", -10e8), _row("cls80457", "芯片产业链", -145e8)],
        )
    )
    assert con[0]["board_id"] == "ths_300800" and con[0]["board_source"] == "ths"
    assert con[1]["board_id"] == "ths_301200" and con[1]["board_source"] == "ths"
    assert con[2]["board_id"] == "cls80457" and con[2]["board_source"] == "cls"
