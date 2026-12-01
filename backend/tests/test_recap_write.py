from app.recap_write import build_recap_sections, infer_mood


def test_infer_mood_prefers_ice_when_weak_breadth():
    mood = infer_mood(
        up_ratio=26.6,
        zt=65,
        dt=16,
        broken_rate=36.9,
        promotion_rate=9.4,
        max_boards=4,
    )
    assert mood["label"] in {"退潮", "分歧", "冰点"}
    assert mood["reasons"]


def test_build_recap_has_frame_structure_observe():
    written = build_recap_sections(
        indices={
            "items": [
                {"symbol": "sh000001", "pct": -0.58},
                {"symbol": "sz399006", "pct": -2.88},
            ]
        },
        breadth={
            "up": 1429,
            "down": 3826,
            "flat": 127,
            "up_ratio": 26.6,
            "limit_up": 65,
            "broken": 38,
            "limit_down": 16,
            "broken_rate": 36.9,
        },
        industries=[{"name": "有色金属", "pct": 1.52, "leader_name": "中科磁业"}],
        concepts=[{"name": "稀土永磁", "pct": 5.03, "leader_name": "九菱科技"}],
        limits={
            "ladder": [
                {"key": "4", "label": "4连板及以上", "count": 4, "stocks": [{"name": "证通电子"}, {"name": "常山北明"}]},
                {"key": "1", "label": "首板", "count": 44, "stocks": []},
            ]
        },
        promotion_rate=9.4,
        promoted=6,
        yesterday_zt=64,
    )
    assert "上证" in written["sections"]["frame"]
    assert "稀土永磁" in written["sections"]["structure"] or "有色金属" in written["sections"]["structure"]
    assert written["sections"]["observe"]
    assert "【框架】" in written["text"]
    assert written["mood"]["label"]
