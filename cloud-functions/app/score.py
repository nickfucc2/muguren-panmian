"""牧股人适配度 sy-adapt-2。

短线/打板适应度，0–100。只使用调用方真实传入的字段。
基础维度（相对强度 32 + 流动性 28 + 日内承接 10 = 70）按实际拿到的数据折算为 0–85 基础分；
某一基础子项缺失时不记 0 分也不进入基础分母。
情绪三项（今日连板、板块领涨、封单强度）改为纯粹加法加分（+0 ~ +15），不进入动态分母，
彻底消除「未涨停股反超真首板涨停股」的分母倒挂。
风险扣分在「基础分 + 情绪加分」之后减去，最后限制在 0 到 100。
"""

from dataclasses import dataclass

VERSION = "sy-adapt-2"
BASE_TOTAL_MAX = 70
BONUS_MAX = 15
TOTAL_MAX = BASE_TOTAL_MAX

SECTIONS = [
    {
        "title": "怎么合成（sy-adapt-2）",
        "body": (
            "适配度是牧股人自己的短线适应度，不是任何外部终端的评分。"
            "基础维度（相对强度 32、流动性 28、日内承接 10，合计 70）按实际拿到的基础子项得分之和除以基础满分之和，折算为 0–85 基础分；"
            "情绪三项（今日连板、板块领涨、封单强度）改为纯粹加法加分（最高 +15），不进入基础分母，避免未涨停股反超真首板涨停股。"
            "最后减去能够判定的风险扣分，并把结果限制在 0 到 100。"
            "界面上的「依据」是这次用上的基础满分占 70 的比例，用来提示基础数据覆盖度。"
        ),
    },
    {
        "title": "相对强度 · 基础满分 32",
        "body": (
            "相对行业超额，满分 24。需要个股涨幅和板块涨幅，并按主板(1.0)、创业/科创 20cm(1.5)、北交所 30cm(1.8)、ST(0.5) 涨跌幅刻度归一化。"
            "归一化超额 = (个股涨幅 − 板块涨幅) / 刻度系数。"
            "−2 为 0 分，0 为 6 分，+6 及以上为 24 分，中间按 (超额 + 2) / 8 × 24 线性计算，超出截断。"
            "相对涨速，满分 8。需要个股近分钟涨速和板块涨速；差值 −0.4 为 0 分，+1.6 及以上为 8 分。"
            "涨速只在连续竞价里根据相邻快照计算，收盘后这项缺失。"
            "没有板块涨幅时，不拿个股绝对涨幅充数。"
        ),
    },
    {
        "title": "流动性 · 基础满分 28",
        "body": (
            "换手率，满分 12：低于 0.3% 为 0，0.3%–1% 为 3，1%–3% 为 6，3%–8% 为 10（成交额≥15 亿的大票中军给 11），"
            "8%–18% 为 12，18%–30% 为 8，30% 及以上为 4。若已封死涨停且当日未炸板，低换手代表惜售，换手 < 8% 直接给满分 12。"
            "量比，满分 8：低于 0.6 为 1，0.6–1 为 3，1–1.5 为 5，1.5–3 为 8，3–6 为 6，6 及以上为 4；封死无炸板缩量涨停同样给满分 8。"
            "成交额，满分 8：低于 2 千万为 0，2 千万–8 千万为 2，8 千万–3 亿为 5，3 亿及以上统一为 8（不再压低 50 亿+ 容量中军）。"
            "三项互不补位，缺哪项就去掉哪项。"
        ),
    },
    {
        "title": "日内承接 · 基础满分 10",
        "body": (
            "需要当日最高价、最低价与最新价。日内振幅 ≥ 1.5% 时，按收盘位置 (最新价 − 最低价) / (最高价 − 最低价) × 10 计算，"
            "收在日内最高点附近（光头强承接）拿满分，冲高回落到低位接近 0 分。"
            "振幅小于 1.5% 时：已涨停一字板记 10 分，其余横盘记中性 5 分。"
        ),
    },
    {
        "title": "情绪加分 · 额外 +0 ~ +15（不进分母）",
        "body": (
            "今日连板：仅当今日涨停池给出连板数时加分，1 板 +5，2 板 +8，3 板及以上 +10。"
            "公开涨停池的日期参数核验后仍返回最近交易日，做不到可靠的 20 日涨停次数统计，所以不编造 20 日指标。"
            "板块领涨：当前板块领涨股 +3。"
            "封单强度：仅在已涨停且有封单额与流通市值时加分，封单/流通市值低于 0.5% 为 +0.5，0.5%–2% 为 +1.5，2% 及以上为 +2。"
            "情绪加分合计封顶 +15。"
        ),
    },
    {
        "title": "风险扣分",
        "body": (
            "扣分从「基础分 + 情绪加分」里减，且只有在至少一项基础子项成立时才减。一项基础数据都没有时，分数为「—」。"
            "名称含 ST 或 *ST：−16。"
            "归一化大跌（涨幅 / 刻度系数 ≤ −7%）：−12；否则 ≤ −4%：−6。"
            "板块涨幅 > 1% 且个股涨幅 < −0.5%：−8；否则板块涨幅 > 0.8% 且个股涨幅为负：−4。"
            "当日炸板次数 ≥ 1：−6。"
            "成交额低于 2 千万：−5。"
            "长上影冲高回落（未涨停且归一化上影线 = (最高价 − 最新价) / 昨收 / 刻度系数 ≥ 5%）：−8；≥ 3.5%：−4。"
            "以上各项可以叠加，最后不低于 0。"
        ),
    },
    {
        "title": "缺数与回测边界",
        "body": (
            "基础字段缺失就丢掉对应基础子项，基础分母跟着缩小，不把缺失写成 0 分，也不用行业中位数或昨日数据填洞。"
            "全市场和未选板块的自选按各股所属申万一级比较；点进申万二级或概念后，按当前板块比较。"
            "2026-06~12 共 249 股、129 交易日（29,609 样本）对照回测显示：sy-adapt-2 将同板块涨停倒挂率由 17.3% 降至 5.1%，"
            "行业超额 exIC 由负翻正；但适配度本质仍是盘中强势度排序器，需配合全A「进军」节奏与强势板块门控使用，不可脱离环境裸追未涨停高分股。"
        ),
    },
]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _is_st(name: str | None) -> bool:
    if not name:
        return False
    return "ST" in "".join(name.split()).upper()


