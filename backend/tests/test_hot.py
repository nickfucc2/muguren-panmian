from app.market import _hot_public_item


def test_hot_public_item_prefers_scored_quote():
    raw = {"rank": 1, "code": "002242", "name": "", "heat": 1.2, "hint": "人气", "pct": None}
    scored = {
        "name": "九阳股份",
        "pct": -10.01,
        "score": 66.5,
        "adapt": {"score": 66.5, "coverage": 0.7, "version": "sy-adapt-1"},
    }
    item = _hot_public_item(raw, scored)
    assert item["name"] == "九阳股份"
    assert item["pct"] == -10.01
    assert item["score"] == 66.5
    assert item["adapt"]["score"] == 66.5


def test_hot_public_item_falls_back_without_score():
    raw = {"rank": 2, "code": "600410", "name": "华胜天成", "heat": None, "hint": None, "pct": 3.2}
    item = _hot_public_item(raw, None)
    assert item["name"] == "华胜天成"
    assert item["pct"] == 3.2
    assert item["score"] is None
