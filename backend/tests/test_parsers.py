from app.clock import session_info
from app.parsers import (
    SHENWAN_2021_LEVEL1,
    board_text,
    is_shenwan_2021_level1,
    market_of,
    node_kind,
    parse_fenbu,
    parse_flow_rows,
    parse_limit_pool,
    parse_sina_industry_map,
    parse_sina_stock,
    parse_tencent_quotes,
    shenwan_level1_nodes,
    summarize_shenwan_board,
)
from datetime import datetime
from zoneinfo import ZoneInfo


INDUSTRY = (
    'var S_Finance_bankuai_sinaindustry = {"new_blhy":'
    '"new_blhy,玻璃行业,19,13.257894736842,0.61052631578947,4.8272992093217,'
    '740066129,12753588447,sh603021,10.000,4.400,0.400,*ST华鹏"};'
)

FENBU = {
    "data": {
        "qdate": 20261130,
        "fenbu": [
            {"-1": 10},
            {"-11": 2},
            {"0": 5},
            {"1": 20},
            {"11": 7},
        ],
    }
}

ZT = {
    "data": {
        "tc": 1,
        "qdate": 20261130,
        "pool": [{
            "c": "000158",
            "n": "常山北明",
            "p": 16800,
            "zdp": 10.02,
            "amount": 132829754,
            "ltsz": 26722813236.0,
            "hs": 0.497,
            "lbc": 3,
            "fbt": 92500,
            "lbt": 92500,
            "fund": 1781009445,
            "zbc": 0,
            "hybk": "IT服务Ⅱ",
            "zttj": {"days": 3, "ct": 3},
        }],
    }
}


def test_sina_industry_blob():
    rows = parse_sina_industry_map(INDUSTRY)
    assert rows[0]["id"] == "new_blhy"
    assert rows[0]["name"] == "玻璃行业"
    assert rows[0]["count"] == 19
    assert abs(rows[0]["pct"] - 4.8272992093217) < 1e-9
    assert rows[0]["leader_code"] == "603021"
    assert rows[0]["leader_name"] == "*ST华鹏"
    assert rows[0]["initials"] == "blhy"


def test_sina_stock_amount_and_amplitude():
    row = parse_sina_stock({
        "symbol": "sh603021",
        "code": "603021",
        "name": "*ST华鹏",
        "trade": "4.400",
        "pricechange": 0.4,
        "changepercent": 10,
        "settlement": "4.000",
        "open": "4.000",
        "high": "4.400",
        "low": "3.960",
        "volume": 6401300,
        "amount": 27366715,
        "ticktime": "15:00:00",
        "mktcap": 140777.1508,
        "nmc": 140777.1508,
        "turnoverratio": 2.00073,
    })
    assert row is not None
    assert row["price"] == 4.4
    assert row["pct"] == 10
    assert row["amount"] == 27366715
    assert abs(row["float_mv"] - 140777.1508 * 10000) < 1
    assert abs(row["amplitude"] - (4.4 - 3.96) / 4 * 100) < 1e-9
    assert row["st"] is True
    assert row["market"] == "sh"


def test_tencent_quote_fields():
    fields = [""] * 60
    fields[0] = "1"
    fields[1] = "贵州茅台"
    fields[2] = "600519"
    fields[3] = "1465.50"
    fields[4] = "1472.36"
    fields[5] = "1465.00"
    fields[30] = "20261130161448"
    fields[31] = "-6.86"
    fields[32] = "-0.47"
    fields[33] = "1490.00"
    fields[34] = "1456.36"
    fields[38] = "0.38"
    fields[43] = "2.28"
    fields[44] = "43.55"
    fields[45] = "62.08"
    fields[49] = "1.09"
    fields[57] = "700796.9842"
    text = 'v_sh600519="' + "~".join(fields) + '";'
    rows = parse_tencent_quotes(text)
    assert rows[0]["code"] == "600519"
    assert rows[0]["price"] == 1465.5
    assert rows[0]["pct"] == -0.47
    assert rows[0]["volume_ratio"] == 1.09
    assert rows[0]["float_mv"] == 43.55 * 1e8
    assert rows[0]["total_mv"] == 62.08 * 1e8
    assert rows[0]["turnover"] == 0.38
    assert abs(rows[0]["amount"] - 700796.9842 * 10000) < 1
    assert rows[0]["quote_time"] == "2026-11-30 16:14:48"


def test_fenbu_counts():
    parsed = parse_fenbu(FENBU)
    assert parsed["up"] == 27
    assert parsed["down"] == 12
    assert parsed["flat"] == 5
    assert parsed["limit_up_bucket"] == 7
    assert parsed["limit_down_bucket"] == 2
    assert parsed["quote_date"] == "2026-11-30"


