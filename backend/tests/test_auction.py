from app.auction import (
    AuctionTick,
    analyze_live_ticks,
    auction_threshold,
    parse_tencent_auction_ticks,
    parse_tencent_first_minute,
    score_auction_candidate,
)


def _tick(
    ts: str,
    price: float,
    prev_close: float = 10.0,
    matched: float = 5000.0,
    bid_unmatched: float = 0.0,
    ask_unmatched: float = 0.0,
    total_vol: float = 0.0,
    total_amt: float = 0.0,
) -> AuctionTick:
    return AuctionTick(
        ts=ts,
        price=price,
        prev_close=prev_close,
        open_price=price,
        matched_vol=matched,
        bid_unmatched_vol=bid_unmatched,
        ask_unmatched_vol=ask_unmatched,
        total_vol=total_vol,
        total_amount=total_amt,
        float_mv=5e9,
    )


def test_parse_tencent_auction_ticks_handles_preopen_and_regular():
    # 模拟集合竞价：parts[3]=0 时用 parts[9]（虚拟撮合价），parts[10]=匹配量，parts[12]=买未匹配，parts[22]=卖未匹配
    fields = ["0"] * 50
    fields[1] = "测试股"
    fields[2] = "002439"
    fields[3] = "0.00"
    fields[4] = "10.00"
    fields[5] = "0.00"
    fields[6] = "0"
    fields[9] = "10.35"
    fields[10] = "12000"
    fields[12] = "35000"
    fields[22] = "0"
    fields[30] = "20261229092455"
    fields[37] = "0"
    fields[44] = "50.00"
    raw = f'v_sz002439="{"~".join(fields)}";'
    parsed = parse_tencent_auction_ticks(raw)
    assert "002439" in parsed
    t = parsed["002439"]
    assert t.price == 10.35
    assert t.prev_close == 10.0
    assert t.matched_vol == 12000.0
    assert t.bid_unmatched_vol == 35000.0
    assert t.ask_unmatched_vol == 0.0
    assert t.ts == "092455"
    assert t.float_mv == 5e9


def test_parse_tencent_first_minute_reads_0930_bar():
    payload = {
        "data": {
            "sz002439": {
                "data": {
                    "data": [
                        "0930 17.26 52426 90487276.00",
                        "0931 18.40 215033 381753728.38",
                    ]
                }
            }
        }
    }
    price, vol, amount = parse_tencent_first_minute(payload, "sz002439")
    assert price == 17.26
    assert vol == 52426.0
    assert amount == 90487276.0


def test_steady_climb_strong_unmatched_and_healthy_capital_scores_high():
    ticks = [
        _tick("091950", 10.20, matched=10000),
        _tick("092005", 10.22, matched=10500, bid_unmatched=5000),
        _tick("092300", 10.28, matched=12000, bid_unmatched=18000),
        _tick("092455", 10.35, matched=15000, bid_unmatched=32000),
    ]
    res = score_auction_candidate(
        code="002439",
        name="启明星辰",
        st=False,
        prev_kind="zt",
        prev_boards=1,
        prev_board_label="首板",
        prev_reason="网络安全+AI安全",
        prev_amount=8e8,  # 昨 8 亿
        float_mv=6e9,     # 流通 60 亿
        open_price=10.35, # +3.5% 黄金高开
        prev_close=10.00,
        live_price=10.99,
        live_pct=9.90,
        low_price=10.20,
        high_price=11.00,
        auction_amount=8e7,  # 竞价 8000 万：爆量比 10%（黄金），换手 1.33%（健康），资金 >= 5000万（满分）
        ticks=ticks,
        board_resonance=4,
        march="进军",
        industry="计算机",
        board_id="sw1_710000",
    )
    assert res["live_captured"] is True
    assert res["veto"] is False
    assert res["is_one_word"] is False
    assert res["score"] is not None and res["score"] >= 90.0
    assert res["qualified"] is True
    assert res["open_pct"] == 3.5
    assert res["pct"] == 9.9
    assert res["prev_reason"] == "网络安全+AI安全"
    assert res["unmatched_net"] == 32000 * 100 * 10.35


