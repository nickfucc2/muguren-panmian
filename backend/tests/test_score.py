from app.score import VERSION, AdaptInput, compute_adapt


def test_full_inputs_match_formula():
    result = compute_adapt(AdaptInput(
        name="示例股份",
        pct=8,
        industry_pct=2,
        turnover=10,
        volume_ratio=2,
        amount=5e8,
        consecutive_boards=2,
        is_leader=False,
    ))
    assert result["score"] == 85.7
    assert result["version"] == VERSION
    assert result["coverage"] == round(70 / 84, 2)
    assert result["penalties"] == []


def test_st_penalty_subtracts_after_scale():
    result = compute_adapt(AdaptInput(
        name="*ST华鹏",
        pct=8,
        industry_pct=2,
        turnover=10,
        volume_ratio=2,
        amount=5e8,
        consecutive_boards=2,
        is_leader=False,
    ))
    assert result["score"] == 69.7
    assert result["penalties"][0]["id"] == "st"


def test_missing_volume_ratio_is_dropped_not_zeroed():
    result = compute_adapt(AdaptInput(
        name="示例股份",
        pct=8,
        industry_pct=2,
        turnover=10,
        amount=5e8,
        consecutive_boards=2,
        is_leader=False,
    ))
    assert result["score"] == 83.9
    assert "量比" in result["missing"]
    assert all(part["id"] != "volume_ratio" for part in result["parts"])


def test_no_positive_inputs_stay_blank():
    result = compute_adapt(AdaptInput(name="*ST空白"))
    assert result["score"] is None
    assert result["penalties"] == []
    assert result["parts"] == []


def test_dump_and_industry_divergence_stack():
    result = compute_adapt(AdaptInput(name="普通股份", pct=-6, industry_pct=2, turnover=5))
    assert result["score"] == 13.8
    labels = {item["id"] for item in result["penalties"]}
    assert labels == {"dump", "diverge"}


def test_thin_amount_penalty():
    result = compute_adapt(AdaptInput(
        name="冷门票",
        pct=1,
        industry_pct=1,
        turnover=0.2,
        amount=1e7,
    ))
    assert result["score"] == 8.6
    assert any(item["id"] == "thin" for item in result["penalties"])


def test_leader_and_seal_can_fill_emotion():
    result = compute_adapt(AdaptInput(
        name="连板龙头",
        pct=10,
        industry_pct=2,
        consecutive_boards=3,
        is_leader=True,
        at_limit_up=True,
        seal_amount=5e8,
        float_mv=1e10,
    ))
    assert result["score"] == 100


def test_broken_board_penalty():
    result = compute_adapt(AdaptInput(
        name="示例股份",
        pct=8,
        industry_pct=2,
        turnover=10,
        volume_ratio=2,
        amount=5e8,
        consecutive_boards=2,
        is_leader=False,
        broken_times=1,
    ))
    assert result["score"] == 79.7


def test_relative_speed_caps_at_eight():
    result = compute_adapt(AdaptInput(pct=1, industry_pct=1, speed=1.6, industry_speed=0))
    speed = next(part for part in result["parts"] if part["id"] == "speed")
    assert speed["earned"] == 8
    assert speed["max"] == 8
