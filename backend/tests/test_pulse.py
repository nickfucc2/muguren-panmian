from app.pulse import (
    DailyBar,
    MinuteBar,
    Series,
    amount_ratio,
    close_amount_ratio,
    parse_daily,
    parse_minutes,
    score_boards,
    top_cut,
)


def _daily(date: str, close: float) -> DailyBar:
    return DailyBar(date, close, 1.0)


def _minute(date: str, hhmm: str, amount: float, close: float = 10.0) -> MinuteBar:
    return MinuteBar(date, hhmm, close, amount)


def _series(code: str, closes: list[tuple[str, float]], minutes: list[MinuteBar] | None = None) -> Series:
    return Series(
        code=code,
        name=code,
        daily=[_daily(date, close) for date, close in closes],
        minutes=minutes or [],
    )


def test_top_cut_rounds_and_keeps_at_least_one():
    assert top_cut(31) == 6
    assert top_cut(294) == 59
    assert top_cut(5) == 1
    assert top_cut(1) == 1
    assert top_cut(0) == 0


def test_parse_daily_and_minute_use_close_and_amount():
    daily = (
        'quotebridge({"name":"农林牧渔","data":"'
        "20261218,1,2,1,2504.55,10,20962730000.000,1,,,0;"
        "20261221,1,2,1,2503.099,10,18589893000.000,1,,,0"
        '"})'
    )
    bars = parse_daily(daily)
    assert [bar.date for bar in bars] == ["20261218", "20261221"]
    assert bars[-1].close == 2503.099
    assert bars[-1].amount == 18589893000.0

    minute = (
        'quotebridge({"name":"农林牧渔","data":"'
        "202612210930,10,10,10,10,1,100.0,0,,,0;"
        "202612211000,10,10,10,10,1,40.0,0,,,0"
        '"})'
    )
    rows = parse_minutes(minute)
    assert rows[0].hhmm == "0930"
    assert rows[1].amount == 40.0


def _clock_day(date: str, morning: float, later: float) -> list[MinuteBar]:
    return [
        _minute(date, "0930", morning),
        _minute(date, "1000", morning),
        _minute(date, "1030", later),
        _minute(date, "1500", later),
    ]


def test_amount_ratio_uses_same_clock_not_full_day():
    minutes = []
    for date in ("20261214", "20261215", "20261216", "20261217", "20261218"):
        # 截至 10:00 是 20，全天是 220。若误用全天，比值会对不上。
        minutes.extend(_clock_day(date, 10.0, 100.0))
    minutes.extend([
        _minute("20261221", "0930", 20.0),
        _minute("20261221", "1000", 20.0),
        _minute("20261221", "1030", 500.0),
    ])
    series = _series("801010", [("20261218", 10), ("20261221", 10)], minutes)
    # 今天最新分钟是 10:30，累加 20+20+500=540。
    # 前 5 日同一时刻累加 10+10+100=120。全天是 220，不能拿来比。
    assert amount_ratio(series) == 540 / 120
    assert amount_ratio(series) != 540 / 220


def test_amount_ratio_after_close_equals_full_day():
    minutes = []
    for date in ("20261214", "20261215", "20261216", "20261217", "20261218"):
        minutes.extend(_clock_day(date, 10.0, 100.0))
    minutes.extend(_clock_day("20261221", 20.0, 100.0))
    series = _series("801010", [("20261221", 10)], minutes)
    # 收盘后同一时刻是 15:00。今天全天 20+20+100+100=240，前 5 日全天各 220。
    assert amount_ratio(series) == 240 / 220


def test_amount_ratio_missing_same_clock_is_none_not_zero():
    minutes = _clock_day("20261221", 10.0, 10.0)
    for date in ("20261215", "20261216", "20261217", "20261218"):
        minutes.extend(_clock_day(date, 10.0, 10.0))
    # 缺第 5 个交易日，不能改用已有几天的全天均额。
    series = _series("801010", [("20261221", 10)], minutes)
    assert amount_ratio(series) is None

    broken = []
    for date in ("20261214", "20261215", "20261216", "20261217", "20261218"):
        # 这一天从 10:00 才有分钟线，开盘段缺失，同一时刻的累计不完整。
        broken.extend([
            _minute(date, "1000", 10.0),
            _minute(date, "1500", 10.0),
        ])
    broken.extend(_clock_day("20261221", 10.0, 10.0))
    assert amount_ratio(_series("801010", [("20261221", 10)], broken)) is None


def _closes_for(step: float, last: float) -> list[tuple[str, float]]:
    dates = ["20261211", "20261214", "20261215", "20261216", "20261217", "20261218", "20261221"]
    closes = [100.0]
    for _ in dates[1:-1]:
        closes.append(closes[-1] * (1 + step))
    closes.append(last)
    return list(zip(dates, closes))


def test_score_boards_return_and_rank():
    rows = [{"id": f"b{i}", "name": f"板{i}"} for i in range(24)]
    series = {}
    for index in range(24):
        closes = _closes_for(0.001 * (24 - index), 100 + (24 - index))
        series[f"b{index}"] = _series(f"b{index}", closes)
    score_boards(rows, series, kind="industry")
    assert rows[0]["ret_5"] is not None
    assert rows[0]["ret_5_rank"] == 1
    assert rows[23]["ret_5_rank"] == 24
    assert rows[0]["ret_5_total"] == 24
    assert rows[0]["ret_5"] > rows[23]["ret_5"]


def test_persistence_counts_days_in_top_fifth_and_includes_today():
    rows = [{"id": f"b{i}"} for i in range(40)]
    series = {}
    dates = ["20261211", "20261214", "20261215", "20261216", "20261217", "20261218", "20261221"]
    for index in range(40):
        closes = []
        price = 100.0
        closes.append((dates[0], price))
        for date in dates[1:]:
            # 前 8 名每天涨 3%，其余每天只涨 0.1%。40 个里前 20% 是 8 名。
            price *= 1.03 if index < 8 else 1.001
            closes.append((date, price))
        series[f"b{index}"] = _series(f"b{index}", closes)
    score_boards(rows, series, kind="concept")
    assert rows[0]["persist_5"] == 5
    assert rows[7]["persist_5"] == 5
    assert rows[8]["persist_5"] == 0
    assert rows[0]["ret_5_rank"] == 1


def test_close_amount_ratio_uses_daily_full_day_amounts():
    series = Series(
        code="801040",
        name="钢铁",
        daily=[
            DailyBar("20261214", 10, 100),
            DailyBar("20261215", 10, 100),
            DailyBar("20261216", 10, 100),
            DailyBar("20261217", 10, 100),
            DailyBar("20261218", 10, 100),
            DailyBar("20261221", 10, 150),
        ],
        minutes=[],
    )
    assert close_amount_ratio(series) == 1.5
    assert amount_ratio(series) is None


def test_missing_history_stays_blank_not_zero():
    rows = [{"id": "short"}] + [{"id": f"b{i}"} for i in range(40)]
    series = {"short": _series("short", [("20261218", 10), ("20261221", 11)])}
    for index in range(40):
        series[f"b{index}"] = _series(f"b{index}", _closes_for(0.01, 110 + index))
    score_boards(rows, series, kind="concept")
    assert rows[0]["persist_5"] is None
    assert rows[0]["ret_5"] is None
    assert rows[0]["amt_ratio"] is None
    assert rows[0]["persist_5"] != 0
    assert rows[1]["ret_5"] is not None
