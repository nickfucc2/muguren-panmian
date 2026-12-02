from app.market import STRATEGY_MIN_BOARD_ZT, _board_strategy_ok


def test_board_strategy_requires_count_and_ladder():
    one_height = [{"code": "1", "boards": 1}, {"code": "2", "boards": 1}, {"code": "3", "boards": 1}]
    ok, n, heights = _board_strategy_ok(one_height)
    assert n == 3
    assert ok is False
    assert heights == ["首板"]

    with_ladder = [
        {"code": "1", "boards": 1},
        {"code": "2", "boards": 1},
        {"code": "3", "boards": 2},
    ]
    ok, n, heights = _board_strategy_ok(with_ladder)
    assert n >= STRATEGY_MIN_BOARD_ZT
    assert ok is True
    assert "首板" in heights and "2连板" in heights


def test_board_strategy_rejects_sparse_limits():
    ok, n, _heights = _board_strategy_ok([{"code": "1", "boards": 1}, {"code": "2", "boards": 2}])
    assert n == 2
    assert ok is False