def test_920_nuke_cancel_triggers_veto_and_caps_score():
    ticks = [
        _tick("091955", 10.80, matched=40000),
        _tick("092005", 10.20, matched=10000, ask_unmatched=15000),
        _tick("092455", 10.10, matched=9000, ask_unmatched=20000),
    ]
    res = score_auction_candidate(
        code="000001",
        name="核按钮样本",
        st=False,
        prev_kind="zt",
        prev_boards=2,
        prev_board_label="2天2板",
        prev_reason="题材A",
        prev_amount=5e8,
        float_mv=4e9,
        open_price=10.10,
        prev_close=10.00,
        live_price=9.80,
        live_pct=-2.0,
        low_price=9.70,
        high_price=10.20,
        auction_amount=5e7,
        ticks=ticks,
        board_resonance=3,
        march="进军",
    )
    assert res["veto"] is True
    assert res["score"] is not None and res["score"] <= 45.0
    assert res["qualified"] is False
    assert "核按钮撤单" in res["tags"]


def test_tail_sneak_is_penalized_vs_steady_climb():
    sneak = [
        _tick("092005", 10.10, matched=8000),
        _tick("092435", 10.10, matched=8000),
        _tick("092458", 10.30, matched=12000),
    ]
    info = analyze_live_ticks(sneak)
    assert info["slope_score"] == 10.0
    assert "偷袭" in info["slope_note"]


def test_tiny_capital_is_capped_and_one_word_is_disqualified():
    # 1) 竞价额 < 1000万 即使爆量比 10% 也不允许达标
    tiny = score_auction_candidate(
        code="002001",
        name="小僵尸股",
        st=False,
        prev_kind="zb",
        prev_boards=0,
        prev_board_label="昨炸板",
        prev_reason="",
        prev_amount=5e7,  # 昨 5000 万
        float_mv=1e9,
        open_price=10.20,
        prev_close=10.00,
        live_price=10.20,
        live_pct=2.0,
        low_price=10.10,
        high_price=10.50,
        auction_amount=5e6,  # 竞价 500 万 (<1000万)
        ticks=[],
        board_resonance=3,
        march="进军",
    )
    assert tiny["score"] is not None and tiny["score"] <= 68.0
    assert tiny["qualified"] is False
    assert "资金偏小" in tiny["tags"]

    # 2) 一字板标记买不进且不达标
    one_word = score_auction_candidate(
        code="002002",
        name="一字板样本",
        st=False,
        prev_kind="zt",
        prev_boards=2,
        prev_board_label="2天2板",
        prev_reason="利好",
        prev_amount=5e8,
        float_mv=5e9,
        open_price=11.00,
        prev_close=10.00,
        live_price=11.00,
        live_pct=10.0,
        low_price=11.00,
        high_price=11.00,
        auction_amount=6e7,
        ticks=[],
        board_resonance=4,
        march="进军",
    )
    assert one_word["is_one_word"] is True
    assert one_word["qualified"] is False
    assert "一字买不进" in one_word["tags"]


def test_dynamic_rhythm_thresholds_and_post_open_renormalization():
    assert auction_threshold("进军") == 75.0
    assert auction_threshold("震荡") == 82.0
    assert auction_threshold("撤军") == 85.0
    # 盘后未录盘前轨迹时：不包含斜率/撤单/未匹配子项，按剩余 45 分等比折算到 100 分
    post = score_auction_candidate(
        code="002003",
        name="弱转强样本",
        st=False,
        prev_kind="zb",
        prev_boards=0,
        prev_board_label="昨炸板",
        prev_reason="机器人",
        prev_amount=6e8,
        float_mv=5e9,
        open_price=10.15,  # +1.5% 炸板弱转强满分
        prev_close=10.00,
        live_price=11.00,
        live_pct=10.0,
        low_price=10.10,
        high_price=11.00,
        auction_amount=6e7,  # 爆量比 10% + 资金 6000 万 + 换手 1.2% 全满分
        ticks=[],
        board_resonance=3,
        march="进军",
    )
    assert post["live_captured"] is False
    assert post["unmatched_net"] is None
    assert post["score"] == 100.0
    assert post["qualified"] is True
