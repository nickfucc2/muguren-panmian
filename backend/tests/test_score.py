from app.score import VERSION, AdaptInput, compute_adapt


def test_full_inputs_match_sy_adapt_2_formula():
    # Base: excess(24/24) + turnover(12/12) + vr(8/8) + amount(8/8) = 52/52 -> 85.0
    # Bonus: 2-board (+8.0) -> 93.0
    result = compute_adapt(AdaptInput(
        name="示例股份",
        code="600001",
        pct=8,
        industry_pct=2,
        turnover=10,
        volume_ratio=2,
        amount=5e8,
        consecutive_boards=2,
        is_leader=False,
    ))
    assert result["score"] == 93.0
    assert result["version"] == VERSION == "sy-adapt-2"
    assert result["coverage"] == round(52 / 70, 2)
    assert result["penalties"] == []


def test_limit_up_stock_always_beats_identical_unsealed_stock():
    """核心修复：情绪三项不进基础分母，真首板不再反输给同条件未涨停股。"""
    unsealed = compute_adapt(AdaptInput(
        name="跟风股",
        code="600001",
        pct=6.5,
        industry_pct=0,
        turnover=10,
        volume_ratio=2,
        amount=5e8,
        high=10.65,
        low=10.0,
        price=10.65,
        prev_close=10.0,
        is_leader=False,
    ))
    first_board = compute_adapt(AdaptInput(
        name="首板股",
        code="600002",
        pct=10.0,
        industry_pct=0,
        turnover=10,
        volume_ratio=2,
        amount=5e8,
        high=11.0,
        low=10.0,
        price=11.0,
        prev_close=10.0,
        consecutive_boards=1,
        is_leader=False,
        at_limit_up=True,
        seal_amount=1e8,
        float_mv=1e10,
    ))
    assert unsealed["score"] == 85.0
    assert first_board["score"] == 91.5
    assert first_board["score"] > unsealed["score"]


def test_clean_shrunken_limit_up_is_not_penalized_for_low_turnover():
    result = compute_adapt(AdaptInput(
        name="一字秒板",
        code="600003",
        pct=10.0,
        industry_pct=1.0,
        turnover=1.2,
        volume_ratio=0.8,
        amount=4e8,
        high=11.0,
        low=11.0,
        price=11.0,
        prev_close=10.0,
        consecutive_boards=2,
        at_limit_up=True,
        broken_times=0,
    ))
    turn_part = next(p for p in result["parts"] if p["id"] == "turnover")
    vr_part = next(p for p in result["parts"] if p["id"] == "volume_ratio")
    cpos_part = next(p for p in result["parts"] if p["id"] == "close_pos")
    assert turn_part["earned"] == 12
    assert vr_part["earned"] == 8
    assert cpos_part["earned"] == 10.0
    assert result["score"] == 93.0


def test_st_penalty_subtracts_after_scale():
    result = compute_adapt(AdaptInput(
        name="*ST华鹏",
        code="603021",
        pct=5,
        industry_pct=1,
        turnover=10,
        volume_ratio=2,
        amount=5e8,
        consecutive_boards=2,
        is_leader=False,
    ))
    assert result["score"] == 77.0
    assert result["penalties"][0]["id"] == "st"


def test_missing_volume_ratio_is_dropped_not_zeroed():
    result = compute_adapt(AdaptInput(
        name="示例股份",
        code="600001",
        pct=8,
        industry_pct=2,
        turnover=10,
        amount=5e8,
        consecutive_boards=2,
        is_leader=False,
    ))
    assert result["score"] == 93.0
    assert "量比" in result["missing"]
    assert all(part["id"] != "volume_ratio" for part in result["parts"])


def test_no_positive_inputs_stay_blank():
    result = compute_adapt(AdaptInput(name="*ST空白"))
    assert result["score"] is None
    assert result["penalties"] == []
    assert result["parts"] == []


def test_dump_and_industry_divergence_stack():
    # pct=-6 (scaled -6 <= -4 -> -6), industry=2 (diverge -> -8), turnover=5 (10/12), excess=-8 (0/24)
    # base = 10/36 * 85 = 23.61, minus 14 = 9.6
    result = compute_adapt(AdaptInput(name="普通股份", code="600001", pct=-6, industry_pct=2, turnover=5))
    assert result["score"] == 9.6
    labels = {item["id"] for item in result["penalties"]}
    assert labels == {"dump", "diverge"}


def test_thin_amount_penalty():
    # excess=0 -> 6/24, turnover=0.2 -> 0/12, amount=1e7 -> 0/8 => 6/44*85 = 11.59, -5 = 6.6
    result = compute_adapt(AdaptInput(
        name="冷门票",
        code="600001",
        pct=1,
        industry_pct=1,
        turnover=0.2,
        amount=1e7,
    ))
    assert result["score"] == 6.6
    assert any(item["id"] == "thin" for item in result["penalties"])


def test_leader_and_seal_can_fill_emotion():
    result = compute_adapt(AdaptInput(
        name="连板龙头",
        code="600001",
        pct=10,
        industry_pct=2,
        consecutive_boards=3,
        is_leader=True,
        at_limit_up=True,
        seal_amount=5e8,
        float_mv=1e10,
    ))
    assert result["score"] == 100.0


def test_broken_board_penalty():
    result = compute_adapt(AdaptInput(
        name="示例股份",
        code="600001",
        pct=8,
        industry_pct=2,
        turnover=10,
        volume_ratio=2,
        amount=5e8,
        consecutive_boards=2,
        is_leader=False,
        broken_times=1,
    ))
    assert result["score"] == 87.0


def test_upper_shadow_vs_deep_water_rebound():
    """长上影冲高回落精准扣分，深水拉起光头阳线不误杀且拿满日内承接分。"""
    upper_wick = compute_adapt(AdaptInput(
        name="冲高回落股",
        code="600001",
        pct=3.2,
        industry_pct=0,
        turnover=10,
        high=10.95,
        low=10.0,
        price=10.32,
        prev_close=10.0,
    ))
    rebound = compute_adapt(AdaptInput(
        name="深水拉起股",
        code="600002",
        pct=2.8,
        industry_pct=0,
        turnover=10,
        high=10.28,
        low=9.5,
        price=10.28,
        prev_close=10.0,
    ))
    assert any(p["id"] == "whip" and p["points"] == 8 for p in upper_wick["penalties"])
    assert not any(p["id"] == "whip" for p in rebound["penalties"])
    assert rebound["score"] > upper_wick["score"]


def test_20cm_market_scale_and_mid_army_liquidity():
    main_board = compute_adapt(AdaptInput(name="主板票", code="600001", pct=6, industry_pct=0))
    chinext = compute_adapt(AdaptInput(name="创业板票", code="300059", pct=6, industry_pct=0))
    assert main_board["score"] > chinext["score"]

    mid_army = compute_adapt(AdaptInput(name="核心中军", code="300059", pct=6, industry_pct=0, turnover=5, amount=6e9))
    amt_part = next(p for p in mid_army["parts"] if p["id"] == "amount")
    turn_part = next(p for p in mid_army["parts"] if p["id"] == "turnover")
    assert amt_part["earned"] == 8
    assert turn_part["earned"] == 11


def test_relative_speed_caps_at_eight():
    result = compute_adapt(AdaptInput(pct=1, industry_pct=1, speed=1.6, industry_speed=0))
    speed = next(part for part in result["parts"] if part["id"] == "speed")
    assert speed["earned"] == 8
    assert speed["max"] == 8
