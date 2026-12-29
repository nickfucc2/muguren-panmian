"""同花顺全A 的进军/撤军/震荡，以及昨日打首板是否新高。

883957 同花顺全A（沪深京）：最新价对照「上一根日K」的高低。
那根K线和更早的K线若互相包含，锚区间取更宽的一段。
最新价高于锚高是进军，低于锚低是撤军，落在中间是震荡。
前一交易日收盘若是撤军，次日即使站上锚高也先记震荡，要先止跌一天。

883994 昨日打首板表现：用最新价比近 140 个交易日（约 7 个月）日K的最高价，超过才算新高。
比的是最新价，不是当天最高价；当天这根K线不参与前高计算。
"""

from __future__ import annotations


def ranges_include(high_a: float, low_a: float, high_b: float, low_b: float) -> bool:
    return (high_a >= high_b and low_a <= low_b) or (high_b >= high_a and low_b <= low_a)


def wider_anchor(bars: list[dict]) -> tuple[float, float, str] | None:
    """锚点从最后一根已完成K线起，遇到包含关系就把高低放宽。"""
    if not bars:
        return None
    high = float(bars[-1]["high"])
    low = float(bars[-1]["low"])
    anchor_date = str(bars[-1]["date"])
    for bar in reversed(bars[:-1]):
        prev_high = float(bar["high"])
        prev_low = float(bar["low"])
        if not ranges_include(high, low, prev_high, prev_low):
            break
        high = max(high, prev_high)
        low = min(low, prev_low)
    return high, low, anchor_date


def march_status(price: float, anchor_high: float, anchor_low: float, prev_retreat: bool) -> tuple[str, bool]:
    """返回 (进军|撤军|震荡, 是否因为撤军次日而被挡住)。"""
    if price > anchor_high:
        if prev_retreat:
            return "震荡", True
        return "进军", False
    if price < anchor_low:
        return "撤军", False
    return "震荡", False


def close_statuses(bars: list[dict]) -> list[str | None]:
    """逐日用收盘价回放状态。第一根没有锚，记为空。"""
    statuses: list[str | None] = []
    for index, bar in enumerate(bars):
        if index == 0:
            statuses.append(None)
            continue
        anchor = wider_anchor(bars[:index])
        if anchor is None or bar.get("close") is None:
            statuses.append(None)
            continue
        prev = statuses[-1] == "撤军"
        status, _blocked = march_status(float(bar["close"]), anchor[0], anchor[1], prev)
        statuses.append(status)
    return statuses


def is_new_high(price: float, prior_high: float | None) -> bool | None:
    if prior_high is None:
        return None
    return price > prior_high


def rhythm_action(march: str | None, new_high: bool | None) -> str | None:
    if march == "撤军":
        return "清仓"
    if march == "震荡":
        return "去弱留强"
    if march == "进军" and new_high is False:
        return "尾盘N字或低吸"
    if march == "进军" and new_high is True:
        return "猛猛冲"
    return None
