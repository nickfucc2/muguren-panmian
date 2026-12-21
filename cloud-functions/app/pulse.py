"""板块短线三列：5日持续性、5日涨幅比、较5日成交额。

只做计算和解析。行情拉取和缓存放在 market 里，避免这里依赖网络。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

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

TOP_FRACTION = 0.2
WINDOW = 5
MIN_UNIVERSE = {"industry": 24, "concept": 40}
# 开盘后第一根分钟线允许晚到 09:35。再晚就当作当天分时不完整。
OPEN_HHMM = "0935"


@dataclass(frozen=True)
class DailyBar:
    date: str
    close: float
    amount: float


@dataclass(frozen=True)
class MinuteBar:
    date: str
    hhmm: str
    close: float
    amount: float


@dataclass
class Series:
    code: str
    name: str
    daily: list[DailyBar]
    minutes: list[MinuteBar]


def blank_pulse() -> dict:
    return {
        "persist_5": None,
        "ret_5": None,
        "ret_5_rank": None,
        "ret_5_total": None,
        "amt_ratio": None,
    }


def top_cut(n: int) -> int:
    """同类涨幅前 20%，四舍五入，至少 1 名。"""
    if n <= 0:
        return 0
    return max(1, int(n * TOP_FRACTION + 0.5))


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


def _window_dates(return_maps: list[dict[str, float]], min_universe: int) -> list[str]:
    counts: dict[str, int] = {}
    for mapping in return_maps:
        for date in mapping:
            counts[date] = counts.get(date, 0) + 1
    eligible = [date for date, count in counts.items() if count >= min_universe]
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


def _in_front(pct: float, day_pcts: list[float]) -> bool:
    if not day_pcts:
        return False
    ordered = sorted(day_pcts, reverse=True)
    cut = top_cut(len(ordered))
    if cut <= 0 or cut > len(ordered):
        return False
    return pct >= ordered[cut - 1]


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


def amount_ratio(series: Series) -> float | None:
    """今日截至当前分钟的成交额 ÷ 前 5 个交易日同一分钟的平均成交额。

    同一分钟对不上，或前 5 日缺一天，返回 None。不用全天均额顶替。
    收盘后当前分钟是 15:00，累加结果等于全天。
    """
    grouped = _minutes_by_date(series.minutes)
    if not grouped:
        return None
    anchor = max(grouped)
    today = grouped[anchor]
    cutoff = max(bar.hhmm for bar in today)
    today_amount = _sum_until(today, cutoff)
    if today_amount is None:
        return None
    priors: list[float] = []
    for date in sorted((day for day in grouped if day < anchor), reverse=True):
        amount = _sum_until(grouped[date], cutoff)
        if amount is None:
            continue
        priors.append(amount)
        if len(priors) == WINDOW:
            break
    if len(priors) < WINDOW:
        return None
    average = sum(priors) / WINDOW
    if average <= 0:
        return None
    return today_amount / average


def close_amount_ratio(series: Series) -> float | None:
    """收盘后同一时刻就是全天。分钟线缺失时，用日线成交额做同一个比较。

    盘中不能用这个函数：前几日的日线成交额是全天，不是同一分钟。
    """
    bars = [bar for bar in series.daily if bar.amount > 0]
    if len(bars) < WINDOW + 1:
        return None
    today = bars[-1].amount
    priors = [bar.amount for bar in bars[-(WINDOW + 1) : -1]]
    if today <= 0 or len(priors) < WINDOW or any(value <= 0 for value in priors):
        return None
    average = sum(priors) / WINDOW
    if average <= 0:
        return None
    return today / average


def score_boards(rows: list[dict], series_by_id: dict[str, Series], *, kind: str) -> None:
    """给板块行写入三列。缺数据写 None，不写 0。"""
    min_universe = MIN_UNIVERSE.get(kind, 24)
    closes_by_id: dict[str, list[tuple[str, float]]] = {}
    returns_by_id: dict[str, dict[str, float]] = {}
    for row in rows:
        row.update(blank_pulse())
        series = series_by_id.get(str(row.get("id") or ""))
        if series is None:
            continue
        closes = _closes(series)
        closes_by_id[str(row["id"])] = closes
        returns_by_id[str(row["id"])] = _returns(closes)
        row["amt_ratio"] = amount_ratio(series)

    window = _window_dates(list(returns_by_id.values()), min_universe)
    if len(window) < WINDOW:
        return

    day_values: list[dict[str, float]] = []
    for date in window:
        day_values.append({
            board_id: mapping[date]
            for board_id, mapping in returns_by_id.items()
            if date in mapping
        })

    ret_values: dict[str, float] = {}
    first = window[0]
    last = window[-1]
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
        if any(date not in returns_by_id.get(board_id, {}) for date in window):
            continue
        ret_values[board_id] = (end / start - 1) * 100

    ranks = _rank_map(ret_values)
    total = len(ret_values)
    by_id = {str(row.get("id") or ""): row for row in rows}
    for board_id, value in ret_values.items():
        row = by_id.get(board_id)
        if row is None:
            continue
        row["ret_5"] = value
        row["ret_5_rank"] = ranks.get(board_id)
        row["ret_5_total"] = total

    for board_id, row in by_id.items():
        if board_id not in returns_by_id:
            continue
        hits = 0
        missing = False
        for day in day_values:
            pct = day.get(board_id)
            if pct is None or len(day) < min_universe:
                missing = True
                break
            if _in_front(pct, list(day.values())):
                hits += 1
        if not missing:
            row["persist_5"] = hits
