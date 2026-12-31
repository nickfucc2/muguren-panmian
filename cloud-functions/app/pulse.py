"""板块短线三列：5日持续性、5日涨幅排名、5日额比。

只做计算和解析。行情拉取和缓存放在 market 里，避免这里依赖网络。
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.clock import now_sh, session_info

# 申万2021一级名称 → 同花顺申万行业指数代码。名称已和同花顺日线/分钟线返回的指数名核对。
SW1_CODE_BY_NAME = {
    "农林牧渔": "801010",
    "基础化工": "801030",
    "钢铁": "801040",
    "有色金属": "801050",
    "电子": "801080",
    "家用电器": "801110",
    "食品饮料": "801120",
    "纺织服饰": "801130",
    "轻工制造": "801140",
    "医药生物": "801150",
    "公用事业": "801160",
    "交通运输": "801170",
    "房地产": "801180",
    "商贸零售": "801200",
    "社会服务": "801210",
    "综合": "801230",
    "建筑材料": "801710",
    "建筑装饰": "801720",
    "电力设备": "801730",
    "国防军工": "801740",
    "计算机": "801750",
    "传媒": "801760",
    "通信": "801770",
    "银行": "801780",
    "非银金融": "801790",
    "汽车": "801880",
    "机械设备": "801890",
    "煤炭": "801950",
    "石油石化": "801960",
    "环保": "801970",
    "美容护理": "801980",
}

SW_MARKET = "120"
CONCEPT_MARKET = "48"
# 02 的收盘价和成交额与同花顺实时行情一致。01 是另一条序列，不用。
DAILY_PERIOD = "02"
MINUTE_PERIOD = "60"
MINUTE_TAIL = "last1600"

TOP_N = 10
WINDOW = 5
MIN_UNIVERSE = {"industry": 24, "concept": 40}
# 开盘后第一根分钟线允许晚到 09:35。再晚就当作当天分时不完整。
OPEN_HHMM = "0935"
CLOSE_HHMM = "1500"
LUNCH_HHMM = "1130"
# 同花顺公开分时 CDN 在盘中通常滞后 20~35 分钟；允许最多 45 个交易分钟（自动扣掉 11:30–13:00 午休），
# 仍严格按今日最新已到分钟与前 5 日完全同一分钟对齐比较，绝不用全天均额顶替。
LIVE_SLACK_MINUTES = 45


def _intern_text(value: str) -> str:
    return sys.intern(value) if isinstance(value, str) else value


@dataclass(frozen=True, slots=True)
class DailyBar:
    date: str
    close: float
    amount: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "date", _intern_text(self.date))


@dataclass(frozen=True, slots=True)
class MinuteBar:
    date: str
    hhmm: str
    close: float
    amount: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "date", _intern_text(self.date))
        object.__setattr__(self, "hhmm", _intern_text(self.hhmm))


@dataclass
class Series:
    code: str
    name: str
    daily: list[DailyBar]
    minutes: list[MinuteBar]
    quote_date: str = ""
    quote_close: float | None = None
    quote_pct: float | None = None
    quote_amount: float | None = None
    session_date: str = ""


def blank_pulse() -> dict:
    return {
        "persist_5": None,
        "ret_5": None,
        "ret_5_rank": None,
        "ret_5_total": None,
        "amt_ratio": None,
        "amt_ratio_at": None,
    }


def _payload(text: str) -> dict | None:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def line_name(text: str) -> str:
    obj = _payload(text)
    if not obj:
        return ""
    name = obj.get("name")
    return str(name).strip() if isinstance(name, str) else ""


def _pieces(text: str) -> list[list[str]]:
    obj = _payload(text)
    if not obj:
        return []
    data = obj.get("data")
    if not isinstance(data, str) or not data:
        return []
    rows = []
    for piece in data.split(";"):
        if not piece:
            continue
        parts = piece.split(",")
        if parts and parts[0]:
            rows.append(parts)
    return rows


def parse_daily(text: str) -> list[DailyBar]:
    found: dict[str, DailyBar] = {}
    for parts in _pieces(text):
        if len(parts) < 7 or len(parts[0]) != 8 or not parts[0].isdigit():
            continue
        try:
            close = float(parts[4])
            amount = float(parts[6])
        except ValueError:
            continue
        if close <= 0:
            continue
        found[parts[0]] = DailyBar(parts[0], close, amount)
    return [found[key] for key in sorted(found)]


def parse_minutes(text: str) -> list[MinuteBar]:
    found: dict[str, MinuteBar] = {}
    for parts in _pieces(text):
        stamp = parts[0]
        if len(parts) < 7 or len(stamp) != 12 or not stamp.isdigit():
            continue
        try:
            close = float(parts[4])
            amount = float(parts[6])
        except ValueError:
            continue
        if close <= 0 or amount < 0:
            continue
        found[stamp] = MinuteBar(stamp[:8], stamp[8:], close, amount)
    return [found[key] for key in sorted(found)]


def parse_time_minutes(text: str) -> tuple[str, list[MinuteBar]]:
    """同花顺分时 last.js。日期在 date，分钟点是 时分,现价,成交额,..."""
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return "", []
    try:
        obj = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return "", []
    inner = None
    if isinstance(obj, dict):
        if isinstance(obj.get("data"), str):
            inner = obj
        else:
            for value in obj.values():
                if isinstance(value, dict) and isinstance(value.get("data"), str):
                    inner = value
                    break
    if not inner:
        return "", []
    date = str(inner.get("date") or "")
    if len(date) != 8 or not date.isdigit():
        date = ""
    found: dict[str, MinuteBar] = {}
    for piece in str(inner.get("data") or "").split(";"):
        if not piece:
            continue
        parts = piece.split(",")
        if len(parts) < 3 or len(parts[0]) != 4 or not parts[0].isdigit():
            continue
        try:
            close = float(parts[1])
            amount = float(parts[2])
        except ValueError:
            continue
        if close <= 0 or amount < 0:
            continue
        hhmm = parts[0]
        found[hhmm] = MinuteBar(date, hhmm, close, amount)
    bars = [found[key] for key in sorted(found)]
    if not date and bars:
        date = bars[0].date
    return date, bars


def merge_minute_bars(*groups: list[MinuteBar]) -> list[MinuteBar]:
    found: dict[str, MinuteBar] = {}
    for group in groups:
        for bar in group:
            found[bar.date + bar.hhmm] = bar
    return [found[key] for key in sorted(found)]


def _today_span(bars: list[MinuteBar]) -> tuple[str, int]:
    if not bars:
        return "", 0
    return max(bar.hhmm for bar in bars), len(bars)


def prefer_today_minutes(history: list[MinuteBar], today_bars: list[MinuteBar], trade_date: str) -> list[MinuteBar]:
    """同一天里留下走到更晚、根数更多的那一段。"""
    kept = [bar for bar in history if bar.date != trade_date]
    current = [bar for bar in history if bar.date == trade_date]
    incoming = [bar for bar in today_bars if bar.date == trade_date]
    current_last, current_n = _today_span(current)
    incoming_last, incoming_n = _today_span(incoming)
    if incoming and (incoming_last > current_last or (incoming_last == current_last and incoming_n >= current_n)):
        chosen = incoming
    else:
        chosen = current
    return merge_minute_bars(kept, chosen)


def merge_daily(*groups: list[DailyBar]) -> list[DailyBar]:
    found: dict[str, DailyBar] = {}
    for group in groups:
        for bar in group:
            found[bar.date] = bar
    return [found[key] for key in sorted(found)]


def _closes(series: Series) -> list[tuple[str, float]]:
    """日线收盘。分钟线更新到同一天时，用最新分钟价覆盖当天收盘，盘中才算进今天。"""
    rows = [(bar.date, bar.close) for bar in series.daily]
    if not series.minutes:
        return rows
    last = series.minutes[-1]
    if rows and rows[-1][0] == last.date:
        rows[-1] = (last.date, last.close)
    elif not rows or rows[-1][0] < last.date:
        rows.append((last.date, last.close))
    return rows


def _returns(closes: list[tuple[str, float]]) -> dict[str, float]:
    out: dict[str, float] = {}
    for (prev_date, prev), (date, close) in zip(closes, closes[1:]):
        if prev <= 0 or date <= prev_date:
            continue
        out[date] = (close / prev - 1) * 100
    return out


def _coverage(return_maps: list[dict[str, float]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for mapping in return_maps:
        for date in mapping:
            counts[date] = counts.get(date, 0) + 1
    return counts


def persist_window_dates(return_maps: list[dict[str, float]], min_universe: int) -> list[str]:
    """近 5 日窗口。最近一天只要已有涨幅就纳入，避免盘中覆盖不足时把今天剔掉。"""
    counts = _coverage(return_maps)
    if not counts:
        return []
    latest = max(counts)
    eligible = [
        date
        for date, count in counts.items()
        if count >= min_universe or (date == latest and count > 0)
    ]
    eligible.sort()
    if len(eligible) < WINDOW:
        return []
    return eligible[-WINDOW:]


def _base_date(closes: list[tuple[str, float]], first_window: str) -> str | None:
    prior = [date for date, _close in closes if date < first_window]
    if not prior:
        return None
    return prior[-1]


def _rank_map(values: dict[str, float]) -> dict[str, int]:
    ordered = sorted(values, key=lambda key: values[key], reverse=True)
    ranks: dict[str, int] = {}
    index = 0
    while index < len(ordered):
        end = index
        while end + 1 < len(ordered) and values[ordered[end + 1]] == values[ordered[index]]:
            end += 1
        for pos in range(index, end + 1):
            ranks[ordered[pos]] = index + 1
        index = end + 1
    return ranks


def parse_realhead_quote(text: str) -> tuple[str, float | None, float | None]:
    """同花顺 realhead：10 是现价，199112 是涨幅，时间里带日期。"""
    start = text.find("(")
    end = text.rfind(")")
    if start < 0 or end <= start:
        return "", None, None
    try:
        payload = json.loads(text[start + 1 : end])
    except json.JSONDecodeError:
        return "", None, None
    if not isinstance(payload, dict):
        return "", None, None
    items = payload.get("items")
    if not isinstance(items, dict):
        return "", None, None
    stamp = str(items.get("time") or items.get("updateTime") or "")
    digits = "".join(ch for ch in stamp if ch.isdigit())
    date = digits[:8] if len(digits) >= 8 else ""
    close = None
    pct = None
    try:
        close = float(items["10"])
    except (KeyError, TypeError, ValueError):
        close = None
    try:
        pct = float(items["199112"])
    except (KeyError, TypeError, ValueError):
        pct = None
    if close is not None and close <= 0:
        close = None
    return date, close, pct


def parse_realhead_amount(text: str) -> float | None:
    """同花顺 realhead 字段 19 是当日累计成交额。"""
    start = text.find("(")
    end = text.rfind(")")
    if start < 0 or end <= start:
        return None
    try:
        payload = json.loads(text[start + 1 : end])
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    items = payload.get("items")
    if not isinstance(items, dict):
        return None
    try:
        amount = float(items["19"])
    except (KeyError, TypeError, ValueError):
        return None
    if amount <= 0:
        return None
    return amount


def parse_realhead_session_date(text: str) -> str:
    """realhead 的 updateTime 是行情所属交易日。time 是墙上时钟，节假日仍会写成当天。"""
    start = text.find("(")
    end = text.rfind(")")
    if start < 0 or end <= start:
        return ""
    try:
        payload = json.loads(text[start + 1 : end])
    except json.JSONDecodeError:
        return ""
    if not isinstance(payload, dict):
        return ""
    items = payload.get("items")
    if not isinstance(items, dict):
        return ""
    stamp = str(items.get("updateTime") or "")
    digits = "".join(ch for ch in stamp if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""


def _quote_close(series: Series) -> float | None:
    if series.quote_close is not None and series.quote_close > 0:
        return series.quote_close
    if not series.quote_date or series.quote_pct is None:
        return None
    prior = [bar.close for bar in series.daily if bar.date < series.quote_date and bar.close > 0]
    if not prior:
        return None
    return prior[-1] * (1 + series.quote_pct / 100)


def _rank_closes(series: Series) -> list[tuple[str, float]]:
    """排名用的收盘序列。今天优先用实时价，盘中才会跟着刷新。"""
    rows = _closes(series)
    close = _quote_close(series)
    if not series.quote_date or close is None:
        return rows
    if rows and rows[-1][0] == series.quote_date:
        rows[-1] = (series.quote_date, close)
    elif not rows or rows[-1][0] < series.quote_date:
        rows.append((series.quote_date, close))
    return rows


def _persist_returns(series: Series) -> dict[str, float]:
    """历史日用日线涨幅。今天优先用截至当前的实时涨幅。"""
    mapping = _returns(_rank_closes(series))
    if series.quote_date and series.quote_pct is not None:
        mapping[series.quote_date] = series.quote_pct
    return mapping


def _in_top_n(board_id: str, day: dict[str, float], n: int = TOP_N) -> bool:
    rank = _rank_map(day).get(board_id)
    return rank is not None and rank <= n


def _minutes_by_date(minutes: list[MinuteBar]) -> dict[str, list[MinuteBar]]:
    grouped: dict[str, list[MinuteBar]] = {}
    for bar in minutes:
        grouped.setdefault(bar.date, []).append(bar)
    return grouped


def _day_covers(bars: list[MinuteBar], cutoff: str) -> bool:
    if not bars:
        return False
    stamps = [bar.hhmm for bar in bars]
    return min(stamps) <= OPEN_HHMM and max(stamps) >= cutoff


def _sum_until(bars: list[MinuteBar], cutoff: str) -> float | None:
    if not _day_covers(bars, cutoff):
        return None
    total = sum(bar.amount for bar in bars if bar.hhmm <= cutoff)
    if total <= 0:
        return None
    return total


def _shift_hhmm(hhmm: str, delta: int) -> str:
    total = int(hhmm[:2]) * 60 + int(hhmm[2:]) + delta
    total = max(0, min(total, 23 * 60 + 59))
    return f"{total // 60:02d}{total % 60:02d}"


def _previous_weekday(date: str) -> str:
    current = datetime.strptime(date, "%Y%m%d")
    current -= timedelta(days=1)
    while current.weekday() >= 5:
        current -= timedelta(days=1)
    return current.strftime("%Y%m%d")


def _last_completed_date(clock_date: str, session_date: str = "", last_daily_date: str = "") -> str:
    dates = [date for date in (session_date, last_daily_date) if date and date < clock_date]
    if dates:
        return max(dates)
    return _previous_weekday(clock_date)


def session_asof(
    quote_date: str = "",
    now: datetime | None = None,
    *,
    session_date: str = "",
    last_daily_date: str = "",
) -> tuple[str, str, str]:
    """当前比较用的交易日、截止分钟、交易时段。

    开盘后按当天当前时刻。盘前、集合竞价、周末，以及工作日休市，
    都回到最近一个已完成交易日的 15:00。
    quote_date 来自墙上时钟。它等于当天、而行情日还停在昨天时，用来确认今天休市。
    """
    info = session_info(now)
    current = now_sh(now)
    clock_date = current.strftime("%Y%m%d")
    phase = str(info.get("phase") or "")
    hhmm = current.strftime("%H%M")
    last_completed = _last_completed_date(clock_date, session_date, last_daily_date)
    # 当天已经取到报价，但分时或 updateTime 仍停在上一个交易日，说明今天没有开市。
    # 缓存里的旧 session_date 不能单独当成休市，否则开盘后会继续显示昨天的收盘值。
    market_closed_today = bool(session_date and session_date < clock_date and quote_date == clock_date)
    if phase in {"weekend", "pre", "auction"} or market_closed_today:
        return last_completed, CLOSE_HHMM, phase
    trade_date = clock_date
    if phase in {"post", "closed"}:
        cutoff = CLOSE_HHMM
    elif phase == "lunch":
        cutoff = LUNCH_HHMM
    elif phase == "morning":
        cutoff = min(max(hhmm, "0930"), LUNCH_HHMM)
    elif phase == "afternoon":
        cutoff = min(max(hhmm, "1300"), CLOSE_HHMM)
    else:
        cutoff = ""
    return trade_date, cutoff, phase


def series_asof(series: Series, now: datetime | None = None) -> tuple[str, str, str]:
    last_daily = series.daily[-1].date if series.daily else ""
    return session_asof(
        series.quote_date,
        now,
        session_date=series.session_date,
        last_daily_date=last_daily,
    )


def _trading_minutes(hhmm: str) -> int:
    """将 HHMM 换算为距离 09:30 的有效交易分钟数（自动扣除 11:30–13:00 午休 90 分钟）。"""
    total = int(hhmm[:2]) * 60 + int(hhmm[2:])
    if total <= 9 * 60 + 30:
        return 0
    if total <= 11 * 60 + 30:
        return total - (9 * 60 + 30)
    if total <= 13 * 60:
        return 120
    if total <= 15 * 60:
        return 120 + (total - 13 * 60)
    return 240


def _effective_cutoff(bars: list[MinuteBar], cutoff: str, phase: str) -> str | None:
    if not bars or not cutoff:
        return None
    stamps = [bar.hhmm for bar in bars]
    if min(stamps) > OPEN_HHMM:
        return None
    last = max(stamps)
    if last >= cutoff:
        return cutoff
    # 收盘口径必须走到 15:00。盘中/午休时同花顺免费分时 CDN 可能滞后 30~60 分钟，
    # 只要今天从开盘起分时完整，仍严格按今日最新已到分钟与前 5 日完全同一分钟对齐比较，绝不留空也不用全天均额顶替。
    if phase in {"morning", "afternoon", "lunch"} and cutoff != CLOSE_HHMM:
        return last
    return None


def _prior_trade_dates(series: Series, trade_date: str) -> list[str]:
    daily_dates = [bar.date for bar in series.daily if bar.date < trade_date]
    minute_dates = sorted({bar.date for bar in series.minutes if bar.date < trade_date})
    if len(daily_dates) >= WINDOW:
        candidate = daily_dates[-WINDOW:]
        # 若日线停在旧年份而分钟线已有最近 5 个交易日，改用分钟线日期，避免旧日线污染同一分钟查询。
        if not minute_dates or all(date in minute_dates for date in candidate):
            return candidate
    if len(minute_dates) >= WINDOW:
        return minute_dates[-WINDOW:]
    if len(daily_dates) >= WINDOW:
        return daily_dates[-WINDOW:]
    return []


def has_prior_minute_window(series: Series, trade_date: str) -> bool:
    """历史分钟线是否已覆盖前 5 个交易日。覆盖后盘中只需补当天分时，不必反复拉 last1600。"""
    grouped = _minutes_by_date(series.minutes)
    prior_dates = _prior_trade_dates(series, trade_date)
    if len(prior_dates) < WINDOW:
        return False
    return all(_day_covers(grouped.get(date) or [], "1455") for date in prior_dates)


def minutes_cover_asof(series: Series, trade_date: str, cutoff: str, phase: str) -> bool:
    today = [bar for bar in series.minutes if bar.date == trade_date]
    return _effective_cutoff(today, cutoff, phase) is not None


def amount_ratio_with_clock(
    series: Series,
    *,
    trade_date: str | None = None,
    cutoff: str | None = None,
    phase: str | None = None,
) -> tuple[float | None, str | None]:
    """返回 (5日额比, 实际对齐时刻 'HH:MM')。"""
    if trade_date is None or cutoff is None or phase is None:
        got_date, got_cutoff, got_phase = series_asof(series)
        trade_date = trade_date or got_date
        cutoff = cutoff if cutoff is not None else got_cutoff
        phase = phase or got_phase
    grouped = _minutes_by_date(series.minutes)
    today = grouped.get(trade_date) or []
    effective = _effective_cutoff(today, cutoff, phase)
    if effective is None:
        return None, None
    today_amount = _sum_until(today, effective)
    if today_amount is None:
        return None, None
    prior_dates = _prior_trade_dates(series, trade_date)
    if len(prior_dates) < WINDOW:
        return None, None
    priors: list[float] = []
    for date in prior_dates:
        amount = _sum_until(grouped.get(date) or [], effective)
        if amount is None:
            return None, None
        priors.append(amount)
    average = sum(priors) / WINDOW
    if average <= 0:
        return None, None
    clock_text = f"{effective[:2]}:{effective[2:]}" if len(effective) == 4 else effective
    return today_amount / average, clock_text


def amount_ratio(
    series: Series,
    *,
    trade_date: str | None = None,
    cutoff: str | None = None,
    phase: str | None = None,
) -> float | None:
    """今日截至当前分钟的成交额 ÷ 前 5 个交易日同一分钟的平均成交额。

    必须对应当前交易日和当前时刻。分钟线停在昨天或今天更早的时刻，返回 None。
    同一分钟对不上，或前 5 日缺一天，也返回 None。不用全天均额顶替。
    收盘后当前分钟是 15:00，累加结果等于全天。
    """
    ratio, _clock = amount_ratio_with_clock(series, trade_date=trade_date, cutoff=cutoff, phase=phase)
    return ratio


def _today_full_amount(series: Series, trade_date: str) -> float | None:
    """今天的全天成交额。

    收盘后 realhead 成交额和走到 15:00 的分钟累加，对过的是同一口径。
    日线当天这一根有时还是半截，不能压过已经核对过的全天成交额。
    """
    quote_session = series.session_date or series.quote_date
    if quote_session == trade_date and series.quote_amount is not None and series.quote_amount > 0:
        return series.quote_amount
    today = [bar for bar in series.minutes if bar.date == trade_date]
    minute_amount = _sum_until(today, CLOSE_HHMM)
    if minute_amount is not None:
        return minute_amount
    daily_today = [bar.amount for bar in series.daily if bar.date == trade_date and bar.amount > 0]
    if daily_today:
        return daily_today[-1]
    return None


def close_amount_ratio(series: Series, *, trade_date: str | None = None) -> float | None:
    """收盘后同一时刻就是全天。分钟线缺失时，用今天全天成交额和前 5 日日线做同一个比较。

    今天的全天成交额拿不到就返回 None，不用昨天的日线冒充今天。
    盘中不能用这个函数：前几日的日线成交额是全天，不是同一分钟。
    """
    if trade_date is None:
        trade_date, _cutoff, _phase = series_asof(series)
    today = _today_full_amount(series, trade_date)
    if today is None or today <= 0:
        return None
    priors = [bar.amount for bar in series.daily if bar.date < trade_date and bar.amount > 0]
    if len(priors) < WINDOW:
        return None
    priors = priors[-WINDOW:]
    if any(value <= 0 for value in priors):
        return None
    average = sum(priors) / WINDOW
    if average <= 0:
        return None
    return today / average


# 基于 A 股申万一级真实 1 分钟成交额校准的日内累计成交占比曲线（距 09:30 的有效交易分钟数 → 累计占比）。
# 仅在同花顺分钟线（60/last1600.js）暂不可用时，结合实时成交额与前 5 日日线做盘中估算兜底。
_INTRADAY_VOL_CURVE: tuple[tuple[int, float], ...] = (
    (0, 0.016),    # 09:30 集合竞价首分钟
    (5, 0.099),    # 09:35
    (15, 0.192),   # 09:45
    (30, 0.292),   # 10:00
    (45, 0.375),   # 10:15
    (60, 0.441),   # 10:30
    (90, 0.538),   # 11:00
    (120, 0.621),  # 11:30 午休
    (150, 0.711),  # 13:30
    (180, 0.792),  # 14:00
    (210, 0.873),  # 14:30
    (230, 0.949),  # 14:50
    (240, 1.000),  # 15:00 收盘
)


def intraday_volume_fraction(hhmm: str) -> float | None:
    """将 HHMM 映射为 A 股日内累计成交额经验占比（0~1），分段线性插值。"""
    if not hhmm or len(hhmm) != 4 or not hhmm.isdigit():
        return None
    mins = _trading_minutes(hhmm)
    if mins <= _INTRADAY_VOL_CURVE[0][0]:
        return _INTRADAY_VOL_CURVE[0][1]
    if mins >= _INTRADAY_VOL_CURVE[-1][0]:
        return _INTRADAY_VOL_CURVE[-1][1]
    for (m0, f0), (m1, f1) in zip(_INTRADAY_VOL_CURVE, _INTRADAY_VOL_CURVE[1:]):
        if m0 <= mins <= m1:
            span = m1 - m0
            if span <= 0:
                return f1
            return f0 + (f1 - f0) * ((mins - m0) / span)
    return _INTRADAY_VOL_CURVE[-1][1]


def last_completed_amount_ratio(series: Series) -> tuple[float | None, str | None]:
    """最近一个已完成交易日的收盘 5 日额比（仅作极早盘或上游全挂时的最后兜底，明确标注日期）。"""
    valid = [bar for bar in series.daily if bar.amount > 0]
    if len(valid) < WINDOW + 1:
        return None, None
    latest = valid[-1]
    priors = valid[-(WINDOW + 1) : -1]
    average = sum(bar.amount for bar in priors) / WINDOW
    if average <= 0:
        return None, None
    label = f"前收 {latest.date[4:6]}-{latest.date[6:8]}" if len(latest.date) == 8 else "前收"
    return latest.amount / average, label


def fallback_amount_ratio(
    series: Series | None,
    *,
    live_amount: float | None,
    trade_date: str,
    cutoff: str,
    phase: str,
) -> tuple[float | None, str | None]:
    """同花顺精确同分钟 / 收盘口径暂缺时的多层实时兜底。

    优先级：
    1. 收盘刚切档（post/closed 且 15:00）：实时全天成交额 ÷ 前 5 日日线均额 → 标注「收盘·实」；
    2. 盘中/午休且已有前 5 日分钟线：实时累计成交额 ÷ 前 5 日同一分钟均额 → 标注「实时 HH:MM」；
    3. 盘中/午休仅有前 5 日日线：实时累计成交额 ÷ (前 5 日日均 × 日内进度占比) → 标注「估算 HH:MM」；
    4. 实时成交额也暂缺（如开盘前 2 分钟或概念未补成交额）：回退最近一个已完成交易日收盘 5 日额比 → 标注「前收 MM-DD」。
    """
    if series is None:
        return None, None

    has_live = isinstance(live_amount, (int, float)) and live_amount > 0

    if cutoff == CLOSE_HHMM:
        if has_live and phase in {"post", "closed"}:
            priors = [bar.amount for bar in series.daily if bar.date < trade_date and bar.amount > 0]
            if len(priors) >= WINDOW:
                average = sum(priors[-WINDOW:]) / WINDOW
                if average > 0:
                    return float(live_amount) / average, "收盘·实"
        return last_completed_amount_ratio(series)

    if has_live and phase in {"morning", "afternoon", "lunch"} and cutoff and len(cutoff) == 4:
        clock_text = f"{cutoff[:2]}:{cutoff[2:]}"
        # 2a. 优先用前 5 日真实同一分钟累计均值（最准，仅缺今日同花顺分时时启用）
        grouped = _minutes_by_date(series.minutes)
        prior_dates = _prior_trade_dates(series, trade_date)
        if len(prior_dates) >= WINDOW:
            priors_min: list[float] = []
            for date in prior_dates:
                amt = _sum_until(grouped.get(date) or [], cutoff)
                if amt is None:
                    priors_min = []
                    break
                priors_min.append(amt)
            if len(priors_min) == WINDOW:
                average = sum(priors_min) / WINDOW
                if average > 0:
                    return float(live_amount) / average, f"实时 {clock_text}"

        # 2b. 若前 5 日分钟线暂未就绪，则用前 5 日日线均额 × 经验日内成交进度占比估算
        # 开盘首 2 分钟（<09:32）集合竞价波动极大，跳过占比估算直接回退前收。
        if cutoff >= "0932":
            priors_daily = [bar.amount for bar in series.daily if bar.date < trade_date and bar.amount > 0]
            frac = intraday_volume_fraction(cutoff)
            if len(priors_daily) >= WINDOW and frac is not None and frac >= 0.03:
                expected = (sum(priors_daily[-WINDOW:]) / WINDOW) * frac
                if expected > 0:
                    return float(live_amount) / expected, f"估算 {clock_text}"

    return last_completed_amount_ratio(series)


def score_boards(
    rows: list[dict],
    series_by_id: dict[str, Series],
    *,
    kind: str,
    trade_date: str | None = None,
    cutoff: str | None = None,
    phase: str | None = None,
) -> None:
    """给板块行写入三列。缺数据写 None，不写 0。"""
    min_universe = MIN_UNIVERSE.get(kind, 24)
    closes_by_id: dict[str, list[tuple[str, float]]] = {}
    persist_returns_by_id: dict[str, dict[str, float]] = {}
    for row in rows:
        row.update(blank_pulse())
        series = series_by_id.get(str(row.get("id") or ""))
        if series is None:
            continue
        closes = _rank_closes(series)
        closes_by_id[str(row["id"])] = closes
        persist_returns_by_id[str(row["id"])] = _persist_returns(series)
        if trade_date is None or cutoff is None or phase is None:
            row_date, row_cutoff, row_phase = series_asof(series)
        else:
            row_date, row_cutoff, row_phase = trade_date, cutoff, phase
        ratio, ratio_clock = amount_ratio_with_clock(series, trade_date=row_date, cutoff=row_cutoff, phase=row_phase)
        row["amt_ratio"] = ratio
        row["amt_ratio_at"] = ratio_clock
        # 还没开盘，或今天休市时，同一时刻比较会空。改用该已完成交易日的收盘口径。
        if row["amt_ratio"] is None and row_cutoff == CLOSE_HHMM:
            row["amt_ratio"] = close_amount_ratio(series, trade_date=row_date)
            if row["amt_ratio"] is not None:
                row["amt_ratio_at"] = "收盘"

    persist_window = persist_window_dates(list(persist_returns_by_id.values()), min_universe)
    if len(persist_window) < WINDOW:
        return

    by_id = {str(row.get("id") or ""): row for row in rows}
    ret_values: dict[str, float] = {}
    first = persist_window[0]
    last = persist_window[-1]
    for board_id, closes in closes_by_id.items():
        mapping = dict(closes)
        base = _base_date(closes, first)
        if base is None or last not in mapping or base not in mapping:
            continue
        start = mapping[base]
        end = mapping[last]
        if start <= 0:
            continue
        # 窗口里的 5 个交易日都要有涨幅，否则 5 日涨幅的起点对不齐。
        if any(date not in persist_returns_by_id.get(board_id, {}) for date in persist_window):
            continue
        ret_values[board_id] = (end / start - 1) * 100

    ranks = _rank_map(ret_values)
    total = len(ret_values)
    for board_id, value in ret_values.items():
        row = by_id.get(board_id)
        if row is None:
            continue
        row["ret_5"] = value
        row["ret_5_rank"] = ranks.get(board_id)
        row["ret_5_total"] = total

    day_values: list[dict[str, float]] = []
    latest = persist_window[-1]
    for date in persist_window:
        day_values.append({
            board_id: mapping[date]
            for board_id, mapping in persist_returns_by_id.items()
            if date in mapping
        })

    for board_id, row in by_id.items():
        if board_id not in persist_returns_by_id:
            continue
        hits = 0
        missing = False
        for date, day in zip(persist_window, day_values):
            pct = day.get(board_id)
            # 历史日仍要求足够多样本。最近一天盘中可能还没齐，有涨幅就按已有样本排名。
            if pct is None or (date != latest and len(day) < min_universe):
                missing = True
                break
            if _in_top_n(board_id, day):
                hits += 1
        if not missing:
            row["persist_5"] = hits