def test_limit_pool_price_and_clock():
    parsed = parse_limit_pool(ZT, "zt")
    row = parsed["rows"][0]
    assert parsed["total"] == 1
    assert row["price"] == 16.8
    assert row["boards"] == 3
    assert row["first_time"] == "09:25:00"
    assert row["seal"] == 1781009445
    assert board_text(row) == "3天3板"


def test_flow_ratio_is_percent():
    rows = parse_flow_rows([{
        "category": "gn_zjtx",
        "name": "专精特新",
        "avg_changeratio": "0.0561055",
        "netamount": "8135040626.77",
        "inamount": "1",
        "outamount": "1",
        "ratioamount": "0.051322",
        "ts_symbol": "sz300946",
        "ts_name": "恒而达",
        "ts_trade": "34.74",
        "ts_changeratio": "0.2",
    }])
    assert abs(rows[0]["pct"] - 5.61055) < 1e-6
    assert abs(rows[0]["leader_pct"] - 20) < 1e-9
    assert rows[0]["leader_code"] == "300946"


def test_quote_date_accepts_slash_form():
    from app.parsers import quote_date

    assert quote_date("2026/11/30 18:31:11") == "2026-11-30"


def test_shenwan_2021_level1_rejects_other_taxonomies():
    assert is_shenwan_2021_level1(set(SHENWAN_2021_LEVEL1))
    assert not is_shenwan_2021_level1(set(SHENWAN_2021_LEVEL1) | {"玻璃行业"})
    assert not is_shenwan_2021_level1({"江苏板块", "广东板块"})
    assert node_kind("sw1_110000") == "industry"
    assert node_kind("sw2_270100") == "industry"
    assert node_kind("new_blhy") is None
    rows = [
        {"id": "sw1_110000", "name": "农林牧渔", "path": "A股/申万一级/农林牧渔"},
        {"id": "sw2_270100", "name": "半导体", "path": "A股/申万二级/半导体"},
        {"id": "new_blhy", "name": "玻璃行业", "path": "A股/新浪行业/玻璃行业"},
    ]
    for name in sorted(SHENWAN_2021_LEVEL1):
        if name == "农林牧渔":
            continue
        rows.append({"id": f"sw1_{name}", "name": name, "path": f"A股/申万一级/{name}"})
    picked = shenwan_level1_nodes(rows)
    assert {row["name"] for row in picked} == set(SHENWAN_2021_LEVEL1)
    assert all(row["id"].startswith("sw1_") for row in picked)
    try:
        shenwan_level1_nodes([{"id": "sw1_x", "name": "玻璃行业", "path": "A股/申万一级/玻璃行业"}])
    except ValueError as exc:
        assert "申万2021" in str(exc)
    else:
        raise AssertionError("东财或新浪式名称不应通过申万校验")


def test_shenwan_board_summary_uses_constituents():
    board = summarize_shenwan_board(
        {"id": "sw1_270000", "name": "电子", "pinyin": "dianzi", "initials": "dz"},
        [
            {"code": "600000", "name": "甲", "pct": 10, "amount": 100, "vs_open": 1},
            {"code": "600001", "name": "乙", "pct": -2, "amount": 50, "vs_open": -1},
            {"code": "600002", "name": "丙", "pct": 0, "amount": None, "vs_open": None},
        ],
    )
    assert board["source"] == "申万一级（2021）"
    assert board["standard"] == "申万2021一级"
    assert board["count"] == 3
    assert board["up"] == 1 and board["down"] == 1 and board["flat"] == 1
    assert abs(board["pct"] - (8 / 3)) < 1e-9
    assert board["leader_code"] == "600000"
    assert board["leader_name"] == "甲"
    assert board["amount"] == 150


def test_market_buckets():
    assert market_of("600519") == "sh"
    assert market_of("000001") == "sz"
    assert market_of("300750") == "chinext"
    assert market_of("688981") == "star"
    assert market_of("920092") == "bse"
    assert market_of("830001") == "bse"


def test_session_clock_on_a_known_monday():
    sh = ZoneInfo("Asia/Shanghai")
    morning = session_info(datetime(2026, 11, 30, 10, 0, tzinfo=sh))
    lunch = session_info(datetime(2026, 11, 30, 12, 0, tzinfo=sh))
    closed = session_info(datetime(2026, 11, 30, 16, 0, tzinfo=sh))
    weekend = session_info(datetime(2026, 11, 28, 11, 0, tzinfo=sh))
    auction = session_info(datetime(2026, 11, 30, 9, 20, tzinfo=sh))
    assert morning["phase"] == "morning" and morning["active"] and not morning["recap_ready"]
    assert lunch["phase"] == "lunch" and not lunch["active"]
    assert closed["phase"] == "closed" and closed["recap_ready"]
    assert weekend["phase"] == "weekend" and weekend["recap_ready"]
    assert auction["phase"] == "auction" and auction["active"]
    assert morning["polls"]["indices"] == 4
    assert closed["polls"]["indices"] == 180
