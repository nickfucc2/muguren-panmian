#!/usr/bin/env python3
"""回测 sy-adapt-1 的可历史化子集。

公开日线能稳定回溯：涨跌幅、板块涨跌幅、换手、量比(用近5日均量近似)、成交额、振幅、ST。
盘中涨速、连板、封单、领涨、炸板 无法从日线可靠重建，回测时一律缺失。

用法（仓库根目录）：
  backend/.venv/bin/python backend/scripts/backtest_adapt.py
  backend/.venv/bin/python backend/scripts/backtest_adapt.py --days 60 --per-board 20
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.score import AdaptInput, VERSION, compute_adapt  # noqa: E402

CACHE_DIR = ROOT / "backtests" / "cache"
OUT_JSON = ROOT / "backtests" / "sy-adapt-1-hist.json"
OUT_MD = ROOT / "backtests" / "sy-adapt-1-hist.md"

UA = "Mozilla/5.0 (compatible; ShengYingBacktest/1.0)"
EM_KLINE = "https://82.push2his.eastmoney.com/api/qt/stock/kline/get"
SINA_NODE = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
SINA_NODES = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodes"

# 覆盖主要赛道，控制总请求量
FOCUS_BOARDS = [
    "sw1_710000",  # 计算机
    "sw1_270000",  # 电子
    "sw1_370000",  # 医药生物
    "sw1_630000",  # 电力设备
    "sw1_280000",  # 汽车
    "sw1_340000",  # 食品饮料
    "sw1_490000",  # 非银金融
    "sw1_730000",  # 通信
    "sw1_240000",  # 有色金属
    "sw1_220000",  # 基础化工
]


def _secid(code: str) -> str:
    code = code.zfill(6)
    if code.startswith(("5", "6", "9")):
        return f"1.{code}"
    return f"0.{code}"


def _norm_code(raw: str) -> str:
    raw = str(raw).lower().replace("sh", "").replace("sz", "").replace("bj", "")
    return raw.zfill(6)


def _safe_float(value) -> float | None:
    try:
        if value is None or value == "" or value == "-":
            return None
        out = float(value)
        if math.isnan(out) or math.isinf(out):
            return None
        return out
    except (TypeError, ValueError):
        return None


def _rankdata(values: list[float]) -> list[float]:
    indexed = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i
        while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 5 or len(xs) != len(ys):
        return None
    rx = _rankdata(xs)
    ry = _rankdata(ys)
    n = len(xs)
    mean_x = sum(rx) / n
    mean_y = sum(ry) / n
    num = sum((a - mean_x) * (b - mean_y) for a, b in zip(rx, ry))
    den_x = math.sqrt(sum((a - mean_x) ** 2 for a in rx))
    den_y = math.sqrt(sum((b - mean_y) ** 2 for b in ry))
    if den_x <= 1e-12 or den_y <= 1e-12:
        return None
    return num / (den_x * den_y)


def _hit_rate(rets: list[float]) -> float | None:
    if not rets:
        return None
    return round(sum(1 for r in rets if r > 0) / len(rets), 4)


def quintile_means(scores: list[float], rets: list[float]) -> list[dict]:
    paired = sorted(zip(scores, rets), key=lambda item: item[0])
    n = len(paired)
    out = []
    for q in range(5):
        lo = n * q // 5
        hi = n * (q + 1) // 5
        chunk = paired[lo:hi]
        if not chunk:
            continue
        chunk_rets = [r for _, r in chunk]
        out.append(
            {
                "quintile": q + 1,
                "n": len(chunk),
                "avg_score": round(sum(s for s, _ in chunk) / len(chunk), 2),
                "avg_ret_pct": round(sum(chunk_rets) / len(chunk_rets) * 100, 4),
                "up_hit_rate": _hit_rate(chunk_rets),
            }
        )
    return out


def threshold_stats(samples: list[dict], thresholds: list[float]) -> list[dict]:
    """按适配度阈值统计次日上涨成功率。"""
    out = []
    all_rets = [row["ret_1d"] for row in samples]
    out.append(
        {
            "rule": "全样本",
            "min_score": None,
            "n": len(all_rets),
            "up_hit_rate": _hit_rate(all_rets),
            "avg_ret_pct": round(sum(all_rets) / len(all_rets) * 100, 4) if all_rets else None,
        }
    )
    for thr in thresholds:
        subset = [row["ret_1d"] for row in samples if row["score"] >= thr]
        out.append(
            {
                "rule": f"适配度 ≥ {thr:g}",
                "min_score": thr,
                "n": len(subset),
                "up_hit_rate": _hit_rate(subset),
                "avg_ret_pct": round(sum(subset) / len(subset) * 100, 4) if subset else None,
            }
        )
    low = [row["ret_1d"] for row in samples if row["score"] < 40]
    out.append(
        {
            "rule": "适配度 < 40",
            "min_score": None,
            "n": len(low),
            "up_hit_rate": _hit_rate(low),
            "avg_ret_pct": round(sum(low) / len(low) * 100, 4) if low else None,
        }
    )
    return out


async def _get_json(client: httpx.AsyncClient, url: str, params: dict, referer: str) -> object:
    last: Exception | None = None
    for attempt in range(4):
        try:
            resp = await client.get(
                url,
                params=params,
                headers={"User-Agent": UA, "Referer": referer},
            )
            resp.raise_for_status()
            text = resp.text.strip()
            if not text:
                raise RuntimeError("empty body")
            return json.loads(text)
        except Exception as exc:  # noqa: BLE001
            last = exc
            await asyncio.sleep(0.4 * (attempt + 1))
    raise RuntimeError(f"request failed {url}: {last}")


def _parse_sw1_nodes(payload: object) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []

    def walk(node):
        if isinstance(node, list):
            if (
                len(node) >= 3
                and isinstance(node[0], str)
                and isinstance(node[2], str)
                and node[2].startswith("sw1_")
                and node[2] != "sw1_hy"
            ):
                found.append((node[2], node[0]))
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            for value in node.values():
                walk(value)

    walk(payload)
    # 去重保序
    seen = set()
    out = []
    for node_id, name in found:
        if node_id in seen:
            continue
        seen.add(node_id)
        out.append((node_id, name))
    return out


async def load_universe(client: httpx.AsyncClient, per_board: int) -> list[dict]:
    nodes_payload = await _get_json(client, SINA_NODES, {}, "https://finance.sina.com.cn/")
    all_boards = {node_id: name for node_id, name in _parse_sw1_nodes(nodes_payload)}
    board_ids = [bid for bid in FOCUS_BOARDS if bid in all_boards] or list(all_boards)[:10]

    universe: dict[str, dict] = {}
    for board_id in board_ids:
        board_name = all_boards.get(board_id, board_id)
        page = 1
        collected = 0
        while collected < per_board:
            payload = await _get_json(
                client,
                SINA_NODE,
                {
                    "page": page,
                    "num": min(80, per_board - collected + 10),
                    "sort": "amount",
                    "asc": 0,
                    "node": board_id,
                    "symbol": "",
                    "_s_r_a": "init",
                },
                "https://finance.sina.com.cn/",
            )
            if not isinstance(payload, list) or not payload:
                break
            for item in payload:
                code = _norm_code(item.get("code") or item.get("symbol") or "")
                if len(code) != 6:
                    continue
                name = str(item.get("name") or "")
                if code not in universe:
                    universe[code] = {
                        "code": code,
                        "name": name,
                        "board_id": board_id,
                        "board_name": board_name,
                    }
                    collected += 1
                if collected >= per_board:
                    break
            page += 1
            if page > 4:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.08)
    return list(universe.values())


def _parse_klines(payload: object) -> list[dict]:
    data = (payload or {}).get("data") if isinstance(payload, dict) else None
    if not data:
        return []
    rows = []
    for line in data.get("klines") or []:
        parts = str(line).split(",")
        if len(parts) < 11:
            continue
        amount = _safe_float(parts[6])
        volume = _safe_float(parts[5])
        rows.append(
            {
                "date": parts[0],
                "open": _safe_float(parts[1]),
                "close": _safe_float(parts[2]),
                "high": _safe_float(parts[3]),
                "low": _safe_float(parts[4]),
                "volume": volume,
                "amount": amount,
                "amplitude": _safe_float(parts[7]),
                "pct": _safe_float(parts[8]),
                "turnover": _safe_float(parts[10]),
            }
        )
    return rows


async def fetch_klines(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    code: str,
    days: int,
) -> list[dict]:
    cache_path = CACHE_DIR / f"{code}.json"
    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text())
            # 缓存条数必须盖住本次请求，否则继续拉长历史
            if isinstance(cached, list) and len(cached) >= days:
                return cached[-days:]
        except json.JSONDecodeError:
            pass

    async with sem:
        payload = await _get_json(
            client,
            EM_KLINE,
            {
                "secid": _secid(code),
                "fields1": "f1,f2,f3,f4,f5,f6",
                "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
                "klt": "101",
                "fqt": "1",
                "end": "20500101",
                "lmt": str(days + 10),
            },
            "https://quote.eastmoney.com/",
        )
        await asyncio.sleep(0.04)
    rows = _parse_klines(payload)
    cache_path.write_text(json.dumps(rows, ensure_ascii=False))
    return rows[-days:]


def build_panel(universe: list[dict], bars: dict[str, list[dict]]) -> list[dict]:
    """每个交易日横截面一行股票样本。"""
    by_code_date: dict[str, dict[str, dict]] = {}
    dates_set: set[str] = set()
    for code, rows in bars.items():
        by_date = {}
        for idx, row in enumerate(rows):
            vol_hist = [r["volume"] for r in rows[max(0, idx - 5) : idx] if r.get("volume")]
            volume_ratio = None
            if row.get("volume") and vol_hist:
                avg = sum(vol_hist) / len(vol_hist)
                if avg > 0:
                    volume_ratio = row["volume"] / avg
            item = {**row, "volume_ratio": volume_ratio}
            by_date[row["date"]] = item
            dates_set.add(row["date"])
        by_code_date[code] = by_date

    board_of = {item["code"]: item["board_id"] for item in universe}
    name_of = {item["code"]: item["name"] for item in universe}
    board_name_of = {item["code"]: item["board_name"] for item in universe}
    dates = sorted(dates_set)
    samples: list[dict] = []

    for i, date in enumerate(dates[:-1]):
        next_date = dates[i + 1]
        # 行业等权涨跌幅
        board_pcts: dict[str, list[float]] = defaultdict(list)
        for code, by_date in by_code_date.items():
            row = by_date.get(date)
            if row and row.get("pct") is not None:
                board_pcts[board_of[code]].append(row["pct"])
        board_avg = {bid: sum(vals) / len(vals) for bid, vals in board_pcts.items() if vals}

        for code, by_date in by_code_date.items():
            today = by_date.get(date)
            nxt = by_date.get(next_date)
            if not today or not nxt:
                continue
            if today.get("close") in (None, 0) or nxt.get("close") is None:
                continue
            board_id = board_of[code]
            industry_pct = board_avg.get(board_id)
            scored = compute_adapt(
                AdaptInput(
                    name=name_of[code],
                    pct=today.get("pct"),
                    industry_pct=industry_pct,
                    turnover=today.get("turnover"),
                    volume_ratio=today.get("volume_ratio"),
                    amount=today.get("amount"),
                    amplitude=today.get("amplitude"),
                    industry_note=board_name_of[code],
                )
            )
            if scored["score"] is None:
                continue
            ret = nxt["close"] / today["close"] - 1
            # 次日行业收益，用于超额
            industry_next = []
            for other, other_dates in by_code_date.items():
                if board_of[other] != board_id:
                    continue
                a = other_dates.get(date)
                b = other_dates.get(next_date)
                if a and b and a.get("close") and b.get("close"):
                    industry_next.append(b["close"] / a["close"] - 1)
            industry_ret = sum(industry_next) / len(industry_next) if industry_next else 0.0
            samples.append(
                {
                    "date": date,
                    "next_date": next_date,
                    "code": code,
                    "name": name_of[code],
                    "board_id": board_id,
                    "board_name": board_name_of[code],
                    "score": scored["score"],
                    "coverage": scored["coverage"],
                    "pct": today.get("pct"),
                    "ret_1d": ret,
                    "excess_1d": ret - industry_ret,
                }
            )
    return samples


def summarize(samples: list[dict]) -> dict:
    by_date: dict[str, list[dict]] = defaultdict(list)
    for row in samples:
        by_date[row["date"]].append(row)

    daily_ic = []
    daily_ic_excess = []
    daily_ic_pct = []
    daily_q = []
    daily_ls = []
    daily_hit_spread = []

    for date, rows in sorted(by_date.items()):
        if len(rows) < 40:
            continue
        scores = [r["score"] for r in rows]
        rets = [r["ret_1d"] for r in rows]
        excess = [r["excess_1d"] for r in rows]
        pcts = [r["pct"] for r in rows if r["pct"] is not None]
        rets_for_pct = [r["ret_1d"] for r in rows if r["pct"] is not None]

        ic = spearman(scores, rets)
        ic_x = spearman(scores, excess)
        ic_p = spearman(pcts, rets_for_pct) if len(pcts) == len(rets_for_pct) else None
        if ic is not None:
            daily_ic.append(ic)
        if ic_x is not None:
            daily_ic_excess.append(ic_x)
        if ic_p is not None:
            daily_ic_pct.append(ic_p)

        qs = quintile_means(scores, rets)
        daily_q.append(qs)
        if len(qs) == 5:
            daily_ls.append(qs[4]["avg_ret_pct"] - qs[0]["avg_ret_pct"])
            if qs[4].get("up_hit_rate") is not None and qs[0].get("up_hit_rate") is not None:
                daily_hit_spread.append(qs[4]["up_hit_rate"] - qs[0]["up_hit_rate"])

    def _mean(vals: list[float]) -> float | None:
        return round(sum(vals) / len(vals), 4) if vals else None

    def _std(vals: list[float]) -> float | None:
        if len(vals) < 2:
            return None
        m = sum(vals) / len(vals)
        var = sum((v - m) ** 2 for v in vals) / (len(vals) - 1)
        return math.sqrt(var)

    def _icir(vals: list[float]) -> float | None:
        s = _std(vals)
        if s is None or s < 1e-12:
            return None
        return round((sum(vals) / len(vals)) / s, 3)

    # 聚合分桶
    bucket = []
    if daily_q:
        for q in range(5):
            vals = [day[q]["avg_ret_pct"] for day in daily_q if len(day) > q]
            hits = [day[q]["up_hit_rate"] for day in daily_q if len(day) > q and day[q].get("up_hit_rate") is not None]
            ns = [day[q]["n"] for day in daily_q if len(day) > q]
            bucket.append(
                {
                    "quintile": q + 1,
                    "label": ["Q1 最低", "Q2", "Q3", "Q4", "Q5 最高"][q],
                    "avg_next_ret_pct": _mean(vals),
                    "up_hit_rate": _mean(hits),
                    "avg_n": round(sum(ns) / len(ns), 1) if ns else None,
                }
            )

    score_corr_pct = spearman(
        [r["score"] for r in samples if r["pct"] is not None],
        [r["pct"] for r in samples if r["pct"] is not None],
    )
    success = threshold_stats(samples, thresholds=[50, 60, 70, 80])

    return {
        "n_samples": len(samples),
        "n_days": len(by_date),
        "n_days_used": len(daily_ic),
        "mean_ic": _mean(daily_ic),
        "icir": _icir(daily_ic),
        "ic_positive_ratio": round(sum(1 for v in daily_ic if v > 0) / len(daily_ic), 3) if daily_ic else None,
        "mean_ic_excess": _mean(daily_ic_excess),
        "icir_excess": _icir(daily_ic_excess),
        "mean_ic_pct_baseline": _mean(daily_ic_pct),
        "icir_pct_baseline": _icir(daily_ic_pct),
        "mean_q5_minus_q1_pct": _mean(daily_ls),
        "mean_q5_minus_q1_hit": _mean(daily_hit_spread),
        "score_corr_with_same_day_pct": round(score_corr_pct, 4) if score_corr_pct is not None else None,
        "success_rate": success,
        "quintiles": bucket,
        "missing_in_hist": ["相对涨速", "今日连板", "板块领涨", "封单强度", "炸板次数"],
        "available_in_hist": ["相对行业", "换手率", "量比(5日均量近似)", "成交额", "振幅/ST/逆势等风险扣分"],
    }


def render_md(meta: dict, summary: dict) -> str:
    lines = [
        f"# sy-adapt-1 历史子集回测",
        "",
        f"- 生成时间：{meta['generated_at']}",
        f"- 公式版本：{meta['version']}",
        f"- 样本：{summary['n_samples']} 条，{summary['n_days_used']} 个交易日（原始 {summary['n_days']} 日）",
        f"- 股票数：{meta['n_stocks']}，申万一级板块：{meta['n_boards']}",
        f"- 前向标签：次日收盘相对当日收盘收益",
        "",
        "## 结论摘要",
        "",
        f"- 日均 Rank IC（分数 → 次日收益）：**{summary['mean_ic']}**，ICIR **{summary['icir']}**，IC>0 占比 **{summary['ic_positive_ratio']}**",
        f"- 日均 Rank IC（分数 → 次日行业超额）：**{summary['mean_ic_excess']}**，ICIR **{summary['icir_excess']}**",
        f"- 对照：仅用当日涨跌幅预测次日收益的 Rank IC：**{summary['mean_ic_pct_baseline']}**（ICIR {summary['icir_pct_baseline']}）",
        f"- Q5−Q1 次日收益差（百分点）：**{summary['mean_q5_minus_q1_pct']}**；上涨成功率差：**{summary.get('mean_q5_minus_q1_hit')}**",
        f"- 分数与当日涨跌幅的秩相关：**{summary['score_corr_with_same_day_pct']}**（偏高说明短线动量成分重）",
        "",
        "## 次日上涨成功率",
        "",
        "成功 = 次日收盘价 > 当日收盘价。",
        "",
        "| 规则 | 样本数 | 上涨成功率 | 次日平均收益% |",
        "| --- | ---: | ---: | ---: |",
    ]
    for row in summary.get("success_rate") or []:
        hit = row["up_hit_rate"]
        hit_pct = f"{hit * 100:.2f}%" if hit is not None else "—"
        lines.append(
            f"| {row['rule']} | {row['n']} | {hit_pct} | {row['avg_ret_pct']} |"
        )
    lines.extend(
        [
            "",
            "## 分位桶（等权，跨日平均）",
            "",
            "| 分位 | 上涨成功率 | 次日平均收益% | 日均样本数 |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for row in summary.get("quintiles") or []:
        hit = row.get("up_hit_rate")
        hit_pct = f"{hit * 100:.2f}%" if hit is not None else "—"
        lines.append(
            f"| {row['label']} | {hit_pct} | {row['avg_next_ret_pct']} | {row['avg_n']} |"
        )
    lines.extend(
        [
            "",
            "## 局限",
            "",
            "- 这是 **sy-adapt-1 的历史可重建子集**，不是完整盘中公式；也不是页面上的「回测板块」。",
            f"- 历史缺失：{', '.join(summary['missing_in_hist'])}。",
            f"- 可用字段：{', '.join(summary['available_in_hist'])}。",
            "- 申万成分按回测时点的公开目录近似，未做历史成分点位还原。",
            "- 未计入交易成本、涨跌停流动性、停牌。",
            "- 公开接口抽样，不是全市场、也不是多年稳健性检验。",
            "",
        ]
    )
    return "\n".join(lines)


async def run(days: int, per_board: int) -> dict:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    started = time.time()
    async with httpx.AsyncClient(timeout=httpx.Timeout(25.0)) as client:
        universe = await load_universe(client, per_board=per_board)
        sem = asyncio.Semaphore(8)
        tasks = [fetch_klines(client, sem, item["code"], days=days) for item in universe]
        kline_lists = await asyncio.gather(*tasks, return_exceptions=True)

    bars: dict[str, list[dict]] = {}
    errors = 0
    for item, result in zip(universe, kline_lists):
        if isinstance(result, Exception):
            errors += 1
            continue
        if result:
            bars[item["code"]] = result

    samples = build_panel(universe, bars)
    summary = summarize(samples)
    meta = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "version": VERSION,
        "variant": "sy-adapt-1-hist",
        "days_requested": days,
        "per_board": per_board,
        "n_stocks": len(bars),
        "n_boards": len({u["board_id"] for u in universe}),
        "fetch_errors": errors,
        "elapsed_sec": round(time.time() - started, 1),
        "boards": sorted({(u["board_id"], u["board_name"]) for u in universe}),
    }
    payload = {"meta": meta, "summary": summary}
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    OUT_MD.write_text(render_md(meta, summary))
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Backtest sy-adapt-1 historical subset")
    parser.add_argument("--days", type=int, default=80, help="每个股票拉取的交易日数量")
    parser.add_argument("--per-board", type=int, default=25, help="每个申万一级取样股票数")
    args = parser.parse_args()
    result = asyncio.run(run(days=args.days, per_board=args.per_board))
    summary = result["summary"]
    print(json.dumps(result["meta"], ensure_ascii=False, indent=2))
    print("---")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_MD}")


if __name__ == "__main__":
    main()