def _market_scale(code: str | None, is_st: bool) -> float:
    if is_st:
        return 0.5
    text = str(code or "").strip()
    if text.lower().startswith(("sh", "sz", "bj")):
        text = text[2:]
    if not text:
        return 1.0
    if text.startswith(("43", "83", "87", "82", "920")) or (len(text) == 6 and text[:1] in {"4", "8"}):
        return 1.8
    if text.startswith(("300", "301", "688", "689")):
        return 1.5
    return 1.0


def _turnover_points(value: float, *, amount: float | None = None, clean_limit_up: bool = False) -> int:
    if clean_limit_up and value < 8:
        return 12
    if value < 0.3:
        return 0
    if value < 1:
        return 3
    if value < 3:
        return 6
    if value < 8:
        if amount is not None and amount >= 1.5e9:
            return 11
        return 10
    if value < 18:
        return 12
    if value < 30:
        return 8
    return 4


def _volume_ratio_points(value: float, *, clean_limit_up: bool = False) -> int:
    if clean_limit_up and value < 1.5:
        return 8
    if value < 0.6:
        return 1
    if value < 1:
        return 3
    if value < 1.5:
        return 5
    if value < 3:
        return 8
    if value < 6:
        return 6
    return 4


def _amount_points(value: float) -> int:
    if value < 2e7:
        return 0
    if value < 8e7:
        return 2
    if value < 3e8:
        return 5
    return 8


def _board_bonus(boards: int) -> float:
    if boards <= 1:
        return 5.0
    if boards == 2:
        return 8.0
    return 10.0


def _seal_bonus(ratio: float) -> float:
    if ratio < 0.005:
        return 0.5
    if ratio < 0.02:
        return 1.5
    return 2.0


@dataclass
class AdaptInput:
    name: str | None = None
    code: str | None = None
    pct: float | None = None
    industry_pct: float | None = None
    speed: float | None = None
    industry_speed: float | None = None
    turnover: float | None = None
    volume_ratio: float | None = None
    amount: float | None = None
    amplitude: float | None = None
    high: float | None = None
    low: float | None = None
    price: float | None = None
    prev_close: float | None = None
    consecutive_boards: int | None = None
    is_leader: bool | None = None
    seal_amount: float | None = None
    float_mv: float | None = None
    at_limit_up: bool | None = None
    broken_times: int | None = None
    industry_note: str | None = None


