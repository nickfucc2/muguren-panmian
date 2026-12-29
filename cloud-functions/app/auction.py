"""集合竞价选股打分引擎与快照解析（纯计算模块，无网络依赖）。

五维 100 分制（缺盘前 09:15–09:25 轨迹时按实际可用满分等比折算，绝不拿假数凑分）：
1. 9:20–9:25 不可撤单段斜率（25 分，盘前实时采集）
2. 9:20 撤单健康度（20 分，盘前实时采集；核按钮撤单直接否决）
3. 竞价量能与资金规模（25 分 = 爆量比 12 分 + 资金额下限 8 分 + 竞价换手健康度 5 分）
4. 未匹配承接 + 健康开盘区间（20 分 = 倒 U 型防一致开盘带 10 分 + 9:24:55 未匹配净额/失衡比 10 分）
5. 板块共振与大盘节奏（10 分 = 同板块共振 7 分 + 全A 节奏 3 分）

动态买入阈值：全A 进军 ≥ 75 分，震荡 ≥ 82 分，撤军 ≥ 85 分（提示偏观望）。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.parsers import fnum, market_of, norm_code

AUCTION_THRESHOLDS = {
    "进军": 75.0,
    "震荡": 82.0,
    "撤军": 85.0,
}


@dataclass(frozen=True)
class AuctionTick:
    ts: str  # HHMMSS
    price: float
    prev_close: float
    open_price: float | None
    matched_vol: float  # 手（竞价期 bid1_vol）
    bid_unmatched_vol: float  # 手（竞价期 bid2_vol）
    ask_unmatched_vol: float  # 手（竞价期 ask2_vol）
    total_vol: float  # 手（当日累计成交量）
    total_amount: float  # 元（当日累计成交额）
    float_mv: float | None  # 元（流通市值）


def auction_threshold(march: str | None) -> float:
    return AUCTION_THRESHOLDS.get(str(march or ""), 82.0)


def _limit_scale(code: str, st: bool) -> float:
    if st:
        return 0.5
    if code.startswith(("30", "68")):
        return 1.8
    if code.startswith(("4", "8", "92")):
        return 2.5
    return 1.0


def _limit_pct_threshold(code: str, st: bool) -> float:
    if st:
        return 4.8
    if code.startswith(("30", "68")):
        return 19.5
    if code.startswith(("4", "8", "92")):
        return 29.5
    return 9.5


def parse_tencent_auction_ticks(text: str) -> dict[str, AuctionTick]:
    """解析腾讯 qt.gtimg.cn 批量行情快照，保留竞价期关键盘口字段。"""
    out: dict[str, AuctionTick] = {}
    for line in (text or "").split(";"):
        if '="' not in line:
            continue
        body = line.split('="', 1)[1].rstrip('"')
        parts = body.split("~")
        if len(parts) < 46:
            continue
        code = norm_code(parts[2])
        if not code:
            continue
        prev_close = fnum(parts[4])
        if prev_close is None or prev_close <= 0:
            continue
        bid1_p = fnum(parts[9])
        price = fnum(parts[3])
        open_p = fnum(parts[5])
        # 集合竞价 09:15–09:24:59 期间，parts[3] 可能为 0，此时虚拟撮合价在 bid1_p（parts[9]）
        effective_price = price if (price and price > 0) else (bid1_p if (bid1_p and bid1_p > 0) else (open_p or 0.0))
        if effective_price <= 0:
            continue
        stamp = str(parts[30] or "")
        ts = stamp[8:14] if len(stamp) >= 14 and stamp[:14].isdigit() else ""
        matched_vol = max(0.0, fnum(parts[10]) or 0.0)
        bid_unmatched = max(0.0, fnum(parts[12]) or 0.0)
        ask_unmatched = max(0.0, fnum(parts[22]) or 0.0)
        total_vol = max(0.0, fnum(parts[6]) or 0.0)
        amt_wan = fnum(parts[37])
        total_amount = max(0.0, amt_wan * 10000.0) if amt_wan is not None else 0.0
        float_yi = fnum(parts[44])
        float_mv = float_yi * 1e8 if (float_yi is not None and float_yi > 0) else None
        out[code] = AuctionTick(
            ts=ts,
            price=effective_price,
            prev_close=prev_close,
            open_price=open_p if (open_p and open_p > 0) else None,
            matched_vol=matched_vol,
            bid_unmatched_vol=bid_unmatched,
            ask_unmatched_vol=ask_unmatched,
            total_vol=total_vol,
            total_amount=total_amount,
            float_mv=float_mv,
        )
    return out


def parse_tencent_first_minute(payload: dict, symbol: str) -> tuple[float | None, float | None, float | None]:
    """从腾讯分时 query 的第一根 0930 柱精确还原 09:25 集合竞价撮合（价格、手数、金额元）。"""
    data = payload.get("data") if isinstance(payload, dict) else None
    node = data.get(symbol) if isinstance(data, dict) else None
    inner = node.get("data") if isinstance(node, dict) else None
    rows = inner.get("data") if isinstance(inner, dict) else None
    if not isinstance(rows, list) or not rows:
        return None, None, None
    first = str(rows[0] or "").strip().split()
    if len(first) < 4 or first[0] != "0930":
        return None, None, None
    price = fnum(first[1])
    vol = fnum(first[2])
    amount = fnum(first[3])
    if price is None or price <= 0 or vol is None or vol < 0:
        return None, None, None
    if amount is None or amount <= 0:
        amount = vol * 100.0 * price
    return price, vol, amount


def tick_to_dict(tick: AuctionTick) -> dict:
    return {
        "ts": tick.ts,
        "price": tick.price,
        "prev_close": tick.prev_close,
        "open_price": tick.open_price,
        "matched_vol": tick.matched_vol,
        "bid_unmatched_vol": tick.bid_unmatched_vol,
        "ask_unmatched_vol": tick.ask_unmatched_vol,
        "total_vol": tick.total_vol,
        "total_amount": tick.total_amount,
        "float_mv": tick.float_mv,
    }


def tick_from_dict(raw: dict) -> AuctionTick | None:
    if not isinstance(raw, dict):
        return None
    price = fnum(raw.get("price"))
    prev_close = fnum(raw.get("prev_close"))
    if price is None or price <= 0 or prev_close is None or prev_close <= 0:
        return None
    return AuctionTick(
        ts=str(raw.get("ts") or ""),
        price=price,
        prev_close=prev_close,
        open_price=fnum(raw.get("open_price")),
        matched_vol=max(0.0, fnum(raw.get("matched_vol")) or 0.0),
        bid_unmatched_vol=max(0.0, fnum(raw.get("bid_unmatched_vol")) or 0.0),
        ask_unmatched_vol=max(0.0, fnum(raw.get("ask_unmatched_vol")) or 0.0),
        total_vol=max(0.0, fnum(raw.get("total_vol")) or 0.0),
        total_amount=max(0.0, fnum(raw.get("total_amount")) or 0.0),
        float_mv=fnum(raw.get("float_mv")),
    )


def analyze_live_ticks(ticks: list[AuctionTick]) -> dict:
    """分析 09:15–09:25 盘前实时采样轨迹，提取 9:20 撤单、9:20–9:25 斜率与 9:24:55 未匹配净额。"""
    ordered = sorted((t for t in ticks if t.ts), key=lambda t: t.ts)
    pre_920 = [t for t in ordered if "091500" <= t.ts <= "091959"]
    locked = [t for t in ordered if "092000" <= t.ts <= "092505"]

    # ① 9:20 撤单健康度（20 分）
    cancel_score: float | None = None
    cancel_veto = False
    cancel_note = "未录到 9:20 前后快照"
    if pre_920 and locked:
        before = pre_920[-1]
        after = locked[0]
        p_chg = (after.price / before.price - 1.0) * 100.0 if before.price > 0 else 0.0
        vol_drop = ((before.matched_vol - after.matched_vol) / before.matched_vol) if before.matched_vol > 0 else 0.0
        if p_chg <= -3.0 or (vol_drop >= 0.60 and p_chg <= -1.0):
            cancel_score = 0.0
            cancel_veto = True
            cancel_note = f"9:20 撤单砸盘（价 {p_chg:+.1f}%，量减 {vol_drop * 100:.0f}%）"
        elif p_chg <= -1.0 or vol_drop >= 0.35:
            cancel_score = 10.0
            cancel_note = f"9:20 轻度回撤（价 {p_chg:+.1f}%）"
        elif p_chg >= 0.0 and vol_drop <= 0.15:
            cancel_score = 20.0
            cancel_note = f"9:20 无撤单砸盘（价 {p_chg:+.1f}%）"
        else:
            cancel_score = 16.0
            cancel_note = f"9:20 筹码基本稳定（价 {p_chg:+.1f}%）"

    # ② 9:20–9:25 不可撤单段斜率（25 分）
    slope_score: float | None = None
    slope_note = "未录到 9:20–9:25 轨迹"
    if len(locked) >= 2:
        first = locked[0]
        last = locked[-1]
        total_pct = (last.price / first.price - 1.0) * 100.0 if first.price > 0 else 0.0
        early = [t for t in locked if t.ts <= "092440"]
        mid_pct = (early[-1].price / first.price - 1.0) * 100.0 if (early and first.price > 0) else total_pct
        tail_jump = total_pct - mid_pct
        vol_growth = (last.matched_vol / first.matched_vol) if first.matched_vol > 0 else 1.0
        if total_pct < -0.5:
            slope_score = 0.0
            slope_note = f"不可撤单段回落（{total_pct:+.2f}%）"
        elif total_pct >= 0.8 and tail_jump > 0.75 * total_pct and mid_pct <= 0.2:
            slope_score = 10.0
            slope_note = f"尾秒偷袭拉升（总 {total_pct:+.2f}%，尾段 +{tail_jump:.2f}%）"
        elif total_pct >= 0.8 and vol_growth >= 1.15:
            slope_score = 25.0
            slope_note = f"量价稳步抬升（价 {total_pct:+.2f}%，量 {vol_growth:.2f}x）"
        elif total_pct >= 0.3:
            slope_score = 20.0
            slope_note = f"温和抬升（{total_pct:+.2f}%）"
        elif total_pct >= -0.2:
            slope_score = 15.0
            slope_note = f"横盘承接稳定（{total_pct:+.2f}%）"
        else:
            slope_score = 8.0
            slope_note = f"微幅走弱（{total_pct:+.2f}%）"

    # ③ 9:24:20–09:24:59 未匹配买单净额与失衡度（10 分）
    unmatched_net: float | None = None
    unmatched_imbalance: float | None = None
    unmatched_score: float | None = None
    unmatched_note = "未录到 9:24 盘前未匹配单"
    final_pre_match = [t for t in locked if t.ts <= "092459"]
    if final_pre_match:
        snap = final_pre_match[-1]
        net_lots = snap.bid_unmatched_vol - snap.ask_unmatched_vol
        denom = snap.matched_vol + snap.bid_unmatched_vol + snap.ask_unmatched_vol
        unmatched_net = net_lots * 100.0 * snap.price
        unmatched_imbalance = (net_lots / denom) if denom > 0 else 0.0
        if unmatched_net >= 3e7 and unmatched_imbalance >= 0.20:
            unmatched_score = 10.0
            unmatched_note = f"买方未匹配强承接（+{unmatched_net / 1e4:.0f}万，失衡 {unmatched_imbalance * 100:+.0f}%）"
        elif unmatched_net >= 1.5e7 and unmatched_imbalance >= 0.10:
            unmatched_score = 8.0
            unmatched_note = f"买方未匹配占优（+{unmatched_net / 1e4:.0f}万）"
        elif unmatched_net > 0:
            unmatched_score = 5.0
            unmatched_note = f"轻度买方未匹配（+{unmatched_net / 1e4:.0f}万）"
        elif unmatched_net == 0:
            unmatched_score = 3.0
            unmatched_note = "买卖未匹配基本均衡"
        else:
            unmatched_score = 0.0
            unmatched_note = f"卖方未匹配压盘（{unmatched_net / 1e4:.0f}万）"

    latest = ordered[-1] if ordered else None
    live_price = latest.price if latest else None
    live_vol = None
    live_amt = None
    if latest:
        if latest.total_vol > 0:
            live_vol = latest.total_vol
            live_amt = latest.total_amount if latest.total_amount > 0 else latest.total_vol * 100.0 * latest.price
        elif latest.matched_vol > 0:
            live_vol = latest.matched_vol
            live_amt = latest.matched_vol * 100.0 * latest.price

    return {
        "has_live": bool(locked),
        "cancel_score": cancel_score,
        "cancel_veto": cancel_veto,
        "cancel_note": cancel_note,
        "slope_score": slope_score,
        "slope_note": slope_note,
        "unmatched_net": unmatched_net,
        "unmatched_imbalance": unmatched_imbalance,
        "unmatched_score": unmatched_score,
        "unmatched_note": unmatched_note,
        "live_price": live_price,
        "live_vol": live_vol,
        "live_amt": live_amt,
    }


def _score_open_band(open_pct: float | None, prev_kind: str, code: str, st: bool) -> tuple[float | None, str, list[str]]:
    """倒 U 型健康开盘区间（10 分）：基于 2,599 样本回测，奖励温和弱转强，惩罚 ≥7% 准一字一致陷阱。"""
    if open_pct is None:
        return None, "暂无竞价涨幅", []
    scale = _limit_scale(code, st)
    norm_pct = open_pct / scale
    tags: list[str] = []
    if prev_kind == "zb":
        if 0.0 <= norm_pct <= 3.5:
            tags.append("弱转强")
            return 10.0, f"炸板弱转强黄金带（{open_pct:+.2f}%）", tags
        if 3.5 < norm_pct <= 5.5:
            tags.append("强弱转强")
            return 6.0, f"炸板偏高开（{open_pct:+.2f}%）", tags
        if -2.0 <= norm_pct < 0.0:
            return 3.0, f"炸板微低开（{open_pct:+.2f}%）", tags
        if norm_pct > 5.5:
            tags.append("高开防一致")
            return 1.0, f"炸板过高开防兑现（{open_pct:+.2f}%）", tags
        return 0.0, f"炸板弱势低开（{open_pct:+.2f}%）", tags

    # 昨日涨停接力
    if 1.0 <= norm_pct <= 4.5:
        tags.append("黄金高开")
        return 10.0, f"黄金接力高开（{open_pct:+.2f}%）", tags
    if 0.0 <= norm_pct < 1.0:
        tags.append("温和承接")
        return 8.0, f"平/微高开承接（{open_pct:+.2f}%）", tags
    if 4.5 < norm_pct <= 6.8:
        return 5.0, f"强势高开需防分歧（{open_pct:+.2f}%）", tags
    if -2.0 <= norm_pct < 0.0:
        return 3.0, f"小幅低开（{open_pct:+.2f}%）", tags
    if norm_pct > 6.8:
        tags.append("准一字防一致")
        return 0.0, f"准一字高开一致陷阱（{open_pct:+.2f}%）", tags
    return 0.0, f"大幅低开走弱（{open_pct:+.2f}%）", tags


def _score_volume_and_capital(
    auction_amount: float | None,
    prev_amount: float | None,
    float_mv: float | None,
) -> tuple[float | None, float | None, float | None, list[dict], list[str]]:
    """③ 竞价量能与资金规模（25 分 = 爆量比 12 分 + 资金额下限 8 分 + 竞价换手上限 5 分）。"""
    parts: list[dict] = []
    tags: list[str] = []
    vol_ratio: float | None = None
    auction_turnover: float | None = None

    if auction_amount is not None and prev_amount is not None and prev_amount > 0:
        vol_ratio = auction_amount / prev_amount * 100.0
        if 5.0 <= vol_ratio <= 15.0:
            vr_score = 12.0
            vr_note = f"爆量比 {vol_ratio:.1f}%（5%~15% 黄金带）"
            tags.append("黄金爆量")
        elif (3.0 <= vol_ratio < 5.0) or (15.0 < vol_ratio <= 22.0):
            vr_score = 8.0
            vr_note = f"爆量比 {vol_ratio:.1f}%（次优区间）"
        elif (1.5 <= vol_ratio < 3.0) or (22.0 < vol_ratio <= 30.0):
            vr_score = 4.0
            vr_note = f"爆量比 {vol_ratio:.1f}%（偏弱或偏热）"
        else:
            vr_score = 0.0
            if vol_ratio > 30.0:
                vr_note = f"爆量比 {vol_ratio:.1f}%（>30% 筹码松动易炸）"
                tags.append("竞价过热")
            else:
                vr_note = f"爆量比 {vol_ratio:.1f}%（人气不足）"
        parts.append({"key": "vol_ratio", "label": "竞价爆量比", "score": vr_score, "max": 12.0, "note": vr_note})

    if auction_amount is not None and auction_amount >= 0:
        wan = auction_amount / 1e4
        if auction_amount >= 5e7:
            cap_score = 8.0
            cap_note = f"竞价额 {wan / 1e4:.2f}亿（大资金共识）"
        elif auction_amount >= 2e7:
            cap_score = 7.0
            cap_note = f"竞价额 {wan:.0f}万（资金规模健康）"
        elif auction_amount >= 1e7:
            cap_score = 4.0
            cap_note = f"竞价额 {wan:.0f}万（偏小）"
        else:
            cap_score = 0.0
            cap_note = f"竞价额 {wan:.0f}万（<1000万资金不足）"
            tags.append("资金偏小")
        parts.append({"key": "capital", "label": "竞价资金额", "score": cap_score, "max": 8.0, "note": cap_note})

    if auction_amount is not None and float_mv is not None and float_mv > 0:
        auction_turnover = auction_amount / float_mv * 100.0
        if 0.5 <= auction_turnover <= 3.5:
            turn_score = 5.0
            turn_note = f"竞价换手 {auction_turnover:.2f}%（0.5%~3.5% 健康）"
        elif (0.2 <= auction_turnover < 0.5) or (3.5 < auction_turnover <= 5.0):
            turn_score = 3.0
            turn_note = f"竞价换手 {auction_turnover:.2f}%"
        elif auction_turnover < 0.2:
            turn_score = 1.0
            turn_note = f"竞价换手 {auction_turnover:.2f}%（偏冷）"
        else:
            turn_score = 0.0
            turn_note = f"竞价换手 {auction_turnover:.2f}%（>5% 筹码过度松动）"
            tags.append("换手过热")
        parts.append({"key": "turnover", "label": "竞价换手", "score": turn_score, "max": 5.0, "note": turn_note})

    total_got = sum(p["score"] for p in parts) if parts else None
    return total_got, vol_ratio, auction_turnover, parts, tags


def score_auction_candidate(
    *,
    code: str,
    name: str,
    st: bool,
    prev_kind: str,
    prev_boards: int,
    prev_board_label: str,
    prev_reason: str,
    prev_amount: float | None,
    float_mv: float | None,
    open_price: float | None,
    prev_close: float | None,
    live_price: float | None,
    live_pct: float | None,
    low_price: float | None,
    high_price: float | None,
    auction_amount: float | None,
    ticks: list[AuctionTick] | None = None,
    board_resonance: int = 1,
    march: str | None = None,
    industry: str = "",
    board_id: str = "",
    prev_ct: int = 0,
    prev_turnover: float | None = None,
    theme_group: str = "",
    theme_board_id: str = "",
) -> dict:
    """计算单只候选股的集合竞价综合评分与完整明细。"""
    live_info = analyze_live_ticks(ticks or [])
    effective_open = open_price if (open_price and open_price > 0) else live_info["live_price"]
    effective_amt = auction_amount if (auction_amount is not None and auction_amount > 0) else live_info["live_amt"]

    open_pct: float | None = None
    if effective_open is not None and prev_close is not None and prev_close > 0:
        open_pct = (effective_open / prev_close - 1.0) * 100.0

    current_pct = live_pct
    if current_pct is None and live_price is not None and prev_close is not None and prev_close > 0:
        current_pct = (live_price / prev_close - 1.0) * 100.0
    if current_pct is None:
        current_pct = open_pct

    # 判断买不进的一字板：竞价已达涨停价，且（全天高低价重合 或 尚未开盘前买方未匹配压倒性顶死）
    lim_th = _limit_pct_threshold(code, st)
    is_one_word = False
    if open_pct is not None and open_pct >= lim_th:
        if low_price is not None and high_price is not None and prev_close and prev_close > 0:
            if abs(high_price - low_price) / prev_close < 0.002 and (effective_open or 0) >= high_price * 0.998:
                is_one_word = True
        elif live_info["unmatched_imbalance"] is not None and live_info["unmatched_imbalance"] >= 0.7:
            is_one_word = True

    breakdown: list[dict] = []
    tags: list[str] = []

    # 1) 9:20–9:25 不可撤单段斜率（25）
    if live_info["slope_score"] is not None:
        breakdown.append({
            "key": "slope",
            "label": "9:20–9:25斜率",
            "score": live_info["slope_score"],
            "max": 25.0,
            "note": live_info["slope_note"],
        })
        if live_info["slope_score"] >= 20.0:
            tags.append("稳步抬升")
        elif live_info["slope_score"] == 10.0:
            tags.append("尾秒偷袭")

    # 2) 9:20 撤单健康度（20）
    if live_info["cancel_score"] is not None:
        breakdown.append({
            "key": "cancel",
            "label": "9:20撤单健康",
            "score": live_info["cancel_score"],
            "max": 20.0,
            "note": live_info["cancel_note"],
        })
        if live_info["cancel_veto"]:
            tags.append("核按钮撤单")

    # 3) 竞价量能与资金规模（25 = 12 + 8 + 5）
    _vol_total, vol_ratio, auction_turnover, vol_parts, vol_tags = _score_volume_and_capital(
        effective_amt, prev_amount, float_mv
    )
    breakdown.extend(vol_parts)
    tags.extend(vol_tags)

    # 4) 健康开盘区间（10） + 未匹配承接（10）
    open_score, open_note, open_tags = _score_open_band(open_pct, prev_kind, code, st)
    if open_score is not None:
        breakdown.append({"key": "open_band", "label": "开盘区间", "score": open_score, "max": 10.0, "note": open_note})
    tags.extend(open_tags)

    if live_info["unmatched_score"] is not None:
        breakdown.append({
            "key": "unmatched",
            "label": "未匹配承接",
            "score": live_info["unmatched_score"],
            "max": 10.0,
            "note": live_info["unmatched_note"],
        })
        if live_info["unmatched_score"] >= 8.0:
            tags.append("买盘承接")
        elif live_info["unmatched_score"] == 0.0:
            tags.append("卖盘压单")

    # 5) 板块与大盘共振（10 = 7 + 3）
    res_score = 7.0 if board_resonance >= 3 else (4.0 if board_resonance == 2 else 1.0)
    march_score = 3.0 if march == "进军" else (1.0 if march == "震荡" else 0.0)
    res_note = f"同板块候选 {board_resonance} 家 · 全A{march or '待定'}"
    breakdown.append({"key": "resonance", "label": "板块大盘共振", "score": res_score + march_score, "max": 10.0, "note": res_note})
    if board_resonance >= 3:
        tags.append("板块共振")

    if is_one_word:
        tags.insert(0, "一字买不进")

    max_pts = sum(p["max"] for p in breakdown)
    got_pts = sum(p["score"] for p in breakdown)
    score: float | None = round(got_pts / max_pts * 100.0, 1) if max_pts > 0 else None

    veto = bool(live_info["cancel_veto"])
    if veto and score is not None:
        score = min(score, 45.0)
    # 资金量极小（< 1,000 万）且已开出竞价额时封顶 68 分，防止僵尸小票混进高分榜
    if effective_amt is not None and effective_amt < 1e7 and score is not None:
        score = min(score, 68.0)

    threshold = auction_threshold(march)
    qualified = bool(
        score is not None
        and score >= threshold
        and not is_one_word
        and not veto
        and not st
        and (effective_amt is None or effective_amt >= 1e7)
    )

    return {
        "code": code,
        "name": name,
        "market": market_of(code),
        "st": st,
        "prev_kind": prev_kind,
        "prev_boards": prev_boards,
        "prev_board_label": prev_board_label,
        "prev_reason": prev_reason,
        "price": live_price if (live_price and live_price > 0) else effective_open,
        "open": effective_open,
        "open_pct": round(open_pct, 2) if open_pct is not None else None,
        "pct": round(current_pct, 2) if current_pct is not None else None,
        "auction_amount": effective_amt,
        "prev_amount": prev_amount,
        "vol_ratio": round(vol_ratio, 2) if vol_ratio is not None else None,
        "auction_turnover": round(auction_turnover, 2) if auction_turnover is not None else None,
        "unmatched_net": live_info["unmatched_net"],
        "unmatched_imbalance": round(live_info["unmatched_imbalance"] * 100.0, 1) if live_info["unmatched_imbalance"] is not None else None,
        "is_one_word": is_one_word,
        "veto": veto,
        "score": score,
        "threshold": threshold,
        "qualified": qualified,
        "live_captured": live_info["has_live"],
        "industry": industry,
        "board_id": board_id,
        "float_mv": float_mv,
        "prev_ct": prev_ct,
        "prev_turnover": prev_turnover,
        "theme_group": theme_group,
        "theme_board_id": theme_board_id,
        "role": None,
        "role_reason": "",
        "tags": tags[:4],
        "breakdown": breakdown,
    }


OTHER_AUCTION_GROUP = "其他（独立逻辑）"
ROLE_ORDER = {"龙头": 0, "中军": 1, "前排": 2}


def _brief_member(row: dict) -> dict:
    return {
        "code": row["code"],
        "name": row["name"],
        "prev_board_label": row.get("prev_board_label") or "",
        "score": row.get("score"),
        "open_pct": row.get("open_pct"),
        "pct": row.get("pct"),
        "role_reason": row.get("role_reason") or "",
    }


def annotate_auction_roles(items: list[dict]) -> list[dict]:
    """在每个相似概念共振组内，按硬量化口径标注「龙头 / 中军 / 前排」并返回题材汇总。

    - 龙头（最多 2 只）：组内昨日涨停且存在高度股（连板≥2 或几天几板≥2）时的最高高度标杆；全首板组不强造假龙头。
    - 中军（最多 2 只）：流通市值 ≥ 120 亿（优先 ≥ 150 亿）+ 昨成交额 ≥ 12 亿或竞价额 ≥ 4000 万 + 昨换手 < 32%（防高换手情绪妖股错标中军）。
    - 前排（最多 3 只）：非一字、未否决的剩余同组标的中，竞价表现靠前（竞价分 ≥ 70 或高开 ≥ 1% 或弱转强红开）的先锋梯队。
    """
    grouped: dict[str, list[dict]] = {}
    board_ids: dict[str, str] = {}
    for row in items:
        row["role"] = None
        row["role_reason"] = ""
        name = str(row.get("theme_group") or "").strip() or OTHER_AUCTION_GROUP
        row["theme_group"] = name
        grouped.setdefault(name, []).append(row)
        if row.get("theme_board_id") and name not in board_ids:
            board_ids[name] = str(row["theme_board_id"])

    summary_groups: list[dict] = []
    for name, members in grouped.items():
        leaders: list[dict] = []
        core_army: list[dict] = []
        frontline: list[dict] = []

        if name != OTHER_AUCTION_GROUP and len(members) >= 2:
            assigned: set[str] = set()

            # 1) 龙头：组内昨日涨停且具备高度（连板 >= 2 或 几天几板 ct >= 2）的最高标杆
            zt_high = [
                r for r in members
                if r.get("prev_kind") == "zt"
                and not r.get("veto")
                and (int(r.get("prev_boards") or 0) >= 2 or int(r.get("prev_ct") or 0) >= 2)
            ]
            if zt_high:
                best_key = max((int(r.get("prev_boards") or 0), int(r.get("prev_ct") or 0)) for r in zt_high)
                top_leaders = [
                    r for r in zt_high
                    if (int(r.get("prev_boards") or 0), int(r.get("prev_ct") or 0)) == best_key
                ]
                top_leaders.sort(
                    key=lambda r: (
                        -(r.get("score") if r.get("score") is not None else -1.0),
                        -(r.get("auction_amount") or 0.0),
                    )
                )
                for r in top_leaders[:2]:
                    r["role"] = "龙头"
                    r["role_reason"] = f"组内最高高度（{r.get('prev_board_label') or f'{best_key[0]}连板'}）"
                    assigned.add(r["code"])
                    leaders.append(_brief_member(r))

            # 2) 中军：大流通市值（≥120亿，优先≥150亿）+ 大成交容量 + 换手克制（<32%，防高换手妖股错标）
            army_pool = []
            for r in members:
                if r["code"] in assigned or r.get("veto"):
                    continue
                mv = r.get("float_mv")
                prev_amt = r.get("prev_amount") or 0.0
                auc_amt = r.get("auction_amount") or 0.0
                prev_turn = r.get("prev_turnover")
                if mv is None or mv < 120e8:
                    continue
                if prev_amt < 12e8 and auc_amt < 4e7:
                    continue
                if prev_turn is not None and prev_turn >= 32.0:
                    continue
                army_pool.append(r)
            army_pool.sort(
                key=lambda r: (
                    1 if (r.get("float_mv") or 0.0) >= 150e8 else 0,
                    r.get("prev_amount") or 0.0,
                    r.get("float_mv") or 0.0,
                ),
                reverse=True,
            )
            for r in army_pool[:2]:
                mv_yi = (r.get("float_mv") or 0.0) / 1e8
                amt_yi = (r.get("prev_amount") or 0.0) / 1e8
                auc_wan = (r.get("auction_amount") or 0.0) / 1e4
                r["role"] = "中军"
                if (r.get("prev_amount") or 0.0) >= 12e8:
                    r["role_reason"] = f"流通 {mv_yi:.0f}亿 · 昨成交 {amt_yi:.1f}亿"
                else:
                    r["role_reason"] = f"流通 {mv_yi:.0f}亿 · 竞价 {auc_wan:.0f}万"
                assigned.add(r["code"])
                core_army.append(_brief_member(r))

            # 3) 前排：剩余未否决、非一字的同题材竞价先锋（最多 3 只，须至少 65 分防止低分弱股凑数）
            front_pool = []
            for r in members:
                if r["code"] in assigned or r.get("veto") or r.get("is_one_word"):
                    continue
                sc = r.get("score")
                op = r.get("open_pct")
                if sc is None or sc < 65.0:
                    continue
                is_20cm = str(r.get("code") or "").startswith(("30", "68"))
                strong_enough = (
                    sc >= 70.0
                    or (op is not None and op >= 1.0)
                    or (r.get("prev_kind") == "zb" and op is not None and op >= 0.0)
                    or (is_20cm and op is not None and op >= 0.5)
                )
                if strong_enough:
                    front_pool.append(r)
            front_pool.sort(
                key=lambda r: (
                    1 if r.get("qualified") else 0,
                    r.get("score") if r.get("score") is not None else -1.0,
                    r.get("auction_amount") or 0.0,
                ),
                reverse=True,
            )
            for r in front_pool[:3]:
                sc_text = f"{r['score']:.1f}分" if r.get("score") is not None else "高开先锋"
                op_text = f"{r['open_pct']:+.2f}%" if r.get("open_pct") is not None else ""
                r["role"] = "前排"
                r["role_reason"] = f"同题材竞价前排（{sc_text}{f' · {op_text}' if op_text else ''}）"
                assigned.add(r["code"])
                frontline.append(_brief_member(r))

        scores = [r["score"] for r in members if r.get("score") is not None]
        avg_score = round(sum(scores) / len(scores), 1) if scores else None
        ordered_members = sorted(
            members,
            key=lambda r: (
                1 if (r.get("is_one_word") or r.get("veto")) else 0,
                ROLE_ORDER.get(str(r.get("role") or ""), 9),
                -(r.get("score") if r.get("score") is not None else -1.0),
                -(r.get("auction_amount") or 0.0),
            ),
        )
        summary_groups.append({
            "name": name,
            "board_id": board_ids.get(name, ""),
            "count": len(members),
            "qualified_count": sum(1 for r in members if r.get("qualified")),
            "avg_score": avg_score,
            "leaders": leaders,
            "core_army": core_army,
            "frontline": frontline,
            "codes": [r["code"] for r in ordered_members],
        })

    summary_groups.sort(
        key=lambda g: (
            1 if g["name"] == OTHER_AUCTION_GROUP else 0,
            -g["count"],
            -g["qualified_count"],
            -(g["avg_score"] if g["avg_score"] is not None else -1.0),
            g["name"],
        )
    )
    return summary_groups
