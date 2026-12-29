from app.clock import session_info
from app.parsers import (
    SHENWAN_2021_LEVEL1,
    expand_truncated_sw2,
    board_text,
    days_boards_text,
    is_noise_theme,
    is_shenwan_2021_level1,
    market_of,
    node_kind,
    parse_fenbu,
    parse_flow_rows,
    parse_limit_pool,
    parse_ths_limit_up_reasons,
    parse_sina_industry_map,
    parse_sina_stock,
    parse_tencent_quotes,
    ladder_for_members,
    lhb_rows,
    shenwan_family,
    shenwan_level1_nodes,
    shenwan_level2_children,
    summarize_shenwan_board,
    parse_ths_concept_stocks,
    parse_ths_gn_section,
    parse_ths_stock_concepts,
    primary_theme,
    move_strength,
    dedupe_moves,
    OTHER_THEME_GROUP,
    build_sw2_to_sw1_map,
    cluster_limit_themes,
    limit_review_tables,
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
    assert days_boards_text(row) == "3天3板"
    assert days_boards_text({"days": 1, "count_in_days": 1, "boards": 1}) == "首板"
    assert days_boards_text({"days": 4, "count_in_days": 2, "boards": 1}) == "4天2板"
    assert days_boards_text({"days": 0, "count_in_days": 0, "boards": None}) is None
    assert board_text({"days": 1, "count_in_days": 1, "boards": 1}) == "首板"
    assert board_text({"days": None, "count_in_days": None, "boards": 2}) == "2连板"


def test_limit_down_without_fbt_uses_last_time():
    parsed = parse_limit_pool({
        "data": {
            "tc": 1,
            "qdate": 20261217,
            "pool": [{
                "c": "000926",
                "n": "福星股份",
                "p": 3200,
                "zdp": -10.28,
                "lbt": 101936,
                "fund": 3512755,
                "hybk": "房地产开",
            }],
        }
    }, "dt")
    row = parsed["rows"][0]
    assert row["first_time"] == "10:19:36"
    assert row["last_time"] == "10:19:36"
    assert parsed["total"] == 1
    assert days_boards_text(row) is None


def test_ths_limit_up_reasons_keep_code_and_skip_blank():
    reasons, pages = parse_ths_limit_up_reasons({
        "status_code": 0,
        "data": {
            "page": {"count": 2},
            "info": [
                {"code": "002212", "name": "天融信", "reason_type": "AI安全+智算云", "high_days": "4天2板"},
                {"code": "002212", "reason_type": "重复不覆盖"},
                {"code": "000001", "reason_type": "  "},
                {"code": "bad", "reason_type": "无效代码"},
            ],
        },
    })
    assert pages == 2
    assert reasons == {"002212": "AI安全+智算云"}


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


def _catalog_for_level2():
    rows = []
    for name in SHENWAN_2021_LEVEL1:
        family = {
            "电子": "270",
            "传媒": "720",
            "交通运输": "420",
            "社会服务": "460",
            "美容护理": "770",
        }.get(name, "110")
        rows.append({"id": f"sw1_{family}000", "name": name, "path": f"A股/申万一级/{name}"})
    rows.extend([
        {"id": "sw2_270100", "name": "半导体", "path": "A股/申万二级/半导体"},
        {"id": "sw2_270600", "name": "电子化学品Ⅱ", "path": "A股/申万二级/电子化学品Ⅱ"},
        {"id": "sw2_721000", "name": "电视广播Ⅱ", "path": "A股/申万二级/电视广播Ⅱ"},
        {"id": "sw2_421100", "name": "航运港口", "path": "A股/申万二级/航运港口"},
        {"id": "sw2_461000", "name": "教育", "path": "A股/申万二级/教育"},
        {"id": "sw2_770100", "name": "个护用品", "path": "A股/申万二级/个护用品"},
        {"id": "sw2_770200", "name": "化妆品", "path": "A股/申万二级/化妆品"},
        {"id": "sw2_770300", "name": "医疗美容", "path": "A股/申万二级/医疗美容"},
        {"id": "sw2_340500", "name": "白酒Ⅱ", "path": "A股/申万二级/白酒Ⅱ"},
        {"id": "sw2_630500", "name": "光伏设备", "path": "A股/申万二级/光伏设备"},
        {"id": "sw2_710300", "name": "IT服务Ⅱ", "path": "A股/申万二级/IT服务Ⅱ"},
        {"id": "new_blhy", "name": "玻璃行业", "path": "A股/新浪行业/玻璃行业"},
    ])
    # 凑满二级数量门槛，其余用已有的 2021 特征名不会重复进集合。
    seq = 0
    while len([row for row in rows if str(row["id"]).startswith("sw2_")]) < 120:
        seq += 1
        rows.append({"id": f"sw2_110{seq:03d}", "name": "种植业", "path": "A股/申万二级/种植业"})
    return rows


def test_shenwan_level2_drilldown_follows_parent_code():
    catalog = _catalog_for_level2()
    assert shenwan_family("sw2_270100") == "270"
    assert shenwan_family("sw2_721000") == "720"
    assert shenwan_family("sw2_421100") == "420"
    assert shenwan_family("sw2_461000") == "460"
    electronics = {row["name"] for row in shenwan_level2_children(catalog, "sw1_270000")}
    assert electronics == {"半导体", "电子化学品Ⅱ"}
    media = {row["name"] for row in shenwan_level2_children(catalog, "sw1_720000")}
    assert "电视广播Ⅱ" in media
    assert "半导体" not in media
    beauty = {row["name"] for row in shenwan_level2_children(catalog, "sw1_770000")}
    assert beauty == {"个护用品", "化妆品", "医疗美容"}
    try:
        shenwan_level2_children(catalog, "sw1_999000")
    except ValueError as exc:
        assert "没有这个申万一级" in str(exc)
    else:
        raise AssertionError("不存在的一级不应返回别的行业")


def test_ths_concept_section_and_stocks():
    payload = {
        "4": {"platecode": "885343", "platename": "稀土永磁", "cid": "300382", "199112": 4.64},
        "9": {"platecode": "885376", "platename": "苹果概念", "cid": "300309", "199112": -1.44},
    }
    for index in range(40):
        payload[f"n{index}"] = {
            "platecode": f"88{index:04d}",
            "platename": f"概念{index}",
            "cid": str(200000 + index),
            "199112": 0.1,
        }
    section = "<input id='gnSection' value='" + __import__("json").dumps(payload, ensure_ascii=False) + "'>"
    rows = parse_ths_gn_section(section)
    assert node_kind("ths_300382") == "concept"
    assert any(row["id"] == "ths_300382" and row["name"] == "稀土永磁" and row["pct"] == 4.64 for row in rows)
    table = """
    <table><tbody>
    <tr><td>1</td><td><a>000831</a></td><td><a>中国稀土</a></td></tr>
    <tr><td>2</td><td><a>600111</a></td><td><a>北方稀土</a></td></tr>
    </tbody></table>
    <div class="m-pager"><a page="1"></a><a page="3"></a><span>1/3</span></div>
    """
    stocks, pages = parse_ths_concept_stocks(table)
    assert pages == 3
    assert [row["code"] for row in stocks] == ["000831", "600111"]
    assert stocks[0]["name"] == "中国稀土"


CONCEPT_PAGE = """
<title>贵州茅台(600519) 概念题材_F10</title>
<a topStock="601579,600467" class="J_popLink" href="javascript:void(0);" cid="301496"
    tag="白酒概念">白酒概念</a>
<a cid="306750" tag="超级品牌">超级品牌</a>
<a tag="国企改革" cid="309034">国企改革</a>
<a cid="301496" tag="白酒概念">白酒概念</a>
<td class="gnName" clid="885525">白酒概念</td>
"""


def test_ths_stock_concepts_keep_f10_order_and_drop_duplicates():
    rows = parse_ths_stock_concepts(CONCEPT_PAGE)
    assert rows == [
        {"cid": "301496", "name": "白酒概念"},
        {"cid": "306750", "name": "超级品牌"},
        {"cid": "309034", "name": "国企改革"},
    ]
    assert parse_ths_stock_concepts("<title>概念题材</title><table></table>") == []
    try:
        parse_ths_stock_concepts("<html>登录</html>")
    except ValueError as exc:
        assert "概念题材" in str(exc)
    else:
        raise AssertionError("拦截页不能当成没有概念")


def test_primary_theme_is_highest_gain_concept_not_industry():
    concepts = parse_ths_stock_concepts(CONCEPT_PAGE)
    catalog = [
        {"id": "ths_301496", "name": "白酒概念", "pct": 1.2},
        {"id": "ths_306750", "cid": "306750", "name": "超级品牌", "pct": 4.5},
        {"id": "sw2_270100", "name": "白酒", "pct": 9.9},
    ]
    def roles(theme):
        return [(tag["role"], tag["name"]) for tag in theme["tags"]]

    theme = primary_theme(concepts, catalog)
    assert theme is not None
    assert roles(theme) == [("hot", "超级品牌"), ("extra", "白酒概念")]
    assert theme["tags"][0]["name"] != "白酒"
    assert theme["others"] == [
        {"name": "国企改革", "pct": None},
    ]
    # 相关和最热不是同一个：两行都留。同名优先于编号。降权水标签（国企改革）不拿来凑第三个。
    on_baijiu = primary_theme(concepts, catalog, {"id": "ths_301496", "name": "白酒概念"})
    assert roles(on_baijiu) == [("relevant", "白酒概念"), ("hot", "超级品牌")]
    assert on_baijiu["others"] == [{"name": "国企改革", "pct": None}]
    exact_over_id = primary_theme(
        concepts,
        catalog,
        {"id": "ths_301496", "name": "超级品牌"},
    )
    assert roles(exact_over_id) == [("both", "超级品牌"), ("extra", "白酒概念")]
    by_id = primary_theme(concepts, catalog, {"id": "ths_301496", "name": "食品饮料"})
    assert roles(by_id) == [("relevant", "白酒概念"), ("hot", "超级品牌")]
    # 多个名称包含时，相关取涨幅更高的；有同名则相关用同名，最热仍单独保留。其余按涨幅补到三个。
    chip_concepts = [
        {"cid": "1", "name": "芯片概念"},
        {"cid": "2", "name": "存储芯片"},
        {"cid": "3", "name": "芯片"},
    ]
    chip_catalog = [
        {"id": "ths_1", "name": "芯片概念", "pct": 1.0},
        {"id": "ths_2", "name": "存储芯片", "pct": 3.0},
        {"id": "ths_3", "name": "芯片", "pct": 0.2},
    ]
    assert roles(primary_theme(chip_concepts[:2], chip_catalog, {"id": "sw1_270000", "name": "芯片"})) == [
        ("both", "存储芯片"),
        ("extra", "芯片概念"),
    ]
    assert roles(primary_theme(chip_concepts, chip_catalog, {"id": "sw1_270000", "name": "芯片"})) == [
        ("relevant", "芯片"),
        ("hot", "存储芯片"),
        ("extra", "芯片概念"),
    ]
    # 申万板块名对不上任何概念时，先留今日涨幅最高，再按涨幅补。
    fallback = primary_theme(concepts, catalog, {"id": "sw1_340000", "name": "食品饮料"})
    assert roles(fallback) == [("hot", "超级品牌"), ("extra", "白酒概念")]
    tied = [
        {"cid": "1", "name": "甲"},
        {"cid": "2", "name": "乙"},
    ]
    tie_catalog = [
        {"id": "ths_1", "name": "甲", "pct": 2.0},
        {"id": "ths_2", "name": "乙", "pct": 2.0},
    ]
    assert primary_theme(tied, tie_catalog)["tags"][0]["name"] == "甲"
    by_name = primary_theme(
        [{"cid": "999", "name": "白酒概念"}],
        [{"id": "ths_301496", "name": "白酒概念", "pct": -0.4}],
    )
    assert by_name["tags"][0]["id"] == "ths_301496"
    # 目录为空时仍按同花顺 F10 非水核心题材兜底，避免大面积空白。
    empty_cat = primary_theme(concepts, [])
    assert roles(empty_cat) == [("extra", "白酒概念"), ("extra", "超级品牌")]
    assert empty_cat["others"] == [{"name": "国企改革", "pct": None}]
    assert primary_theme([], catalog) is None
    # 只有水标签时用它兜底，不返回空白。
    only_noise = primary_theme([{"cid": "309034", "name": "国企改革"}], catalog)
    assert roles(only_noise) == [("extra", "国企改革")]


def test_primary_theme_fills_to_three_with_f10_fallback_and_demotes_noise():
    concepts = [
        {"cid": "1", "name": "电子身份证"},
        {"cid": "2", "name": "MLOps概念"},
        {"cid": "3", "name": "数据安全"},
        {"cid": "4", "name": "华为鲲鹏"},
        {"cid": "5", "name": "数字货币"},
        {"cid": "6", "name": "没有涨幅的概念"},
    ]
    catalog = [
        {"id": "ths_1", "name": "电子身份证", "pct": 1.5},
        {"id": "ths_2", "name": "MLOps概念", "pct": 8.8},
        {"id": "ths_3", "name": "数据安全", "pct": 6.24},
        {"id": "ths_4", "name": "华为鲲鹏", "pct": 5.83},
        {"id": "ths_5", "name": "数字货币", "pct": 5.65},
    ]

    def roles(theme):
        return [(tag["role"], tag["name"]) for tag in theme["tags"]]

    on_board = primary_theme(concepts, catalog, {"id": "ths_1", "name": "电子身份证"})
    assert roles(on_board) == [
        ("relevant", "电子身份证"),
        ("hot", "MLOps概念"),
        ("extra", "数据安全"),
    ]
    assert on_board["others"] == [
        {"name": "华为鲲鹏", "pct": 5.83},
        {"name": "数字货币", "pct": 5.65},
        {"name": "没有涨幅的概念", "pct": None},
    ]

    same = primary_theme(
        [
            {"cid": "1", "name": "电子身份证"},
            {"cid": "3", "name": "数据安全"},
            {"cid": "4", "name": "华为鲲鹏"},
            {"cid": "6", "name": "没有涨幅的概念"},
        ],
        [
            {"id": "ths_1", "name": "电子身份证", "pct": 9.1},
            {"id": "ths_3", "name": "数据安全", "pct": 6.24},
            {"id": "ths_4", "name": "华为鲲鹏", "pct": 5.83},
        ],
        {"id": "ths_1", "name": "电子身份证"},
    )
    assert roles(same) == [
        ("both", "电子身份证"),
        ("extra", "数据安全"),
        ("extra", "华为鲲鹏"),
    ]
    assert same["others"] == [{"name": "没有涨幅的概念", "pct": None}]

    market = primary_theme(concepts, catalog)
    assert roles(market) == [
        ("hot", "MLOps概念"),
        ("extra", "数据安全"),
        ("extra", "华为鲲鹏"),
    ]
    assert [item["name"] for item in market["others"]] == ["数字货币", "电子身份证", "没有涨幅的概念"]

    # 不足三条时，用非水 F10 原生概念补足到三条（如华林证券类目未进涨幅榜的场景）。
    filled = primary_theme(
        [
            {"cid": "1", "name": "电子身份证"},
            {"cid": "6", "name": "没有涨幅的概念"},
        ],
        catalog,
        {"id": "ths_1", "name": "电子身份证"},
    )
    assert roles(filled) == [("both", "电子身份证"), ("extra", "没有涨幅的概念")]
    assert filled["others"] == []

    # 噪声标签降权，但当前正停在该概念板时保留。
    assert is_noise_theme("同花顺漂亮100") is True
    assert is_noise_theme("融资融券") is True
    assert is_noise_theme("互联网金融") is False
    eastmoney = primary_theme(
        [
            {"cid": "10", "name": "同花顺漂亮100"},
            {"cid": "11", "name": "融资融券"},
            {"cid": "12", "name": "互联网金融"},
            {"cid": "13", "name": "AIGC概念"},
        ],
        [
            {"id": "ths_10", "name": "同花顺漂亮100", "pct": 4.2},
            {"id": "ths_11", "name": "融资融券", "pct": 3.1},
            {"id": "ths_12", "name": "互联网金融", "pct": -0.5},
            {"id": "ths_13", "name": "AIGC概念", "pct": 1.8},
        ],
    )
    assert roles(eastmoney) == [("hot", "AIGC概念"), ("extra", "互联网金融")]
    assert [item["name"] for item in eastmoney["others"]] == ["同花顺漂亮100", "融资融券"]
    assert node_kind("sw3_850101") is None


def test_board_ladder_keeps_only_member_limit_ups():
    rows = [
        {"code": "600001", "name": "甲", "boards": 3, "first_time": "09:31:00"},
        {"code": "600002", "name": "乙", "boards": 1, "first_time": "09:32:00"},
        {"code": "600003", "name": "丙", "boards": 2, "first_time": "09:30:00"},
    ]
    groups = ladder_for_members(rows, {"600001", "600003"})
    assert [(group["key"], [stock["name"] for stock in group["stocks"]]) for group in groups] == [
        ("3", ["甲"]),
        ("2", ["丙"]),
    ]


def test_lhb_empty_message_is_an_empty_list():
    assert lhb_rows({"success": False, "code": 9201, "message": "返回数据为空", "result": None}) == []
    assert lhb_rows({
        "success": True,
        "result": {"data": [{
            "SECURITY_CODE": "600519",
            "SECURITY_NAME_ABBR": "贵州茅台",
            "TRADE_DATE": "2026-11-28 00:00:00",
            "EXPLANATION": "日涨幅偏离值达到7%",
            "CHANGE_RATE": 7.2,
            "CLOSE_PRICE": 1400,
            "BILLBOARD_NET_AMT": 1,
            "BILLBOARD_BUY_AMT": 2,
            "BILLBOARD_SELL_AMT": 1,
        }]},
    })[0]["code"] == "600519"


def test_truncated_limit_pool_industry_expands_only_when_unique():
    names = {"计算机设备", "软件开发", "化学制药", "化学制品", "化学原料", "半导体", "汽车零部件"}
    assert expand_truncated_sw2("计算机设", names) == "计算机设备"
    assert expand_truncated_sw2("汽车零部", names) == "汽车零部件"
    assert expand_truncated_sw2("半导体", names) == "半导体"
    assert expand_truncated_sw2("化学", names) == "化学"
    assert expand_truncated_sw2("玻璃行业", names) == "玻璃行业"
    assert expand_truncated_sw2("", names) == ""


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


def test_move_strength_and_dedupe():
    weak = {"code": "000001", "kind": "放量", "pct": 2}
    strong = {"code": "000001", "kind": "炸板", "pct": 9.9}
    other = {"code": "600519", "kind": "高量比", "pct": 5}
    assert move_strength(strong) > move_strength(weak)
    ranked = dedupe_moves([weak, other, strong])
    assert [row["code"] for row in ranked] == ["000001", "600519"]
    assert ranked[0]["kind"] == "炸板"


def test_limit_review_tables_group_height_industry_and_time():
    zt = [
        {"code": "1", "name": "甲", "boards": 2, "first_time": "09:35", "industry": "半导体", "pct": 10},
        {"code": "2", "name": "乙", "boards": 1, "first_time": "09:31", "industry": "半导体", "pct": 10},
        {"code": "3", "name": "丙", "boards": 1, "first_time": "10:02", "industry": "白酒", "pct": 10},
    ]
    ladder = [
        {"key": "2", "label": "2板", "count": 1, "stocks": [zt[0]]},
        {"key": "1", "label": "首板", "count": 2, "stocks": [zt[1], zt[2]]},
    ]
    review = limit_review_tables(zt, ladder)
    assert [row["label"] for row in review["by_height"]] == ["2板", "首板"]
    assert review["by_industry"][0]["name"] == "半导体" and review["by_industry"][0]["count"] == 2
    assert [row["code"] for row in review["by_industry"][0]["stocks"]] == ["2", "1"]
    assert [row["code"] for row in review["by_time"]] == ["2", "1", "3"]


def test_build_sw2_to_sw1_map_resolves_parent_industry():
    catalog = [
        {"id": "sw1_710000", "name": "计算机", "path": "A股/申万一级/计算机"},
        {"id": "sw1_630000", "name": "电力设备", "path": "A股/申万一级/电力设备"},
        {"id": "sw2_710400", "name": "软件开发", "path": "A股/申万二级/软件开发"},
        {"id": "sw2_710100", "name": "IT服务Ⅱ", "path": "A股/申万二级/IT服务Ⅱ"},
        {"id": "sw2_630400", "name": "电池", "path": "A股/申万二级/电池"},
    ]
    sw2_map, sw1_map = build_sw2_to_sw1_map(catalog)
    assert sw2_map["软件开发"] == ("sw1_710000", "计算机")
    assert sw2_map["IT服务Ⅱ"] == ("sw1_710000", "计算机")
    assert sw2_map["IT服务"] == ("sw1_710000", "计算机")
    assert sw2_map["电池"] == ("sw1_630000", "电力设备")
    assert sw1_map["sw1_710000"] == "计算机"


def test_cluster_limit_themes_groups_zt_by_reason_and_folds_singletons():
    catalog = [
        {"id": "ths_308294", "name": "固态电池", "pct": 3.5},
        {"id": "ths_300830", "name": "量子科技", "pct": 4.2},
        {"id": "ths_300816", "name": "机器人概念", "pct": 2.1},
        {"id": "ths_306380", "name": "储能", "pct": 1.0},
    ]
    members = {
        "603906": [{"cid": "308294", "name": "固态电池"}],
        "002882": [{"cid": "308294", "name": "固态电池"}, {"cid": "300816", "name": "机器人概念"}],
        "002104": [{"cid": "300830", "name": "量子科技"}],
        "600120": [{"cid": "300830", "name": "量子科技"}],
        "002012": [{"cid": "306380", "name": "储能"}],
    }
    zt = [
        {"code": "603906", "name": "龙蟠科技", "boards": 1, "reason": "磷酸铁锂+固态电池材料"},
        {"code": "002882", "name": "金龙羽", "boards": 1, "reason": "固态电池+电解质+机器人电池"},
        {"code": "002104", "name": "恒宝股份", "boards": 3, "reason": "抗量子密码+量子安全"},
        {"code": "600120", "name": "浙江东方", "boards": 1, "reason": "量子科技+浙江国资"},
        {"code": "002012", "name": "凯恩股份", "boards": 1, "reason": "特种纸+海外拓展"},
    ]
    clustered = cluster_limit_themes(zt, members, catalog, pool_kind="zt")
    by_code = {row["code"]: row for row in clustered}
    assert by_code["603906"]["theme_group"] == "固态电池"
    assert by_code["603906"]["theme_board_id"] == "ths_308294"
    assert by_code["002882"]["theme_group"] == "固态电池"
    assert by_code["002104"]["theme_group"] == "量子科技"
    assert by_code["600120"]["theme_group"] == "量子科技"
    # 凯恩股份涨停原因与储能无关，不能被无关 F10 强行拉进组，应收拢到其他（独立逻辑）
    assert by_code["002012"]["theme_group"] == OTHER_THEME_GROUP
    assert by_code["002012"]["theme_label"] == "特种纸"

    # 炸板/跌停池无涨停原因时，按 F10 核心概念共振聚簇，孤立收拢至其他
    zb = [
        {"code": "000837", "name": "秦川机床", "boards": 0, "reason": ""},
        {"code": "002882", "name": "金龙羽", "boards": 0, "reason": ""},
        {"code": "002012", "name": "凯恩股份", "boards": 0, "reason": ""},
    ]
    zb_members = {
        "000837": [{"cid": "300816", "name": "机器人概念"}],
        "002882": [{"cid": "300816", "name": "机器人概念"}],
        "002012": [{"cid": "306380", "name": "储能"}],
    }
    zb_out = {row["code"]: row for row in cluster_limit_themes(zb, zb_members, catalog, pool_kind="zb")}
    assert zb_out["000837"]["theme_group"] == "机器人概念"
    assert zb_out["002882"]["theme_group"] == "机器人概念"
    assert zb_out["002012"]["theme_group"] == OTHER_THEME_GROUP

