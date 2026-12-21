"""牧股人适配度 sy-adapt-1。

短线/打板适应度，0–100。只使用调用方真实传入的字段。
某一子项没有输入时，该子项不记 0 分，也不进入分母。
至少要有一项正向子项才给出分数；不为缺失数据假设中性底分。
风险扣分在换算成百分之后减去，最后限制在 0 到 100。
"""

from dataclasses import dataclass

VERSION = "sy-adapt-1"
TOTAL_MAX = 84

SECTIONS = [
    {
        "title": "怎么合成",
        "body": (
            "适配度是牧股人自己的短线适应度，不是任何外部终端的评分。"
            "把这次真正拿到的子项得分相加，除以这些子项的满分之和，再乘以 100。"
            "然后减去能够判定的风险扣分，并把结果限制在 0 到 100。"
            "子项满分合计 84：相对强度 32、流动性 28、情绪 24。"
            "界面上的「依据」是这次用上的满分占 84 的比例，用来提示分数覆盖了多少信息。"
        ),
    },
    {
        "title": "相对强度 · 满分 32",
        "body": (
            "相对行业超额，满分 24。需要个股涨幅和板块涨幅。"
            "超额 = 个股涨幅 − 板块涨幅，单位是百分点。"
            "超额 −2 为 0 分，0 为 6 分，+6 及以上为 24 分，中间按 (超额 + 2) / 8 × 24 线性计算，超出部分截断。"
            "相对涨速，满分 8。需要个股近分钟涨速和板块涨速。"
            "差值 −0.4 为 0 分，+1.6 及以上为 8 分，按 (差值 + 0.4) / 2 × 8 计算。"
            "涨速只在连续竞价里根据相邻快照计算，收盘后这项缺失。"
            "没有板块涨幅时，不拿个股绝对涨幅充数。"
        ),
    },
    {
        "title": "流动性 · 满分 28",
        "body": (
            "换手率，满分 12：低于 0.3% 为 0，0.3%–1% 为 3，1%–3% 为 6，3%–8% 为 10，"
            "8%–18% 为 12，18%–30% 为 8，30% 及以上为 4。"
            "量比，满分 8：低于 0.6 为 1，0.6–1 为 3，1–1.5 为 5，1.5–3 为 8，3–6 为 6，6 及以上为 4。"
            "成交额，满分 8：低于 2 千万为 0，2 千万–8 千万为 2，8 千万–3 亿为 5，"
            "3 亿–15 亿为 8，15 亿–50 亿为 7，50 亿及以上为 6。"
            "三项互不补位，缺哪项就去掉哪项。"
        ),
    },
    {
        "title": "情绪 · 满分 24",
        "body": (
            "今日连板，满分 12。只有涨停池给出连板数才计：1 板 5 分，2 板 8 分，3 板及以上 12 分。"
            "不在今日涨停池里就当这项缺失，不用 0 代替，也不推断 20 日涨停次数。"
            "公开涨停池的日期参数在核验时返回的仍是最近交易日，做不到可靠的 20 日统计，所以不做这项。"
            "板块领涨，满分 6：是领涨股记 6 分，不是记 0 分；不知道领涨股是谁就不计。"
            "封单强度，满分 6。仅在已经涨停、且同时有封单额和流通市值时计算。"
            "封单 / 流通市值低于 0.5% 为 1 分，0.5%–2% 为 3 分，2%–5% 为 5 分，5% 及以上为 6 分。"
        ),
    },
    {
        "title": "风险扣分",
        "body": (
            "扣分从百分制结果里减，且只有在至少一项正向子项成立时才减。一项正向数据都没有时，分数为「—」。"
            "名称含 ST 或 *ST：−16。"
            "涨幅 ≤ −7%：−12；否则涨幅 ≤ −4%：−6。"
            "板块涨幅 > 1% 且个股涨幅 < −0.5%：−8；否则板块涨幅 > 0.8% 且个股涨幅为负：−4。"
            "当日炸板次数 ≥ 1：−6。"
            "成交额低于 2 千万：−5。"
            "振幅 ≥ 12% 且涨幅 < 3%：−6。"
            "以上各项可以叠加，最后不低于 0。"
        ),
    },
    {
        "title": "缺数怎么处理",
        "body": (
            "字段缺失就丢掉对应子项，分母也跟着变小，不把缺失写成 0 分，也不用行业中位数或昨日数据填洞。"
            "全市场和未选板块的自选按各股所属申万一级比较；对不上行业时没有板块涨幅，相对强度不计。"
            "点进二级、三级或概念后，按当前板块比较，同一只股票的分数可能和全市场不同。"
            "鼠标放在分数上可以看见这次用了哪些子项、扣了什么、缺了什么。"
        ),
    },
    {
        "title": "历史子集回测（非正式）",
        "body": (
            "用公开日线重建过一版可历史化子集（相对行业、换手、量比近似、成交额、风险扣分；"
            "不含涨速/连板/封单/领涨/炸板）。约 230 只股票、近 80 个交易日："
            "次日上涨成功率与全样本接近，日均 Rank IC 接近 0；最高分位略好，但中间不单调。"
            "结论：适合盘中初筛排序，不适合当作次日上涨预测。完整报告见 backend/backtests/sy-adapt-1-hist.md。"
        ),
    },
]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _turnover_points(value: float) -> int:
    if value < 0.3:
        return 0
    if value < 1:
        return 3
    if value < 3:
        return 6
    if value < 8:
        return 10
    if value < 18:
        return 12
    if value < 30:
        return 8
    return 4


def _volume_ratio_points(value: float) -> int:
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
    if value < 1.5e9:
        return 8
    if value < 5e9:
        return 7
    return 6


