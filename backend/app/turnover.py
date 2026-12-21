"""两市成交额，以及相对上一交易日同一时刻的变化。

两市 = 上证指数 sh000001 + 深证综指 sz399106，不含北交所。
深证成指 sz399001 的成交额不是全深市，不参与计算。

新浪 5 分钟 K 线的 day 是这一柱的结束时刻：首柱 09:35（集合竞价和
09:30–09:35 合在这一柱里），上午最后一根 11:30，午后第一根 13:05，
收盘柱 15:00。amount 单位是元。

腾讯行情里指数成交额在第 37/57 字段，单位是万元；解析成元后再相加。

对齐：
- 连续竞价：结束时刻 <= 当前时刻的柱整段计入上一交易日；正在走的这一柱
  按已过秒数 / 300 线性分摊上一交易日同一柱。
- 09:30–09:35：首柱混有集合竞价，对不齐，留空。
- 午休 11:30–13:00：对齐到 11:30。
- 收盘后、周末，以及还没有今天行情时（盘前、休市）：对比最近一个完整
  交易日和它的前一交易日全天。
取不到时金额和变化都是 None，不用 0。
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta

from app.clock import SH, now_sh, session_info
from app.parsers import fnum

SH_SYMBOL = "sh000001"
SZ_SYMBOL = "sz399106"
# 深证综指覆盖全深市成交额。深证成指 sz399001 不能代替它。
TURNOVER_SYMBOLS = (SH_SYMBOL, SZ_SYMBOL)

NOTE_SAME_TIME = (
    "两市 = 上证指数 + 深证综指，不含北交所。"
    "新浪 5 分钟柱的时间戳是结束时刻；已结束的柱整段计入，正在走的柱按已过秒数分摊上一交易日同一柱。"
    "午休对齐到 11:30。"
)
NOTE_FULL_DAY = "收盘后对比上一交易日全天。两市 = 上证指数 + 深证综指，不含北交所。"
NOTE_OPENING = "开盘第一根 5 分钟柱含集合竞价，对齐到 09:35 再比较。"
NOTE_MISSING = "两市成交额暂时没有取到"


def _session_ends(open_h: int, open_m: int, close_h: int, close_m: int) -> list[time]:
    cursor = datetime(2000, 1, 1, open_h, open_m)
    end = datetime(2000, 1, 1, close_h, close_m)
    ends: list[time] = []
    while cursor < end:
        cursor += timedelta(minutes=5)
        ends.append(cursor.time())
    return ends


SESSION_BAR_ENDS: tuple[time, ...] = tuple(_session_ends(9, 30, 11, 30) + _session_ends(13, 0, 15, 0))


class KBar:
    __slots__ = ("end", "amount")

    def __init__(self, end: datetime, amount: float) -> None:
        self.end = end
        self.amount = amount


def parse_sina_kline(payload) -> list[KBar]:
    """新浪 getKLineData 的 amount 是该 5 分钟柱的成交额，单位元。"""
    if not isinstance(payload, list):
        raise ValueError("新浪K线不是数组")
    found: dict[datetime, KBar] = {}
    for row in payload:
        if not isinstance(row, dict):
            continue
        raw_day = row.get("day")
        amount = fnum(row.get("amount"))
        if not isinstance(raw_day, str) or amount is None or amount < 0:
            continue
        try:
            end = datetime.strptime(raw_day.strip(), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        end = end.replace(tzinfo=SH)
        found[end] = KBar(end, amount)
    return [found[key] for key in sorted(found)]


def bars_by_day(bars: list[KBar]) -> dict[date, dict[time, float]]:
    grouped: dict[date, dict[time, float]] = {}
    for bar in bars:
        grouped.setdefault(bar.end.date(), {})[bar.end.time()] = bar.amount
    return grouped


def _window_start(end: time) -> time:
    base = datetime(2000, 1, 1, end.hour, end.minute, end.second)
    return (base - timedelta(minutes=5)).time()


def _seconds_after(start: time, clock: time) -> float:
    a = datetime(2000, 1, 1, start.hour, start.minute, start.second)
    b = datetime(2000, 1, 1, clock.hour, clock.minute, clock.second)
    return (b - a).total_seconds()


def full_day_amount(day_bars: dict[time, float]) -> float | None:
    if any(end not in day_bars for end in SESSION_BAR_ENDS):
        return None
    return sum(day_bars[end] for end in SESSION_BAR_ENDS)


def cumulative_same_time(day_bars: dict[time, float], clock: time) -> float | None:
    """上一交易日截至 clock 的累计成交额。缺柱时返回 None，不把残缺合计当成 0。"""
    if time(11, 30) <= clock < time(13, 0):
        clock = time(11, 30)
    if clock >= time(15, 0):
        return full_day_amount(day_bars)
    if clock < time(9, 35):
        return None

    needed = [end for end in SESSION_BAR_ENDS if end <= clock]
    if any(end not in day_bars for end in needed):
        return None
    total = sum(day_bars[end] for end in needed)
    if clock in SESSION_BAR_ENDS:
        return total

    in_progress = next((end for end in SESSION_BAR_ENDS if end > clock), None)
    if in_progress is None or in_progress not in day_bars:
        return None
    start = _window_start(in_progress)
    if clock < start:
        return total
    elapsed = _seconds_after(start, clock)
    if elapsed <= 0:
        return total
    return total + day_bars[in_progress] * min(elapsed / 300.0, 1.0)


def empty_turnover(now: datetime, note: str = NOTE_MISSING) -> dict:
    current = now_sh(now)
    return {
        "amount": None,
        "change": None,
        "prev_amount": None,
        "prev_date": None,
        "compare_at": None,
        "mode": "unavailable",
        "symbols": list(TURNOVER_SYMBOLS),
        "as_of": current.isoformat(timespec="seconds"),
        "note": note,
    }


def _clock_of(quote_time: str | None) -> time | None:
    if not quote_time:
        return None
    match = re.search(r"(\d{2}):(\d{2}):(\d{2})", quote_time)
    if not match:
        return None
    return time(int(match.group(1)), int(match.group(2)), int(match.group(3)))


def _live_pair(live: dict | None) -> tuple[str, float, time | None] | None:
    if not isinstance(live, dict):
        return None
    sh = live.get(SH_SYMBOL) if isinstance(live.get(SH_SYMBOL), dict) else None
    sz = live.get(SZ_SYMBOL) if isinstance(live.get(SZ_SYMBOL), dict) else None
    if not sh or not sz:
        return None
    if sh.get("quote_date") != sz.get("quote_date") or not sh.get("quote_date"):
        return None
    sh_amount = sh.get("amount")
    sz_amount = sz.get("amount")
    if not isinstance(sh_amount, (int, float)) or not isinstance(sz_amount, (int, float)):
        return None
    if sh_amount <= 0 or sz_amount <= 0:
        return None
    clocks = [item for item in (_clock_of(sh.get("quote_time")), _clock_of(sz.get("quote_time"))) if item]
    clock = min(clocks) if clocks else None
    return str(sh["quote_date"]), float(sh_amount) + float(sz_amount), clock


def _payload(
    now: datetime,
    *,
    amount: float,
    change: float,
    prev_amount: float,
    prev_date: date,
    compare_at: str,
    mode: str,
    note: str,
) -> dict:
    if amount <= 0 or prev_amount <= 0:
        return empty_turnover(now)
    current = now_sh(now)
    return {
        "amount": amount,
        "change": change,
        "prev_amount": prev_amount,
        "prev_date": prev_date.isoformat(),
        "compare_at": compare_at,
        "mode": mode,
        "symbols": list(TURNOVER_SYMBOLS),
        "as_of": current.isoformat(timespec="seconds"),
        "note": note,
    }


def _full_dates(sh_days: dict[date, dict[time, float]], sz_days: dict[date, dict[time, float]]) -> list[date]:
    dates = sorted(set(sh_days) & set(sz_days))
    return [day for day in dates if full_day_amount(sh_days[day]) is not None and full_day_amount(sz_days[day]) is not None]


def _full_day_pair(
    sh_days: dict[date, dict[time, float]],
    sz_days: dict[date, dict[time, float]],
    live: tuple[str, float, time | None] | None,
) -> tuple[float, float, date, date] | None:
    full_dates = _full_dates(sh_days, sz_days)
    live_day = date.fromisoformat(live[0]) if live else None
    if live and live_day and (not full_dates or live_day > full_dates[-1]):
        if not full_dates:
            return None
        prev = full_dates[-1]
        prev_amount = (full_day_amount(sh_days[prev]) or 0) + (full_day_amount(sz_days[prev]) or 0)
        return live[1], prev_amount, live_day, prev
    if len(full_dates) < 2:
        return None
    session = full_dates[-1]
    prev = full_dates[-2]
    if live and live_day == session:
        amount = live[1]
    else:
        amount = (full_day_amount(sh_days[session]) or 0) + (full_day_amount(sz_days[session]) or 0)
    prev_amount = (full_day_amount(sh_days[prev]) or 0) + (full_day_amount(sz_days[prev]) or 0)
    return amount, prev_amount, session, prev


def compose_turnover(
    sh_bars: list[KBar] | None,
    sz_bars: list[KBar] | None,
    live: dict | None,
    now: datetime,
) -> dict:
    current = now_sh(now)
    if not sh_bars or not sz_bars:
        return empty_turnover(current)
    sh_days = bars_by_day(sh_bars)
    sz_days = bars_by_day(sz_bars)
    dates = sorted(set(sh_days) & set(sz_days))
    if len(dates) < 1:
        return empty_turnover(current)

    phase = session_info(current)["phase"]
    live_pair = _live_pair(live)
    clock_now = current.time().replace(microsecond=0)

    if phase in {"morning", "lunch", "afternoon"} and live_pair and live_pair[0] == current.date().isoformat():
        if phase == "morning" and clock_now < time(9, 35):
            return empty_turnover(current, NOTE_OPENING)
        if phase == "lunch" or time(11, 30) <= clock_now < time(13, 0):
            clock = time(11, 30)
            compare_at = "11:30:00"
        else:
            clock = live_pair[2] or clock_now
            compare_at = clock.strftime("%H:%M:%S")
        prev_days = [day for day in dates if day < current.date()]
        if not prev_days:
            return empty_turnover(current)
        prev = prev_days[-1]
        prev_sh = cumulative_same_time(sh_days[prev], clock)
        prev_sz = cumulative_same_time(sz_days[prev], clock)
        if prev_sh is None or prev_sz is None:
            return empty_turnover(current)
        prev_amount = prev_sh + prev_sz
        amount = live_pair[1]
        return _payload(
            current,
            amount=amount,
            change=amount - prev_amount,
            prev_amount=prev_amount,
            prev_date=prev,
            compare_at=compare_at,
            mode="same_time",
            note=NOTE_SAME_TIME,
        )

    closed = _full_day_pair(sh_days, sz_days, live_pair)
    if closed is None:
        return empty_turnover(current)
    amount, prev_amount, _session, prev = closed
    return _payload(
        current,
        amount=amount,
        change=amount - prev_amount,
        prev_amount=prev_amount,
        prev_date=prev,
        compare_at="15:00:00",
        mode="full_day",
        note=NOTE_FULL_DAY,
    )
