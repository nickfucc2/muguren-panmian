from app.rhythm import close_statuses, is_new_high, march_status, rhythm_action, wider_anchor


def test_price_inside_anchor_is_chop_and_breaks_are_advance_or_retreat():
    assert march_status(10, 12, 8, False) == ("震荡", False)
    assert march_status(12.01, 12, 8, False) == ("进军", False)
    assert march_status(7.9, 12, 8, False) == ("撤军", False)
    assert march_status(12.01, 12, 8, True) == ("震荡", True)


def test_included_bars_widen_the_anchor():
    bars = [
        {"date": "1", "high": 10, "low": 5, "close": 9},
        {"date": "2", "high": 9, "low": 6, "close": 8},
        {"date": "3", "high": 11, "low": 10.5, "close": 10.8},
    ]
    anchor = wider_anchor(bars[:2])
    assert anchor is not None
    assert anchor[0] == 10
    assert anchor[1] == 5
    assert anchor[2] == "2"
    statuses = close_statuses(bars)
    assert statuses[1] == "震荡"
    assert statuses[2] == "进军"


def test_retreat_close_blocks_the_next_advance():
    bars = [
        {"date": "1", "high": 10, "low": 8, "close": 9},
        {"date": "2", "high": 9, "low": 7, "close": 7.5},
        {"date": "3", "high": 12, "low": 11, "close": 11.5},
    ]
    assert close_statuses(bars) == [None, "撤军", "震荡"]


def test_new_high_uses_a_strict_break_and_maps_the_four_actions():
    assert is_new_high(10, 9) is True
    assert is_new_high(9, 9) is False
    assert is_new_high(10, None) is None
    assert rhythm_action("撤军", False) == "清仓"
    assert rhythm_action("震荡", True) == "去弱留强"
    assert rhythm_action("进军", False) == "尾盘N字或低吸"
    assert rhythm_action("进军", True) == "猛猛冲"
    assert rhythm_action("进军", None) is None
    assert rhythm_action(None, True) is None
