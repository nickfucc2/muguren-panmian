"""盘后复盘文案：数据 → 归纳 → 可验证观察。

公开资料里好复盘不是行情播报，而是固定顺序回答环境、结构、明天看什么。
这里只用本页已有字段，不编新闻催化，也不编盘中分钟节奏。
情绪阶段是启发式规则，文中会标明。
"""

from __future__ import annotations


def _fmt_pct(value: float | None, digits: int = 2) -> str | None:
    if value is None:
        return None
    return f"{value:+.{digits}f}%"


def _fmt_rate(value: float | None, digits: int = 1) -> str | None:
    if value is None:
        return None
    return f"{value:.{digits}f}%"


def infer_mood(
    *,
    up_ratio: float | None,
    zt: int | None,
    dt: int | None,
    broken_rate: float | None,
    promotion_rate: float | None,
    max_boards: int | None,
) -> dict:
    """用公开阈值做情绪阶段启发式，不是官方标签。"""
    hits: list[tuple[str, int, list[str]]] = []

    def add(name: str, score: int, reasons: list[str]):
        if score > 0:
            hits.append((name, score, reasons))

    # 冰点
    ice = 0
    ice_why = []
    if zt is not None and zt <= 40:
        ice += 1
        ice_why.append(f"涨停 {zt} 家偏少")
    if dt is not None and zt is not None and dt >= max(12, zt // 2):
        ice += 1
        ice_why.append(f"跌停 {dt} 家相对不少")
    if broken_rate is not None and broken_rate >= 40:
        ice += 1
        ice_why.append(f"炸板率 {_fmt_rate(broken_rate)}")
    if up_ratio is not None and up_ratio < 30:
        ice += 1
        ice_why.append(f"上涨占比 {_fmt_rate(up_ratio)}")
    if ice >= 3:
        add("冰点", ice, ice_why)

    # 退潮
    ebb = 0
    ebb_why = []
    if broken_rate is not None and broken_rate >= 35:
        ebb += 1
        ebb_why.append(f"炸板率 {_fmt_rate(broken_rate)}")
    if up_ratio is not None and up_ratio < 35:
        ebb += 1
        ebb_why.append(f"上涨占比 {_fmt_rate(up_ratio)}")
    if promotion_rate is not None and promotion_rate < 15:
        ebb += 1
        ebb_why.append(f"晋级率 {_fmt_rate(promotion_rate)}")
    if zt is not None and zt < 70:
        ebb += 1
        ebb_why.append(f"涨停 {zt} 家")
    if ebb >= 3:
        add("退潮", ebb, ebb_why)

    # 分歧
    split = 0
    split_why = []
    if broken_rate is not None and broken_rate >= 30:
        split += 1
        split_why.append(f"炸板率 {_fmt_rate(broken_rate)}")
    if zt is not None and zt >= 50:
        split += 1
        split_why.append(f"涨停仍有 {zt} 家")
    if up_ratio is not None and 25 <= up_ratio <= 45:
        split += 1
        split_why.append(f"上涨占比 {_fmt_rate(up_ratio)} 处于中低位")
    if max_boards is not None and max_boards >= 3:
        split += 1
        split_why.append(f"高度仍在 {max_boards} 板")
    if split >= 3:
        add("分歧", split, split_why)

    # 发酵
    ferment = 0
    ferment_why = []
    if broken_rate is not None and broken_rate < 25:
        ferment += 1
        ferment_why.append(f"炸板率 {_fmt_rate(broken_rate)} 偏低")
    if promotion_rate is not None and promotion_rate >= 20:
        ferment += 1
        ferment_why.append(f"晋级率 {_fmt_rate(promotion_rate)}")
    if zt is not None and zt >= 60:
        ferment += 1
        ferment_why.append(f"涨停 {zt} 家")
    if up_ratio is not None and up_ratio >= 45:
        ferment += 1
        ferment_why.append(f"上涨占比 {_fmt_rate(up_ratio)}")
    if ferment >= 3:
        add("发酵", ferment, ferment_why)

    # 高潮
    peak = 0
    peak_why = []
    if max_boards is not None and max_boards >= 5:
        peak += 1
        peak_why.append(f"高度 {max_boards} 板")
    if broken_rate is not None and broken_rate < 22:
        peak += 1
        peak_why.append(f"炸板率 {_fmt_rate(broken_rate)}")
    if zt is not None and zt >= 80:
        peak += 1
        peak_why.append(f"涨停 {zt} 家")
    if promotion_rate is not None and promotion_rate >= 25:
        peak += 1
        peak_why.append(f"晋级率 {_fmt_rate(promotion_rate)}")
    if peak >= 3:
        add("高潮", peak, peak_why)

    if not hits:
        why = []
        if up_ratio is not None:
            why.append(f"上涨占比 {_fmt_rate(up_ratio)}")
        if broken_rate is not None:
            why.append(f"炸板率 {_fmt_rate(broken_rate)}")
        return {
            "label": "分化",
            "confidence": "低",
            "reasons": why or ["公开字段未形成明确阶段命中"],
            "note": "情绪阶段为本地启发式，阈值写在规则里，不是交易所或券商官方标签。",
        }

    # 优先高分；同分按严重程度：冰点>退潮>分歧>高潮>发酵
    order = {"冰点": 0, "退潮": 1, "分歧": 2, "高潮": 3, "发酵": 4}
    hits.sort(key=lambda item: (-item[1], order.get(item[0], 9)))
    label, score, reasons = hits[0]
    return {
        "label": label,
        "confidence": "高" if score >= 4 else "中",
        "reasons": reasons[:4],
        "note": "情绪阶段为本地启发式，阈值写在规则里，不是交易所或券商官方标签。",
    }


def _ladder_max_boards(ladder: list[dict]) -> int | None:
    best = None
    for group in ladder or []:
        key = str(group.get("key") or "")
        label = str(group.get("label") or "")
        count = group.get("count")
        if not count:
            continue
        value = None
        if key.isdigit():
            value = int(key)
        elif "连板" in label:
            digits = "".join(ch for ch in label if ch.isdigit())
            if digits:
                value = int(digits)
        if value is not None and (best is None or value > best):
            best = value
    return best


def build_recap_sections(
    *,
    indices: dict,
    breadth: dict,
    industries: list[dict],
    concepts: list[dict],
    limits: dict,
    promotion_rate: float | None = None,
    promoted: int | None = None,
    yesterday_zt: int | None = None,
) -> dict:
    sh = next((item for item in indices.get("items") or [] if item.get("symbol") == "sh000001"), None)
    sz = next((item for item in indices.get("items") or [] if item.get("symbol") == "sz399001"), None)
    cy = next((item for item in indices.get("items") or [] if item.get("symbol") == "sz399006"), None)
    kc = next((item for item in indices.get("items") or [] if item.get("symbol") == "sh000688"), None)

    up = breadth.get("up")
    down = breadth.get("down")
    flat = breadth.get("flat")
    up_ratio = breadth.get("up_ratio")
    zt = breadth.get("limit_up")
    zb = breadth.get("broken")
    dt = breadth.get("limit_down")
    broken_rate = breadth.get("broken_rate")
    ladder = limits.get("ladder") or []
    max_boards = _ladder_max_boards(ladder)
    first = next((group for group in ladder if str(group.get("key")) == "1"), None)
    high = ladder[0] if ladder else None

    mood = infer_mood(
        up_ratio=up_ratio,
        zt=zt if isinstance(zt, int) else None,
        dt=dt if isinstance(dt, int) else None,
        broken_rate=broken_rate,
        promotion_rate=promotion_rate,
        max_boards=max_boards,
    )

    # —— 框架：只写事实 ——
    frame_bits = []
    index_bits = []
    for item, name in ((sh, "上证"), (sz, "深证成指"), (cy, "创业板指"), (kc, "科创50")):
        if item and item.get("pct") is not None:
            index_bits.append(f"{name} {_fmt_pct(item['pct'])}")
    if index_bits:
        # 分化一句
        vals = [item["pct"] for item in (sh, cy) if item and item.get("pct") is not None]
        style = ""
        if len(vals) == 2:
            if vals[0] > vals[1] + 0.8:
                style = "沪强创弱。"
            elif vals[1] > vals[0] + 0.8:
                style = "创强沪弱。"
            elif vals[0] < -0.5 and vals[1] < -0.5:
                style = "指数偏弱。"
            elif vals[0] > 0.5 and vals[1] > 0.5:
                style = "指数偏强。"
            else:
                style = "指数走势分化。"
        frame_bits.append("、".join(index_bits) + "。" + style)
    if up is not None and down is not None:
        ratio_text = f"上涨占比 {_fmt_rate(up_ratio)}" if up_ratio is not None else ""
        breadth_view = ""
        if up_ratio is not None:
            if up_ratio < 30:
                breadth_view = "赚钱效应偏窄。"
            elif up_ratio < 45:
                breadth_view = "赚钱效应一般。"
            else:
                breadth_view = "赚钱效应偏广。"
        frame_bits.append(
            f"上涨 {up}、下跌 {down}"
            + (f"、平盘 {flat}" if flat is not None else "")
            + (f"，{ratio_text}" if ratio_text else "")
            + "。"
            + breadth_view
        )
    if zt is not None:
        piece = f"涨停 {zt} 家"
        if zb is not None:
            piece += f"，炸板 {zb} 家"
        if broken_rate is not None:
            piece += f"，炸板率 {_fmt_rate(broken_rate)}"
        if dt is not None:
            piece += f"，跌停 {dt} 家"
        if promotion_rate is not None:
            piece += f"，晋级率 {_fmt_rate(promotion_rate)}"
            if yesterday_zt is not None and promoted is not None:
                piece += f"（昨涨停 {yesterday_zt} 家里今日连板晋级 {promoted}）"
        frame_bits.append(piece + "。")

    # —— 结构：主线与梯队 ——
    structure_bits = []
    top_ind = [item for item in industries[:3] if item.get("pct") is not None]
    top_con = [item for item in concepts[:3] if item.get("pct") is not None]
    if top_ind:
        lead = "、".join(
            f"{item['name']} {_fmt_pct(item['pct'])}"
            + (f"（{item['leader_name']}）" if item.get("leader_name") else "")
            for item in top_ind
        )
        structure_bits.append(f"申万一级靠前：{lead}。")
    if top_con:
        lead = "、".join(
            f"{item['name']} {_fmt_pct(item['pct'])}"
            + (f"（{item['leader_name']}）" if item.get("leader_name") else "")
            for item in top_con
        )
        structure_bits.append(f"概念靠前：{lead}。")
    if high:
        structure_bits.append(
            f"连板高度停在{high.get('label')}，这一档 {high.get('count')} 家"
            + (f"，首板 {first.get('count')} 家" if first else "")
            + "。"
        )
        # 点名最高档 1–2 只
        names = [stock.get("name") for stock in (high.get("stocks") or [])[:2] if stock.get("name")]
        if names:
            structure_bits.append("高度样本：" + "、".join(names) + "。")
    if top_ind or top_con:
        main = (top_con[0]["name"] if top_con else top_ind[0]["name"])
        structure_bits.append(f"公开涨幅口径下，当日相对集中的方向是「{main}」，不代表新闻主线定性。")

    # —— 观察：可验证条件 ——
    observe = []
    label = mood["label"]
    if label in {"冰点", "退潮"}:
        observe.append("若明日炸板率回落到 30% 以下，且上涨占比抬升，可看作情绪修复信号。")
        observe.append("若跌停继续增加或晋级率继续走低，则偏继续退潮，不宜按高潮思路接力。")
    elif label == "分歧":
        observe.append("若明日高标稳住、炸板率下降，分歧或转向修复；若高标大面、跌停增多，则分歧转退潮。")
        observe.append("观察高度票与靠前概念龙头是否同步，避免只看指数。")
    elif label in {"发酵", "高潮"}:
        observe.append("若明日晋级率维持、炸板率不抬升，短线情绪仍可延续；一旦高标炸板增多，优先降风险。")
        observe.append("容量主线若明显弱于连板高度，留意高低切换。")
    else:
        observe.append("若上涨占比与炸板率同向改善，参与面才算扩张；否则仍是结构行情。")
        observe.append("先看靠前方向里的龙头反馈，再决定是否扩散到补涨。")

    frame = "".join(frame_bits) or "指数和涨跌分布还不够写框架。"
    structure = "".join(structure_bits) or "板块和涨停结构还不够写主线。"
    observe_text = "".join(f"{index + 1}. {line}" for index, line in enumerate(observe))
    text = (
        f"【框架】{frame}"
        f"【结构】{structure}"
        f"【情绪】{mood['label']}（置信{mood['confidence']}；{'；'.join(mood['reasons'])}）。{mood['note']}"
        f"【观察】{observe_text}"
    )
    return {
        "mood": mood,
        "sections": {
            "frame": frame,
            "structure": structure,
            "observe": observe,
        },
        "text": text,
        "promotion_rate": promotion_rate,
        "promoted": promoted,
        "yesterday_zt": yesterday_zt,
        "max_boards": max_boards,
    }