def compute_adapt(data: AdaptInput) -> dict:
    st = _is_st(data.name)
    scale = _market_scale(data.code, st)
    clean_limit_up = bool(data.at_limit_up is True and (data.broken_times or 0) == 0)

    base_parts: list[dict] = []
    bonus_parts: list[dict] = []
    missing: list[str] = []

    if data.pct is not None and data.industry_pct is not None:
        raw_excess = data.pct - data.industry_pct
        excess = raw_excess / scale
        earned = _clamp((excess + 2) / 8 * 24, 0, 24)
        note = f"个股 {data.pct:+.2f}% ，板块 {data.industry_pct:+.2f}%"
        if scale != 1.0:
            note = f"{note}（刻度 {scale:g}x）"
        if data.industry_note:
            note = f"{note}（{data.industry_note}）"
        base_parts.append({"id": "excess", "group": "strength", "label": "相对行业", "earned": round(earned, 2), "max": 24, "note": note})
    else:
        missing.append("相对行业")

    if data.speed is not None and data.industry_speed is not None:
        delta = data.speed - data.industry_speed
        earned = _clamp((delta + 0.4) / 2 * 8, 0, 8)
        base_parts.append({
            "id": "speed",
            "group": "strength",
            "label": "相对涨速",
            "earned": round(earned, 2),
            "max": 8,
            "note": f"个股 {data.speed:+.2f} ，板块 {data.industry_speed:+.2f}",
        })
    else:
        missing.append("相对涨速")

    if data.turnover is not None:
        t_pts = _turnover_points(data.turnover, amount=data.amount, clean_limit_up=clean_limit_up)
        t_note = f"{data.turnover:.2f}%"
        if clean_limit_up and data.turnover < 8:
            t_note = f"{t_note}（缩量封板不扣分）"
        base_parts.append({
            "id": "turnover",
            "group": "liquidity",
            "label": "换手率",
            "earned": t_pts,
            "max": 12,
            "note": t_note,
        })
    else:
        missing.append("换手率")

    if data.volume_ratio is not None:
        v_pts = _volume_ratio_points(data.volume_ratio, clean_limit_up=clean_limit_up)
        v_note = f"{data.volume_ratio:.2f}"
        if clean_limit_up and data.volume_ratio < 1.5:
            v_note = f"{v_note}（缩量封板不扣分）"
        base_parts.append({
            "id": "volume_ratio",
            "group": "liquidity",
            "label": "量比",
            "earned": v_pts,
            "max": 8,
            "note": v_note,
        })
    else:
        missing.append("量比")

    if data.amount is not None:
        base_parts.append({
            "id": "amount",
            "group": "liquidity",
            "label": "成交额",
            "earned": _amount_points(data.amount),
            "max": 8,
            "note": f"{data.amount / 1e8:.2f} 亿" if data.amount >= 1e8 else f"{data.amount / 1e4:.0f} 万",
        })
    else:
        missing.append("成交额")

    if data.high is not None and data.low is not None and data.price is not None:
        ref = data.prev_close if (data.prev_close is not None and data.prev_close > 0) else data.low
        span = data.high - data.low
        if ref and ref > 0 and span > 0 and (span / ref) >= 0.015:
            cpos = _clamp((data.price - data.low) / span, 0.0, 1.0)
            c_pts = round(cpos * 10.0, 2)
            c_note = f"日内位置 {cpos * 100:.0f}%"
        elif data.at_limit_up is True:
            c_pts = 10.0
            c_note = "一字封板最高位"
        else:
            c_pts = 5.0
            c_note = "窄幅波动中性"
        base_parts.append({
            "id": "close_pos",
            "group": "form",
            "label": "日内承接",
            "earned": c_pts,
            "max": 10,
            "note": c_note,
        })
    else:
        missing.append("日内承接")

    # 情绪加分项：纯粹加法加分，不进入基础分母。
    if data.consecutive_boards is not None and data.consecutive_boards > 0:
        bonus_parts.append({
            "id": "boards",
            "group": "emotion",
            "label": "今日连板",
            "earned": _board_bonus(data.consecutive_boards),
            "max": 10,
            "note": f"{data.consecutive_boards} 连板",
        })

    if data.is_leader is True:
        bonus_parts.append({
            "id": "leader",
            "group": "emotion",
            "label": "板块领涨",
            "earned": 3.0,
            "max": 3,
            "note": "是领涨股",
        })

    seal_ready = (
        data.at_limit_up is True
        and data.seal_amount is not None
        and data.float_mv is not None
        and data.float_mv > 0
    )
    if seal_ready:
        ratio = data.seal_amount / data.float_mv
        bonus_parts.append({
            "id": "seal",
            "group": "emotion",
            "label": "封单强度",
            "earned": _seal_bonus(ratio),
            "max": 2,
            "note": f"封单占流通市值 {ratio * 100:.2f}%",
        })

    penalties: list[dict] = []
    if st:
        penalties.append({"id": "st", "label": "ST", "points": 16, "note": "名称含 ST"})
    if data.pct is not None:
        scaled_pct = data.pct / scale
        if scaled_pct <= -7:
            penalties.append({"id": "dump", "label": "大跌", "points": 12, "note": f"涨幅 {data.pct:+.2f}%"})
        elif scaled_pct <= -4:
            penalties.append({"id": "dump", "label": "大跌", "points": 6, "note": f"涨幅 {data.pct:+.2f}%"})
    if data.pct is not None and data.industry_pct is not None:
        if data.pct < -0.5 and data.industry_pct > 1:
            penalties.append({"id": "diverge", "label": "逆板块下跌", "points": 8, "note": "板块在涨，个股明显下跌"})
        elif data.pct < 0 and data.industry_pct > 0.8:
            penalties.append({"id": "diverge", "label": "逆板块走弱", "points": 4, "note": "板块上涨时个股收负"})
    if data.broken_times is not None and data.broken_times > 0:
        penalties.append({"id": "broken", "label": "炸板", "points": 6, "note": f"开板 {data.broken_times} 次"})
    if data.amount is not None and data.amount < 2e7:
        penalties.append({"id": "thin", "label": "成交过小", "points": 5, "note": "成交额低于 2 千万"})

    if (
        data.high is not None
        and data.price is not None
        and data.prev_close is not None
        and data.prev_close > 0
    ):
        if data.at_limit_up is not True:
            raw_upper = (data.high - data.price) / data.prev_close * 100.0
            scaled_upper = raw_upper / scale
            if scaled_upper >= 5.0:
                penalties.append({"id": "whip", "label": "冲高回落", "points": 8, "note": f"上影回落 {raw_upper:.1f}%"})
            elif scaled_upper >= 3.5:
                penalties.append({"id": "whip", "label": "冲高回落", "points": 4, "note": f"上影回落 {raw_upper:.1f}%"})
    elif data.amplitude is not None and data.pct is not None:
        if data.amplitude >= 12 * scale and data.pct < 3 * scale:
            penalties.append({"id": "whip", "label": "冲高回落", "points": 6, "note": f"振幅 {data.amplitude:.1f}%"})

    base_possible = sum(part["max"] for part in base_parts)
    base_earned = sum(part["earned"] for part in base_parts)
    if base_possible <= 0:
        return {
            "score": None,
            "coverage": 0,
            "parts": [],
            "groups": [],
            "penalties": [],
            "missing": missing,
            "version": VERSION,
        }

    base_raw = base_earned / base_possible * 85.0
    bonus = min(sum(part["earned"] for part in bonus_parts), float(BONUS_MAX))
    penalty = sum(item["points"] for item in penalties)
    score = round(_clamp(base_raw + bonus - penalty, 0.0, 100.0), 1)

    parts = base_parts + bonus_parts
    groups = []
    for gid, label in (
        ("strength", "相对强度"),
        ("liquidity", "流动性"),
        ("form", "日内承接"),
    ):
        subset = [part for part in base_parts if part["group"] == gid]
        if not subset:
            continue
        groups.append({
            "id": gid,
            "label": label,
            "earned": round(sum(part["earned"] for part in subset), 2),
            "max": sum(part["max"] for part in subset),
        })
    if bonus_parts:
        groups.append({
            "id": "emotion",
            "label": "情绪加分",
            "earned": round(bonus, 2),
            "max": BONUS_MAX,
        })

    return {
        "score": score,
        "coverage": round(min(base_possible / BASE_TOTAL_MAX, 1.0), 2),
        "parts": parts,
        "groups": groups,
        "penalties": penalties,
        "missing": missing,
        "version": VERSION,
    }


def spec_payload() -> dict:
    return {
        "version": VERSION,
        "total_max": TOTAL_MAX,
        "bonus_max": BONUS_MAX,
        "sections": SECTIONS,
    }
