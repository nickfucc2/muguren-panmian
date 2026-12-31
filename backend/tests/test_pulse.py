from app.pulse import (
    DailyBar,
    MinuteBar,
    Series,
    amount_ratio,
    close_amount_ratio,
    parse_daily,
    parse_minutes,
    parse_realhead_amount,
    parse_realhead_quote,
    parse_realhead_session_date,
    parse_time_minutes,
    persist_window_dates,
    prefer_today_minutes,
    score_boards,
    series_asof,
    session_asof,
    _persist_returns,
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


def test_bars_use_slots_and_share_repeated_time_strings():
    date_a = "".join(["2026", "1221"])
    date_b = "".join(["2026", "1221"])
    hhmm_a = "".join(["09", "30"])
    hhmm_b = "".join(["09", "30"])
    assert date_a is not date_b
    assert hhmm_a is not hhmm_b

    daily_a = DailyBar(date_a, 10.0, 100.0)
    daily_b = DailyBar(date_b, 11.0, 120.0)
    minute_a = MinuteBar(date_a, hhmm_a, 10.0, 20.0)
    minute_b = MinuteBar(date_b, hhmm_b, 10.5, 30.0)

    assert daily_a.date == "20261221"
    assert daily_a.close == 10.0
    assert daily_a.amount == 100.0
    assert minute_a.date == "20261221"
    assert minute_a.hhmm == "0930"
    assert minute_a.close == 10.0
    assert minute_a.amount == 20.0
    assert daily_a == DailyBar("20261221", 10.0, 100.0)
    assert minute_a == MinuteBar("20261221", "0930", 10.0, 20.0)
    assert daily_a.date is daily_b.date is minute_a.date is minute_b.date
    assert minute_a.hhmm is minute_b.hhmm
    assert not hasattr(daily_a, "__dict__")
    assert not hasattr(minute_a, "__dict__")

    parsed_daily = parse_daily(
        'quotebridge({"name":"农林牧渔","data":"'
        "20261221,1,2,1,2503.099,10,18589893000.000,1,,,0"
        '"})'
    )
    parsed_minutes = parse_minutes(
        'quotebridge({"name":"农林牧渔","data":"'
        "202612210930,10,10,10,10,1,40.0,0,,,0"
        '"})'
    )
    assert parsed_daily[0].date is daily_a.date
    assert parsed_minutes[0].date is daily_a.date
    assert parsed_minutes[0].hhmm is minute_a.hhmm
    assert parsed_daily[0].close == 2503.099
    assert parsed_minutes[0].amount == 40.0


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
    series = _series(
        "801010",
        [("20261214", 10), ("20261215", 10), ("20261216", 10), ("20261217", 10), ("20261218", 10), ("20261221", 10)],
        minutes,
    )
    # 今天最新分钟是 10:30，累加 20+20+500=540。
    # 前 5 日同一时刻累加 10+10+100=120。全天是 220，不能拿来比。
    assert amount_ratio(series, trade_date="20261221", cutoff="1030", phase="morning") == 540 / 120
    assert amount_ratio(series, trade_date="20261221", cutoff="1030", phase="morning") != 540 / 220


def test_amount_ratio_after_close_equals_full_day():
    minutes = []
    for date in ("20261214", "20261215", "20261216", "20261217", "20261218"):
        minutes.extend(_clock_day(date, 10.0, 100.0))
    minutes.extend(_clock_day("20261221", 20.0, 100.0))
    series = _series(
        "801010",
        [("20261214", 10), ("20261215", 10), ("20261216", 10), ("20261217", 10), ("20261218", 10), ("20261221", 10)],
        minutes,
    )
    # 收盘后同一时刻是 15:00。今天全天 20+20+100+100=240，前 5 日全天各 220。
    assert amount_ratio(series, trade_date="20261221", cutoff="1500", phase="closed") == 240 / 220


def test_amount_ratio_missing_same_clock_is_none_not_zero():
    minutes = _clock_day("20261221", 10.0, 10.0)
    for date in ("20261215", "20261216", "20261217", "20261218"):
        minutes.extend(_clock_day(date, 10.0, 10.0))
    # 缺第 5 个交易日，不能改用已有几天的全天均额。
    series = _series(
        "801010",
        [("20261214", 10), ("20261215", 10), ("20261216", 10), ("20261217", 10), ("20261218", 10), ("20261221", 10)],
        minutes,
    )
    assert amount_ratio(series, trade_date="20261221", cutoff="1500", phase="closed") is None

    broken = []
    for date in ("20261214", "20261215", "20261216", "20261217", "20261218"):
        # 这一天从 10:00 才有分钟线，开盘段缺失，同一时刻的累计不完整。
        broken.extend([
            _minute(date, "1000", 10.0),
            _minute(date, "1500", 10.0),
        ])
    broken.extend(_clock_day("20261221", 10.0, 10.0))
    assert amount_ratio(
        _series(
            "801010",
            [("20261214", 10), ("20261215", 10), ("20261216", 10), ("20261217", 10), ("20261218", 10), ("20261221", 10)],
            broken,
        ),
        trade_date="20261221",
        cutoff="1500",
        phase="closed",
    ) is None


def test_amount_ratio_rejects_yesterday_and_earlier_clock():
    minutes = []
    closes = []
    for date in ("20261214", "20261215", "20261216", "20261217", "20261218", "20261221"):
        minutes.extend(_clock_day(date, 10.0, 100.0))
        closes.append((date, 10.0))
    series = _series("801010", closes, minutes)
    # 分钟线停在昨天收盘，不能当成今天的 5 日额比。
    assert amount_ratio(series, trade_date="20261222", cutoff="1500", phase="closed") is None
    today_partial = list(minutes)
    today_partial.extend([
        _minute("20261222", "0930", 20.0),
        _minute("20261222", "1000", 20.0),
    ])
    partial = _series("801010", closes + [("20261222", 10.0)], today_partial)
    # 收盘后今天只走到 10:00，不能把 10:00 的比值显示成收盘值。
    assert amount_ratio(partial, trade_date="20261222", cutoff="1500", phase="closed") is None
    # 盘中同花顺分时 CDN 滞后（10:30 或 11:00 时仍停在 10:00），只要今天开盘段完整，
    # 仍严格按 09:30–10:00 同一分钟对齐比较（40 / 20 = 2.0），绝不退回全天均额也不留白。
    assert amount_ratio(partial, trade_date="20261222", cutoff="1030", phase="morning") == 2.0
    assert amount_ratio(partial, trade_date="20261222", cutoff="1100", phase="morning") == 2.0
    # 午后 13:10 时，若分时刚走到 11:25，同样严格按 09:30–11:25 对齐。
    lunch_minutes = []
    for date in ("20261214", "20261215", "20261216", "20261217", "20261218"):
        lunch_minutes.extend([_minute(date, "0930", 10.0), _minute(date, "1125", 30.0), _minute(date, "1500", 100.0)])
    lunch_minutes.extend([_minute("20261222", "0930", 20.0), _minute("20261222", "1125", 60.0)])
    lunch_series = _series("801010", closes + [("20261222", 10.0)], lunch_minutes)
    assert amount_ratio(lunch_series, trade_date="20261222", cutoff="1310", phase="afternoon") == 2.0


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


def test_persistence_counts_days_in_top_ten_and_includes_today():
    rows = [{"id": f"b{i}"} for i in range(40)]
    series = {}
    dates = ["20261211", "20261214", "20261215", "20261216", "20261217", "20261218", "20261221"]
    for index in range(40):
        closes = []
        price = 100.0
        closes.append((dates[0], price))
        for date in dates[1:]:
            # 前 10 名每天涨 3%，其余每天只涨 0.1%。
            price *= 1.03 if index < 10 else 1.001
            closes.append((date, price))
        series[f"b{index}"] = _series(f"b{index}", closes)
    score_boards(rows, series, kind="concept")
    assert rows[0]["persist_5"] == 5
    assert rows[9]["persist_5"] == 5
    assert rows[10]["persist_5"] == 0
    assert rows[0]["ret_5_rank"] == 1


def test_persistence_counts_ties_at_tenth_place():
    rows = [{"id": f"b{i}"} for i in range(24)]
    series = {}
    dates = ["20261211", "20261214", "20261215", "20261216", "20261217", "20261218", "20261221"]
    for index in range(24):
        closes = []
        price = 100.0
        closes.append((dates[0], price))
        for date in dates[1:]:
            # 第 10、11 名每天涨幅相同，并列第 10，都应算进入前 10。
            if index < 9:
                step = 0.03 - index * 0.001
            elif index in {9, 10}:
                step = 0.02
            else:
                step = 0.001
            price *= 1 + step
            closes.append((date, price))
        series[f"b{index}"] = _series(f"b{index}", closes)
    score_boards(rows, series, kind="industry")
    assert rows[8]["persist_5"] == 5
    assert rows[9]["persist_5"] == 5
    assert rows[10]["persist_5"] == 5
    assert rows[11]["persist_5"] == 0


def test_persist_window_keeps_today_when_industry_coverage_is_thin():
    dates = ["20261214", "20261215", "20261216", "20261217", "20261218", "20261221", "20261222"]
    rows = [{"id": f"b{i}"} for i in range(31)]
    series = {}
    persist_maps = []
    for index in range(31):
        closes = [(dates[0], 100.0)]
        price = 100.0
        last_dates = dates[1:] if index < 15 else dates[1:-1]
        for date in last_dates:
            price *= 1.02 if index < 10 else 1.001
            closes.append((date, price))
        item = _series(f"b{index}", closes)
        series[f"b{index}"] = item
        persist_maps.append(_persist_returns(item))
    window = persist_window_dates(persist_maps, 24)
    assert window == ["20261216", "20261217", "20261218", "20261221", "20261222"]
    score_boards(rows, series, kind="industry")
    assert rows[0]["persist_5"] == 5
    assert rows[14]["persist_5"] == 0
    assert rows[15]["persist_5"] is None
    assert rows[15]["persist_5"] != 0


def test_today_quote_pct_is_used_for_persistence():
    dates = ["20261214", "20261215", "20261216", "20261217", "20261218", "20261221"]
    rows = [{"id": f"b{i}"} for i in range(24)]
    series = {}
    for index in range(24):
        closes = [(dates[0], 100.0)]
        price = 100.0
        for date in dates[1:]:
            price *= 1.02 if index < 10 else 1.001
            closes.append((date, price))
        item = _series(f"b{index}", closes)
        # 日线和分钟线都还没有今天。实时涨幅反过来，用来确认窗口含今天。
        item.quote_date = "20261222"
        item.quote_pct = -20.0 if index < 10 else 20.0
        series[f"b{index}"] = item
    score_boards(rows, series, kind="industry")
    assert rows[0]["persist_5"] == 4
    assert rows[23]["persist_5"] == 1
    # 今天的实时涨幅也要进入 5 日涨幅排名。
    assert rows[23]["ret_5"] is not None
    assert rows[23]["ret_5_rank"] is not None
    assert rows[23]["ret_5"] > rows[0]["ret_5"]
    assert rows[23]["ret_5_rank"] < rows[0]["ret_5_rank"]


def test_rank_updates_when_today_quote_changes():
    dates = ["20261214", "20261215", "20261216", "20261217", "20261218", "20261221"]
    rows = [{"id": f"b{i}"} for i in range(24)]
    series = {}
    for index in range(24):
        closes = [(dates[0], 100.0)]
        price = 100.0
        for date in dates[1:]:
            price *= 1.01
            closes.append((date, price))
        item = _series(f"b{index}", closes)
        item.quote_date = "20261222"
        item.quote_close = price * (1.05 if index == 0 else 1.0)
        item.quote_pct = 5.0 if index == 0 else 0.0
        series[f"b{index}"] = item
    score_boards(rows, series, kind="industry")
    assert rows[0]["ret_5_rank"] == 1
    first_ret = rows[0]["ret_5"]

    series["b0"].quote_close = series["b0"].daily[-1].close * 0.9
    series["b0"].quote_pct = -10.0
    series["b1"].quote_close = series["b1"].daily[-1].close * 1.08
    series["b1"].quote_pct = 8.0
    score_boards(rows, series, kind="industry")
    assert rows[1]["ret_5_rank"] == 1
    assert rows[0]["ret_5_rank"] != 1
    assert rows[0]["ret_5"] < first_ret


def test_parse_realhead_quote_reads_price_pct_and_date():
    text = (
        'quotebridge_v6_realhead_120_801780_last({"items":{"10":"4392.500",'
        '"199112":"1.00","time":"2026-12-22 14:35:31 北京时间","name":"银行"}})'
    )
    date, close, pct = parse_realhead_quote(text)
    assert date == "20261222"
    assert close == 4392.5
    assert pct == 1.0
    assert parse_realhead_amount(
        'quotebridge_v6_realhead_120_801010_last({"items":{"10":"2506.657","19":"18653155000.000","time":"2026-12-22 17:55:35 北京时间"}})'
    ) == 18653155000.0


def test_parse_time_minutes_reads_today_amount():
    text = (
        'quotebridge_v6_time_120_801120_last({"120_801120":{"name":"食品饮料","date":"20261222",'
        '"data":"0930,15314.490,287556530,14.522,19801203;1500,15566.690,519772000,19.987,21565200"}})'
    )
    date, bars = parse_time_minutes(text)
    assert date == "20261222"
    assert bars[0].hhmm == "0930"
    assert bars[0].amount == 287556530
    assert bars[-1].hhmm == "1500"
    history = [_minute("20261221", "1500", 10.0), _minute("20261222", "0930", 1.0)]
    merged = prefer_today_minutes(history, bars, "20261222")
    assert [bar.hhmm for bar in merged if bar.date == "20261222"] == ["0930", "1500"]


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
    assert close_amount_ratio(series, trade_date="20261221") == 1.5
    assert amount_ratio(series, trade_date="20261221", cutoff="1500", phase="closed") is None
    # 日线还停在昨天时，不能把昨天的全天比值当成今天。
    assert close_amount_ratio(series, trade_date="20261222") is None
    series.quote_date = "20261222"
    series.quote_amount = 180
    # 前 5 日是 12-15 到 12-21，均值 110。
    assert close_amount_ratio(series, trade_date="20261222") == 180 / 110
    # 日线当天还是半截时，用已经核对过的当日成交额，不用这根半截日线。
    series.daily.append(DailyBar("20261222", 10, 20))
    assert close_amount_ratio(series, trade_date="20261222") == 180 / 110


def test_session_asof_after_close_uses_1500():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    trade_date, cutoff, phase = session_asof(
        now=datetime(2026, 12, 22, 17, 35, tzinfo=ZoneInfo("Asia/Shanghai")),
        session_date="20261222",
    )
    assert trade_date == "20261222"
    assert cutoff == "1500"
    assert phase == "closed"


def _completed_series(*, partial_last_day: bool = False) -> Series:
    daily = [
        DailyBar("20261214", 10, 100),
        DailyBar("20261215", 10, 100),
        DailyBar("20261216", 10, 100),
        DailyBar("20261217", 10, 100),
        DailyBar("20261218", 10, 100),
        DailyBar("20261221", 10, 150),
    ]
    minutes = []
    for date in ("20261214", "20261215", "20261216", "20261217", "20261218"):
        minutes.extend(_clock_day(date, 10.0, 100.0))
    if partial_last_day:
        minutes.extend([
            _minute("20261221", "0930", 20.0),
            _minute("20261221", "1000", 20.0),
            _minute("20261221", "1030", 500.0),
        ])
    else:
        minutes.extend(_clock_day("20261221", 20.0, 100.0))
    return Series("801010", "农林牧渔", daily, minutes, session_date="20261221")


def _shanghai(stamp: str):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.fromisoformat(stamp).replace(tzinfo=ZoneInfo("Asia/Shanghai"))


def _ratio_at(series: Series, stamp: str) -> float | None:
    trade_date, cutoff, phase = series_asof(series, _shanghai(stamp))
    value = amount_ratio(series, trade_date=trade_date, cutoff=cutoff, phase=phase)
    if value is None and cutoff == "1500":
        value = close_amount_ratio(series, trade_date=trade_date)
    return value


def test_pre_and_auction_show_last_completed_close_ratio():
    series = _completed_series()
    # 12-21 全天 240，前 5 日全天各 220。
    assert _ratio_at(series, "2026-12-22T08:00:00") == 240 / 220
    assert _ratio_at(series, "2026-12-22T09:20:00") == 240 / 220
    assert series_asof(series, _shanghai("2026-12-22T08:00:00")) == ("20261221", "1500", "pre")
    assert series_asof(series, _shanghai("2026-12-22T09:20:00")) == ("20261221", "1500", "auction")


def test_pre_market_does_not_use_partial_minutes_as_close():
    series = _completed_series(partial_last_day=True)
    # 半截分钟线截至 10:30 的比值是 540/120，不能当成 12-21 的收盘值。
    assert amount_ratio(series, trade_date="20261221", cutoff="1030", phase="morning") == 540 / 120
    assert _ratio_at(series, "2026-12-22T08:00:00") == 150 / 100
    assert _ratio_at(series, "2026-12-22T08:00:00") != 540 / 120


def test_after_open_still_uses_same_clock():
    series = _completed_series()
    series.session_date = "20261222"
    series.minutes.extend([
        _minute("20261222", "0930", 20.0),
        _minute("20261222", "1000", 20.0),
        _minute("20261222", "1030", 500.0),
    ])
    series.daily.append(DailyBar("20261222", 10, 180))
    # 开盘后 10:30 仍按同一时刻。前 5 日是 15 到 21，其中 21 日截至 10:30 是 140。
    assert _ratio_at(series, "2026-12-22T10:30:00") == 540 / 124
    assert _ratio_at(series, "2026-12-22T10:30:00") != 180 / 110


def test_weekday_holiday_uses_last_completed_close_ratio():
    series = _completed_series()
    series.session_date = "20261221"
    series.quote_date = "20261223"
    # 2026-10-01 不是这次样本日期。用 2026-12-23 10:00 模拟工作日休市：墙上时钟是当天，行情日仍是 12-21。
    assert series_asof(series, _shanghai("2026-12-23T10:00:00")) == ("20261221", "1500", "morning")
    assert _ratio_at(series, "2026-12-23T10:00:00") == 240 / 220
    assert _ratio_at(series, "2026-12-23T16:00:00") == 240 / 220
    holiday_partial = _completed_series(partial_last_day=True)
    holiday_partial.session_date = "20261221"
    holiday_partial.quote_date = "20261223"
    assert _ratio_at(holiday_partial, "2026-12-23T10:00:00") == 150 / 100


def test_stale_session_date_does_not_keep_yesterday_after_open():
    series = _completed_series()
    series.session_date = "20261221"
    series.quote_date = "20261221"
    # 开盘后还没刷新到今天的行情日时，不能继续把昨天收盘值当成当前值。
    assert series_asof(series, _shanghai("2026-12-22T10:30:00")) == ("20261222", "1030", "morning")
    assert _ratio_at(series, "2026-12-22T10:30:00") is None


def test_parse_realhead_session_date_reads_update_time():
    text = (
        'quotebridge_v6_realhead_120_801010_last({"items":{"10":"2506.657",'
        '"time":"2026-12-22 18:28:32 北京时间","updateTime":"2026-12-22 15:00"}})'
    )
    assert parse_realhead_session_date(text) == "20261222"


def test_missing_history_stays_blank_not_zero():
    rows = [{"id": "short"}] + [{"id": f"b{i}"} for i in range(40)]
    series = {"short": _series("short", [("20261218", 10), ("20261221", 11)])}
    for index in range(40):
        series[f"b{index}"] = _series(f"b{index}", _closes_for(0.01, 110 + index))
    score_boards(rows, series, kind="concept")
    assert rows[0]["persist_5"] is None
    assert rows[0]["ret_5"] is None
    assert rows[0]["ret_5_rank"] is None
    assert rows[0]["amt_ratio"] is None
    assert rows[0]["persist_5"] != 0
    assert rows[1]["ret_5"] is not None
    assert rows[1]["ret_5_rank"] is not None


def test_lunch_and_intraday_minor_lag_still_matches_same_minute():
    from app.pulse import has_prior_minute_window

    minutes = []
    for date in ("20261214", "20261215", "20261216", "20261217", "20261218"):
        minutes.extend([
            _minute(date, "0930", 10.0),
            _minute(date, "1124", 40.0),
            _minute(date, "1130", 50.0),
            _minute(date, "1500", 100.0),
        ])
    minutes.extend([
        _minute("20261221", "0930", 20.0),
        _minute("20261221", "1124", 80.0),
    ])
    series = _series("801010", [], minutes)
    assert has_prior_minute_window(series, "20261221") is True
    # 午休 11:30 时上游分时晚 6 分钟停在 11:24，仍严格按 11:24 同一分钟口径算 (20+80)/(10+40)=2.0。
    assert amount_ratio(series, trade_date="20261221", cutoff="1130", phase="lunch") == 2.0
    # 即使同花顺 CDN 滞后停在 10:40，只要开盘段完整仍严格按 10:40 同一分钟算；缺开盘段则返回 None。
    missing_open = _series("801010", [], [b for b in minutes if b.date != "20261221"] + [_minute("20261221", "1040", 80.0)])
    assert amount_ratio(missing_open, trade_date="20261221", cutoff="1130", phase="lunch") is None


def test_stale_daily_year_does_not_poison_minute_amount_ratio():
    # 日线停在 2025 年，分钟线已有 2026 年最近 6 个交易日，仍应正确算出 5 日额比。
    stale_daily = [DailyBar(f"2025120{i}", 10.0, 100.0) for i in range(1, 8)]
    minutes = []
    for date in ("20261214", "20261215", "20261216", "20261217", "20261218"):
        minutes.extend(_clock_day(date, 10.0, 100.0))
    minutes.extend([
        _minute("20261221", "0930", 30.0),
        _minute("20261221", "1000", 30.0),
        _minute("20261221", "1030", 120.0),
    ])
    series = Series("801010", "农林牧渔", stale_daily, minutes)
    assert amount_ratio(series, trade_date="20261221", cutoff="1030", phase="morning") == 180 / 120

    rows = [{"id": "sw1_110000", "name": "农林牧渔"}]
    score_boards(rows, {"sw1_110000": series}, kind="industry", trade_date="20261221", cutoff="1045", phase="morning")
    assert rows[0]["amt_ratio"] == 180 / 120
    assert rows[0]["amt_ratio_at"] == "10:30"

    close_daily = [DailyBar(d, 10.0, 100.0) for d in ("20261214", "20261215", "20261216", "20261217", "20261218")] + [DailyBar("20261221", 10.0, 150.0)]
    close_series = Series("801010", "农林牧渔", close_daily, [])
    close_rows = [{"id": "sw1_110000", "name": "农林牧渔"}]
    score_boards(close_rows, {"sw1_110000": close_series}, kind="industry", trade_date="20261221", cutoff="1500", phase="closed")
    assert close_rows[0]["amt_ratio"] == 1.5
    assert close_rows[0]["amt_ratio_at"] == "收盘"



def test_single_board_amt_ratio_scores_without_full_cohort():
    # 单板块已有数据时 score_boards 立刻写入 amt_ratio，不必等 24 个行业全齐。
    series = _completed_series()
    rows = [{"id": "sw1_801010", "name": "农林牧渔"}, {"id": "sw1_801030", "name": "基础化工"}]
    score_boards(rows, {"sw1_801010": series}, kind="industry", trade_date="20261221", cutoff="1500", phase="closed")
    assert rows[0]["amt_ratio"] == 240 / 220
    assert rows[1]["amt_ratio"] is None


def test_intraday_volume_fraction_is_monotonic():
    from app.pulse import intraday_volume_fraction

    stamps = ["0930", "0935", "0945", "1000", "1015", "1030", "1100", "1130", "1330", "1400", "1430", "1450", "1500"]
    vals = [intraday_volume_fraction(s) for s in stamps]
    assert all(v is not None for v in vals)
    assert vals[0] > 0
    assert vals[-1] == 1.0
    assert all(a < b for a, b in zip(vals, vals[1:]))
    # 午休 11:30 与 13:00 有效交易分钟相同（120 分钟），占比相等。
    assert intraday_volume_fraction("1130") == intraday_volume_fraction("1300")


def test_fallback_amount_ratio_layers():
    from app.pulse import fallback_amount_ratio, intraday_volume_fraction

    # 构造仅有前 5 日历史（无今日分钟线、无今日日线）的 Series
    daily_only = Series(
        code="801750",
        name="计算机",
        daily=[
            DailyBar("20261223", 10, 100.0),
            DailyBar("20261224", 10, 100.0),
            DailyBar("20261225", 10, 100.0),
            DailyBar("20261228", 10, 100.0),
            DailyBar("20261229", 10, 100.0),
            DailyBar("20261230", 10, 100.0),
        ],
        minutes=[],
    )
    # 1. 收盘刚切档（15:01）：今日日线未到，直接用实时全天成交额 ÷ 前 5 日日均 → 「收盘·实」
    ratio, clock = fallback_amount_ratio(
        daily_only, live_amount=140.0, trade_date="20261231", cutoff="1500", phase="closed"
    )
    assert ratio == 1.4
    assert clock == "收盘·实"

    # 2. 盘中 10:30 缺分钟线：实时成交额 ÷ (前 5 日日均 × 10:30 进度占比) → 「估算 10:30」
    ratio_est, clock_est = fallback_amount_ratio(
        daily_only, live_amount=44.1, trade_date="20261231", cutoff="1030", phase="morning"
    )
    frac = intraday_volume_fraction("1030")
    assert frac is not None
    assert abs(ratio_est - 44.1 / (100.0 * frac)) < 1e-9
    assert clock_est == "估算 10:30"

    # 3. 盘中 10:30 已有前 5 日分钟线、仅缺今日分时：实时成交额 ÷ 前 5 日 10:30 均额 → 「实时 10:30」
    minutes = []
    for date in ("20261224", "20261225", "20261228", "20261229", "20261230"):
        minutes.extend(_clock_day(date, 10.0, 100.0))  # 截至 10:30 = 120
    with_prior_min = Series("801750", "计算机", daily_only.daily, minutes)
    ratio_rt, clock_rt = fallback_amount_ratio(
        with_prior_min, live_amount=240.0, trade_date="20261231", cutoff="1030", phase="morning"
    )
    assert ratio_rt == 2.0
    assert clock_rt == "实时 10:30"

    # 4. 极早盘 09:30 或无实时成交额时，回退最近已完成交易日收盘 5 日额比 → 「前收 MM-DD」
    six_days = Series(
        code="801750",
        name="计算机",
        daily=[
            DailyBar("20261223", 10, 100.0),
            DailyBar("20261224", 10, 100.0),
            DailyBar("20261225", 10, 100.0),
            DailyBar("20261228", 10, 100.0),
            DailyBar("20261229", 10, 100.0),
            DailyBar("20261230", 10, 150.0),
        ],
        minutes=[],
    )
    ratio_prev, clock_prev = fallback_amount_ratio(
        six_days, live_amount=None, trade_date="20261231", cutoff="1030", phase="morning"
    )
    assert ratio_prev == 1.5
    assert clock_prev == "前收 12-30"


def test_apply_pulse_disk_hydration_and_sticky_close_transition(tmp_path, monkeypatch):
    from app import market

    monkeypatch.setattr(market, "CACHE_DIR", tmp_path)
    # 写入一份只有前 5 日 + 今日 14:55 分钟线、但尚无今日日线的缓存到磁盘
    daily = [
        DailyBar("20261223", 10, 100.0),
        DailyBar("20261224", 10, 100.0),
        DailyBar("20261225", 10, 100.0),
        DailyBar("20261228", 10, 100.0),
        DailyBar("20261229", 10, 100.0),
        DailyBar("20261230", 10, 120.0),
    ]
    minutes = []
    for date in ("20261224", "20261225", "20261228", "20261229", "20261230"):
        minutes.extend([
            _minute(date, "0930", 10.0),
            _minute(date, "1455", 90.0),
            _minute(date, "1500", 10.0),
        ])
    minutes.extend([
        _minute("20261231", "0930", 20.0),
        _minute("20261231", "1455", 180.0),
    ])
    series = Series("885556", "5G", daily, minutes, session_date="20261231")
    market._write_pulse_disk("gn:885556", {"series": series, "daily_at": 1.0, "minute_at": 1.0, "quote_at": 0.0})

    hub = market.Hub()
    specs = [{"row_id": "ths_300001", "key": "gn:885556", "market": "48", "code": "885556", "name": "5G"}]

    # 1. 冷启动 14:56：直接从磁盘水合，立刻算出精确同分钟 5 日额比 2.00（14:55）
    rows_intraday = [{"id": "ths_300001", "name": "5G", "platecode": "885556", "amount": None}]
    market._apply_pulse("concept", rows_intraday, specs, hub, now=_shanghai("2026-12-31T14:56:00"))
    assert rows_intraday[0]["amt_ratio"] == 2.0
    assert rows_intraday[0]["amt_ratio_at"] == "14:55"

    # 2. 切到 15:01 收盘瞬间，假设概念实时成交额暂未补齐且今日日线未到：粘性沿用 14:55，绝不闪回 None！
    rows_close_gap = [{"id": "ths_300001", "name": "5G", "platecode": "885556", "amount": None}]
    market._apply_pulse("concept", rows_close_gap, specs, hub, now=_shanghai("2026-12-31T15:01:00"))
    assert rows_close_gap[0]["amt_ratio"] == 2.0
    assert rows_close_gap[0]["amt_ratio_at"] == "沿用 14:55"

    # 3. 实时成交额到位（156.0）后，15:01 立刻升级为「收盘·实」156 / avg(100,100,100,100,120) = 1.50
    rows_close_live = [{"id": "ths_300001", "name": "5G", "platecode": "885556", "amount": 156.0}]
    market._apply_pulse("concept", rows_close_live, specs, hub, now=_shanghai("2026-12-31T15:01:00"))
    assert abs(rows_close_live[0]["amt_ratio"] - 1.5) < 1e-9
    assert rows_close_live[0]["amt_ratio_at"] == "收盘·实"


def test_concept_realhead_extracts_amount_and_update_time():
    from app import market

    text = (
        'quotebridge_v2_realhead_48_885556_last({"items":'
        '{"37":"100","38":"70","39":"25","199112":"2.15","19":"221713290000.000","updateTime":"2026-12-31 15:00"}})'
    )
    quote = market._concept_quote_from_realhead(text)
    assert quote["amount"] == 221713290000.0
    assert quote["session_date"] == "20261231"
    assert quote["session_hhmm"] == "1500"
    row = {"id": "ths_300001", "name": "5G"}
    market._apply_ths_concept_quote(row, quote)
    assert row["amount"] == 221713290000.0