def _board_points(boards: int) -> int:
    if boards <= 1:
        return 5
    if boards == 2:
        return 8
    return 12


def _seal_points(ratio: float) -> int:
    if ratio < 0.005:
        return 1
    if ratio < 0.02:
        return 3
    if ratio < 0.05:
        return 5
    return 6


@dataclass
class AdaptInput:
    name: str | None = None
    pct: float | None = None
    industry_pct: float | None = None
    speed: float | None = None
    industry_speed: float | None = None
    turnover: float | None = None
    volume_ratio: float | None = None
    amount: float | None = None
    amplitude: float | None = None
    consecutive_boards: int | None = None
    is_leader: bool | None = None
    seal_amount: float | None = None
    float_mv: float | None = None
    at_limit_up: bool | None = None
    broken_times: int | None = None
    industry_note: str | None = None


def _is_st(name: str | None) -> bool:
    if not name:
        return False
    return "ST" in "".join(name.split()).upper()


def compute_adapt(data: AdaptInput) -> dict:
    parts: list[dict] = []
    missing: list[str] = []

    if data.pct is not None and data.industry_pct is not None:
        excess = data.pct - data.industry_pct
        earned = _clamp((excess + 2) / 8 * 24, 0, 24)
        note = f"个股 {data.pct:+.2f}% ，板块 {data.industry_pct:+.2f}%"
        if data.industry_note:
            note = f"{note}（{data.industry_note}）"
        parts.append({"id": "excess", "group": "strength", "label": "相对行业", "earned": round(earned, 2), "max": 24, "note": note})
    else:
        missing.append("相对行业")

    if data.speed is not None and data.industry_speed is not None:
        delta = data.speed - data.industry_speed
        earned = _clamp((delta + 0.4) / 2 * 8, 0, 8)
        parts.append({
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
        parts.append({
            "id": "turnover",
            "group": "liquidity",
            "label": "换手率",
            "earned": _turnover_points(data.turnover),
            "max": 12,
            "note": f"{data.turnover:.2f}%",
        })
    else:
        missing.append("换手率")

    if data.volume_ratio is not None:
        parts.append({
            "id": "volume_ratio",
            "group": "liquidity",
            "label": "量比",
            "earned": _volume_ratio_points(data.volume_ratio),
            "max": 8,
            "note": f"{data.volume_ratio:.2f}",
        })
    else:
        missing.append("量比")

    if data.amount is not None:
        parts.append({
            "id": "amount",
            "group": "liquidity",
            "label": "成交额",
            "earned": _amount_points(data.amount),
            "max": 8,
            "note": f"{data.amount / 1e8:.2f} 亿" if data.amount >= 1e8 else f"{data.amount / 1e4:.0f} 万",
        })
    else:
        missing.append("成交额")

    if data.consecutive_boards is not None and data.consecutive_boards > 0:
        parts.append({
            "id": "boards",
            "group": "emotion",
            "label": "今日连板",
            "earned": _board_points(data.consecutive_boards),
            "max": 12,
            "note": f"{data.consecutive_boards} 连板",
        })
    else:
        missing.append("今日连板")

    if data.is_leader is not None:
        parts.append({
            "id": "leader",
            "group": "emotion",
            "label": "板块领涨",
            "earned": 6 if data.is_leader else 0,
            "max": 6,
            "note": "是领涨股" if data.is_leader else "不是领涨股",
        })
    else:
        missing.append("板块领涨")

    seal_ready = (
        data.at_limit_up is True
        and data.seal_amount is not None
        and data.float_mv is not None
        and data.float_mv > 0
    )
    if seal_ready:
        ratio = data.seal_amount / data.float_mv
        parts.append({
            "id": "seal",
            "group": "emotion",
            "label": "封单强度",
            "earned": _seal_points(ratio),
            "max": 6,
            "note": f"封单占流通市值 {ratio * 100:.2f}%",
        })
    else:
        missing.append("封单强度")

    penalties: list[dict] = []
    if _is_st(data.name):
        penalties.append({"id": "st", "label": "ST", "points": 16, "note": "名称含 ST"})
    if data.pct is not None:
        if data.pct <= -7:
            penalties.append({"id": "dump", "label": "大跌", "points": 12, "note": f"涨幅 {data.pct:+.2f}%"})
        elif data.pct <= -4:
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
    if data.amplitude is not None and data.pct is not None and data.amplitude >= 12 and data.pct < 3:
        penalties.append({"id": "whip", "label": "冲高回落", "points": 6, "note": f"振幅 {data.amplitude:.1f}%"})

    possible = sum(part["max"] for part in parts)
    earned = sum(part["earned"] for part in parts)
    if possible <= 0:
        return {
            "score": None,
            "coverage": 0,
            "parts": [],
            "groups": [],
            "penalties": [],
            "missing": missing,
            "version": VERSION,
        }

    raw = earned / possible * 100
    penalty = sum(item["points"] for item in penalties)
    score = round(_clamp(raw - penalty, 0, 100), 1)
    groups = []
    for gid, label in (("strength", "相对强度"), ("liquidity", "流动性"), ("emotion", "情绪")):
        subset = [part for part in parts if part["group"] == gid]
        if not subset:
            continue
        groups.append({
            "id": gid,
            "label": label,
            "earned": round(sum(part["earned"] for part in subset), 2),
            "max": sum(part["max"] for part in subset),
        })
    return {
        "score": score,
        "coverage": round(possible / TOTAL_MAX, 2),
        "parts": parts,
        "groups": groups,
        "penalties": penalties,
        "missing": missing,
        "version": VERSION,
    }


def spec_payload() -> dict:
    return {"version": VERSION, "total_max": TOTAL_MAX, "sections": SECTIONS}
