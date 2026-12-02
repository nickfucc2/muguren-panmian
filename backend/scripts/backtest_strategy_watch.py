#!/usr/bin/env python3
"""回测「进军 + 板块涨停≥3 + 板块门控 + 适配度≥80 + 当日涨幅带」策略池。

板块门控可选：
- ladder：有梯队（≥2 个连板高度）
- avg_pct：板块等权均涨幅 > 阈值（默认 2%）

公开限制：
- 进军：用同花顺全A(883957)日K，按工作台同一套 close_statuses 回放。
- 涨停/连板/梯队：东财历史涨停池按日期拉不到，改用日线近似
  （触及涨停幅度且收盘接近最高价；连板=连续近似涨停天数）。
- 适配度：仍是 sy-adapt-1 历史子集（无盘中涨速/封单等）。

用法：
  backend/.venv/bin/python backend/scripts/backtest_strategy_watch.py --board-gate avg_pct
  backend/.venv/bin/python backend/scripts/backtest_strategy_watch.py --board-gate ladder --days 250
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
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SCRIPTS))

from app.rhythm import close_statuses  # noqa: E402
from app.score import AdaptInput, VERSION, compute_adapt  # noqa: E402
from backtest_adapt import (  # noqa: E402
    CACHE_DIR,
    _hit_rate,
    fetch_klines,
    load_universe,
)

OUT_JSON = ROOT / "backtests" / "strategy-watch-hist.json"
OUT_MD = ROOT / "backtests" / "strategy-watch-hist.md"

# 策略阈值默认值；可用命令行覆盖
MIN_BOARD_ZT = 3
SCORE_MIN = 80.0
PCT_LO = 3.0
PCT_HI = 8.0
BOARD_AVG_MIN = 2.0
BOARD_GATE = "avg_pct"  # ladder | avg_pct


def _iso(date: str) -> str:
    date = str(date).replace("-", "")
    if len(date) == 8:
        return f"{date[:4]}-{date[4:6]}-{date[6:8]}"
    return date


def _limit_threshold(code: str) -> float:
    code = code.zfill(6)
    if code.startswith(("300", "301", "688", "689")):
        return 19.5
    if code.startswith(("8", "4")) and not code.startswith(("5", "6")):
        # 北交所常见 30%
        if code[0] in {"8", "4"}:
            return 29.5
    return 9.7


def is_approx_limit_up(code: str, row: dict) -> bool:
    pct = row.get("pct")
    close = row.get("close")
    high = row.get("high")
    if pct is None or close is None or high is None or high <= 0:
        return False
    if pct < _limit_threshold(code):
        return False
    # 收盘接近最高价，过滤冲高回落的假涨停
    return close / high >= 0.995


def consecutive_boards(code: str, by_date: dict[str, dict], date: str, dates: list[str]) -> int:
    if date not in by_date or not is_approx_limit_up(code, by_date[date]):
        return 0
    idx = dates.index(date)
    boards = 0
    for i in range(idx, -1, -1):
        d = dates[i]
        row = by_date.get(d)
        if not row or not is_approx_limit_up(code, row):
            break
        boards += 1
        if boards >= 8:
            break
    return boards


def board_has_ladder(height_counts: dict[int, int]) -> bool:
    """有梯队：至少两个不同连板高度，或同时存在首板与 2 连板及以上。"""
    heights = [h for h, n in height_counts.items() if n > 0]
    if len(heights) >= 2:
        return True
    return False


async def fetch_march_days(client: httpx.AsyncClient) -> dict[str, str]:
    """返回 {YYYY-MM-DD: 进军|撤军|震荡}。"""
    years = [2024, 2025, 2026]
    bars: dict[str, dict] = {}
    for year in years:
        url = f"https://d.10jqka.com.cn/v6/line/48_883957/01/{year}.js"
        last = None
        for attempt in range(3):
            try:
                resp = await client.get(
                    url,
                    headers={
                        "User-Agent": "Mozilla/5.0",
                        "Referer": "https://q.10jqka.com.cn/",
                    },
                )
                resp.raise_for_status()
                text = resp.text
                start = text.find("(")
                end = text.rfind(")")
                payload = json.loads(text[start + 1 : end])
                for piece in str(payload.get("data") or "").split(";"):
                    if not piece:
                        continue
                    parts = piece.split(",")
                    if len(parts) < 5:
                        continue
                    try:
                        row = {
                            "date": parts[0],
                            "high": float(parts[2]),
                            "low": float(parts[3]),
                            "close": float(parts[4]),
                        }
                    except ValueError:
                        continue
                    bars[row["date"]] = row
                break
            except Exception as exc:  # noqa: BLE001
                last = exc
                await asyncio.sleep(0.4 * (attempt + 1))
        else:
            raise RuntimeError(f"fetch 883957 {year} failed: {last}")
    ordered = [bars[k] for k in sorted(bars)]
    statuses = close_statuses(ordered)
    out = {}
    for bar, status in zip(ordered, statuses):
        if status:
            out[_iso(bar["date"])] = status
    return out


def build_strategy_samples(
    universe: list[dict],
    bars: dict[str, list[dict]],
    march_by_date: dict[str, str],
    *,
    pct_lo: float = PCT_LO,
    pct_hi: float = PCT_HI,
    board_gate: str = BOARD_GATE,
    board_avg_min: float = BOARD_AVG_MIN,
) -> tuple[list[dict], list[dict]]:
    board_of = {u["code"]: u["board_id"] for u in universe}
    name_of = {u["code"]: u["name"] for u in universe}
    board_name_of = {u["code"]: u["board_name"] for u in universe}

    by_code_date: dict[str, dict[str, dict]] = {}
    dates_set: set[str] = set()
    for code, rows in bars.items():
        mapping = {}
        for idx, row in enumerate(rows):
            vol_hist = [r["volume"] for r in rows[max(0, idx - 5) : idx] if r.get("volume")]
            volume_ratio = None
            if row.get("volume") and vol_hist:
                avg = sum(vol_hist) / len(vol_hist)
                if avg > 0:
                    volume_ratio = row["volume"] / avg
            item = {**row, "volume_ratio": volume_ratio}
            mapping[row["date"]] = item
            dates_set.add(row["date"])
        by_code_date[code] = mapping

    dates = sorted(dates_set)
    picks: list[dict] = []
    day_stats: list[dict] = []

    for i, date in enumerate(dates[:-1]):
        next_date = dates[i + 1]
        march = march_by_date.get(date)
        # 行业涨幅
        board_pcts: dict[str, list[float]] = defaultdict(list)
        for code, by_date in by_code_date.items():
            row = by_date.get(date)
            if row and row.get("pct") is not None and code in board_of:
                board_pcts[board_of[code]].append(row["pct"])
        board_avg = {bid: sum(v) / len(v) for bid, v in board_pcts.items() if v}

        # 板块涨停与梯队
        board_zt: dict[str, list[dict]] = defaultdict(list)
        for code, by_date in by_code_date.items():
            if code not in board_of:
                continue
            row = by_date.get(date)
            if not row:
                continue
            boards = consecutive_boards(code, by_date, date, dates)
            if boards <= 0:
                continue
            board_zt[board_of[code]].append({"code": code, "boards": boards, "pct": row.get("pct")})

        board_meta = {}
        all_board_ids = set(board_of.values()) | set(board_zt.keys()) | set(board_avg.keys())
        for bid in all_board_ids:
            rows = board_zt.get(bid) or []
            heights: dict[int, int] = defaultdict(int)
            for row in rows:
                h = 4 if row["boards"] >= 4 else row["boards"]
                heights[h] += 1
            zt_n = len(rows)
            ladder = board_has_ladder(heights)
            avg_pct = board_avg.get(bid)
            ok_ladder = zt_n >= MIN_BOARD_ZT and ladder
            ok_avg = zt_n >= MIN_BOARD_ZT and avg_pct is not None and avg_pct > board_avg_min
            board_meta[bid] = {
                "zt_n": zt_n,
                "ladder": ladder,
                "heights": dict(heights),
                "avg_pct": avg_pct,
                "ok_ladder": ok_ladder,
                "ok_avg": ok_avg,
            }

        day_picks = 0
        for code, by_date in by_code_date.items():
            if code not in board_of:
                continue
            today = by_date.get(date)
            nxt = by_date.get(next_date)
            if not today or not nxt or not today.get("close") or nxt.get("close") is None:
                continue
            pct = today.get("pct")
            if pct is None:
                continue
            bid = board_of[code]
            industry_pct = board_avg.get(bid)
            scored = compute_adapt(
                AdaptInput(
                    name=name_of.get(code),
                    pct=pct,
                    industry_pct=industry_pct,
                    turnover=today.get("turnover"),
                    volume_ratio=today.get("volume_ratio"),
                    amount=today.get("amount"),
                    amplitude=today.get("amplitude"),
                    industry_note=board_name_of.get(code),
                )
            )
            if scored["score"] is None:
                continue
            ret = nxt["close"] / today["close"] - 1
            meta = board_meta.get(
                bid,
                {
                    "zt_n": 0,
                    "ladder": False,
                    "heights": {},
                    "avg_pct": industry_pct,
                    "ok_ladder": False,
                    "ok_avg": False,
                },
            )
            board_ok = meta["ok_avg"] if board_gate == "avg_pct" else meta["ok_ladder"]
            flags = {
                "march": march == "进军",
                "board_ok": board_ok,
                "board_ok_ladder": meta["ok_ladder"],
                "board_ok_avg": meta["ok_avg"],
                "score_ok": scored["score"] >= SCORE_MIN,
                "pct_band": pct_lo <= pct <= pct_hi,
            }
            selected = flags["march"] and flags["board_ok"] and flags["score_ok"] and flags["pct_band"]
            if selected:
                day_picks += 1
            picks.append(
                {
                    "date": date,
                    "next_date": next_date,
                    "code": code,
                    "name": name_of.get(code),
                    "board_id": bid,
                    "board_name": board_name_of.get(code),
                    "score": scored["score"],
                    "pct": pct,
                    "board_avg_pct": meta.get("avg_pct"),
                    "ret_1d": ret,
                    "march": march,
                    "board_zt": meta["zt_n"],
                    "board_ladder": meta["ladder"],
                    **flags,
                    "selected": selected,
                }
            )

        day_stats.append(
            {
                "date": date,
                "march": march,
                "qualified_boards": sum(
                    1
                    for meta in board_meta.values()
                    if (meta["ok_avg"] if board_gate == "avg_pct" else meta["ok_ladder"])
                ),
                "picks": day_picks,
            }
        )

    return picks, day_stats


def _subset_stats(rows: list[dict], label: str) -> dict:
    rets = [r["ret_1d"] for r in rows]
    days = sorted({r["date"] for r in rows})
    per_day = []
    by_date: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        by_date[r["date"]].append(r["ret_1d"])
    for date, vals in sorted(by_date.items()):
        per_day.append(sum(vals) / len(vals))
    return {
        "label": label,
        "n": len(rows),
        "n_days": len(days),
        "up_hit_rate": _hit_rate(rets),
        "avg_ret_pct": round(sum(rets) / len(rets) * 100, 4) if rets else None,
        "median_ret_pct": round(sorted(rets)[len(rets) // 2] * 100, 4) if rets else None,
        "avg_equal_weight_day_ret_pct": round(sum(per_day) / len(per_day) * 100, 4) if per_day else None,
        "day_hit_rate": _hit_rate(per_day) if per_day else None,
    }


def summarize(
    picks: list[dict],
    day_stats: list[dict],
    *,
    pct_lo: float,
    pct_hi: float,
    board_gate: str,
    board_avg_min: float,
) -> dict:
    def filt(*keys: str) -> list[dict]:
        out = picks
        mapping = {
            "march": lambda r: r["march"],
            "board": lambda r: r["board_ok"],
            "score": lambda r: r["score_ok"],
            "band": lambda r: r["pct_band"],
            "selected": lambda r: r["selected"],
        }
        for key in keys:
            out = [r for r in out if mapping[key](r)]
        return out

    gate_label = (
        f"涨停≥{MIN_BOARD_ZT}+均涨幅>{board_avg_min:g}%"
        if board_gate == "avg_pct"
        else f"涨停≥{MIN_BOARD_ZT}+有梯队"
    )
    abl = [
        _subset_stats(picks, "全样本"),
        _subset_stats(filt("march"), "仅进军日个股"),
        _subset_stats(filt("board"), f"仅板块{gate_label}"),
        _subset_stats(filt("score"), "仅适配度≥80"),
        _subset_stats(filt("band"), f"仅涨幅{pct_lo:g}%~{pct_hi:g}%"),
        _subset_stats(filt("score", "band"), f"≥80 且 {pct_lo:g}%~{pct_hi:g}%"),
        _subset_stats(filt("march", "score", "band"), f"进军 + ≥80 + {pct_lo:g}%~{pct_hi:g}%"),
        _subset_stats(filt("selected"), "完整策略"),
    ]

    # 门控对照：梯队版 vs 均涨幅版
    compare = [
        _subset_stats(
            [
                r
                for r in picks
                if r["march"] and r["board_ok_ladder"] and r["score_ok"] and r["pct_band"]
            ],
            f"对照·梯队门控完整策略（≥80+{pct_lo:g}%~{pct_hi:g}%）",
        ),
        _subset_stats(
            [
                r
                for r in picks
                if r["march"] and r["board_ok_avg"] and r["score_ok"] and r["pct_band"]
            ],
            f"对照·均涨幅>{board_avg_min:g}%门控完整策略（≥80+{pct_lo:g}%~{pct_hi:g}%）",
        ),
        _subset_stats(
            [r for r in picks if r["march"] and r["board_ok_ladder"] and r["score_ok"]],
            "对照·梯队门控+≥80（不限个股涨幅）",
        ),
        _subset_stats(
            [r for r in picks if r["march"] and r["board_ok_avg"] and r["score_ok"]],
            f"对照·均涨幅>{board_avg_min:g}%门控+≥80（不限个股涨幅）",
        ),
    ]

    sens_defs = [
        ("进军+板块合格+≥80", lambda r: r["march"] and r["board_ok"] and r["score_ok"]),
        ("进军+板块合格+≥80+涨幅3%~8%", lambda r: r["march"] and r["board_ok"] and r["score_ok"] and 3 <= r["pct"] <= 8),
        ("进军+板块合格+≥80（不限涨幅）", lambda r: r["march"] and r["board_ok"] and r["score_ok"]),
        ("进军+板块合格+涨幅3%~8%", lambda r: r["march"] and r["board_ok"] and 3 <= r["pct"] <= 8),
        ("进军+板块合格", lambda r: r["march"] and r["board_ok"]),
    ]
    sensitivity = [_subset_stats([r for r in picks if pred(r)], label) for label, pred in sens_defs]

    selected = filt("selected")
    march_board_score = [r for r in picks if r["march"] and r["board_ok"] and r["score_ok"]]
    pcts = sorted(r["pct"] for r in march_board_score)
    march_days = [d for d in day_stats if d["march"] == "进军"]
    pick_days = [d for d in day_stats if d["picks"] > 0]

    base = next(a for a in abl if a["label"] == "全样本")
    full = next(a for a in abl if a["label"] == "完整策略")
    lift = None
    if base["up_hit_rate"] is not None and full["up_hit_rate"] is not None and full["n"] > 0:
        lift = round(full["up_hit_rate"] - base["up_hit_rate"], 4)

    return {
        "thresholds": {
            "min_board_zt": MIN_BOARD_ZT,
            "score_min": SCORE_MIN,
            "pct_lo": pct_lo,
            "pct_hi": pct_hi,
            "board_gate": board_gate,
            "board_avg_min": board_avg_min,
            "gate_rule": (
                f"涨停≥{MIN_BOARD_ZT} 且板块均涨幅>{board_avg_min:g}%"
                if board_gate == "avg_pct"
                else f"涨停≥{MIN_BOARD_ZT} 且有梯队（≥2 连板高度）"
            ),
        },
        "coverage": {
            "n_rows": len(picks),
            "n_days": len(day_stats),
            "n_march_days": len(march_days),
            "n_days_with_picks": len(pick_days),
            "avg_picks_on_active_days": round(
                sum(d["picks"] for d in pick_days) / len(pick_days), 2
            )
            if pick_days
            else 0,
            "march_board_score80_n": len(march_board_score),
            "march_board_score80_pct_median": round(pcts[len(pcts) // 2], 2) if pcts else None,
            "march_board_score80_in_band": sum(1 for r in march_board_score if pct_lo <= r["pct"] <= pct_hi),
        },
        "ablation": abl,
        "gate_compare": compare,
        "sensitivity": sensitivity,
        "strategy_vs_all_hit_lift": lift,
        "selected_examples": [
            {
                "date": r["date"],
                "code": r["code"],
                "name": r["name"],
                "board_name": r["board_name"],
                "score": r["score"],
                "pct": r["pct"],
                "board_avg_pct": None if r.get("board_avg_pct") is None else round(r["board_avg_pct"], 2),
                "ret_1d_pct": round(r["ret_1d"] * 100, 3),
                "board_zt": r["board_zt"],
            }
            for r in selected[:20]
        ],
        "verdict": (
            (
                f"完整策略样本过少（n={full['n']}），仍难下强结论；"
                f"门控改为均涨幅>{board_avg_min:g}% 后样本变化见对照表。"
            )
            if full["n"] < 30
            else "完整策略有足够样本，见对照表。"
        ),
    }


def render_md(meta: dict, summary: dict) -> str:
    pct_lo = summary["thresholds"]["pct_lo"]
    pct_hi = summary["thresholds"]["pct_hi"]
    gate_rule = summary["thresholds"]["gate_rule"]
    lines = [
        "# 策略自选池回测",
        "",
        f"- 生成时间：{meta['generated_at']}",
        f"- 适配度版本：{meta['score_version']}（历史子集）",
        f"- 股票数：{meta['n_stocks']}，板块数：{meta['n_boards']}，交易日：{summary['coverage']['n_days']}",
        f"- 进军日：{summary['coverage']['n_march_days']}，有候选日：{summary['coverage']['n_days_with_picks']}",
        f"- 涨幅带：{pct_lo:g}%~{pct_hi:g}%",
        f"- 板块门控：{gate_rule}",
        "",
        "## 策略定义",
        "",
        "1. 同花顺全A 收盘回放为 **进军**",
        f"2. {gate_rule}",
        f"3. 适配度 ≥ **{SCORE_MIN:g}**，当日涨幅在 **{pct_lo:g}%~{pct_hi:g}%**",
        "4. 标签：次日收盘相对当日收盘；成功 = 次日收盘上涨",
        "",
        "## 成功率对照",
        "",
        "| 条件 | 样本数 | 天数 | 上涨成功率 | 次日均收益% | 日等权均收益% |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in summary["ablation"]:
        hit = row["up_hit_rate"]
        hit_s = f"{hit * 100:.2f}%" if hit is not None else "—"
        lines.append(
            f"| {row['label']} | {row['n']} | {row['n_days']} | {hit_s} | {row['avg_ret_pct']} | {row['avg_equal_weight_day_ret_pct']} |"
        )
    lines.extend(
        [
            "",
            f"- 完整策略相对全样本的成功率差：**{summary['strategy_vs_all_hit_lift']}**",
            f"- 判定：{summary.get('verdict')}",
            f"- 进军且板块合格且≥80 的样本数：**{summary['coverage'].get('march_board_score80_n')}**，"
            f"落在 {pct_lo:g}%~{pct_hi:g}%：**{summary['coverage'].get('march_board_score80_in_band')}** 条；"
            f"该子集涨幅中位数 **{summary['coverage'].get('march_board_score80_pct_median')}%**。",
            "",
            "## 门控对照（梯队 vs 均涨幅）",
            "",
            "| 条件 | 样本数 | 天数 | 上涨成功率 | 次日均收益% | 日等权均收益% |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for row in summary.get("gate_compare") or []:
        hit = row["up_hit_rate"]
        hit_s = f"{hit * 100:.2f}%" if hit is not None else "—"
        lines.append(
            f"| {row['label']} | {row['n']} | {row['n_days']} | {hit_s} | {row['avg_ret_pct']} | {row['avg_equal_weight_day_ret_pct']} |"
        )
    lines.extend(
        [
            "",
            "## 放宽版灵敏度",
            "",
            "| 条件 | 样本数 | 天数 | 上涨成功率 | 次日均收益% | 日等权均收益% |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for row in summary.get("sensitivity") or []:
        hit = row["up_hit_rate"]
        hit_s = f"{hit * 100:.2f}%" if hit is not None else "—"
        lines.append(
            f"| {row['label']} | {row['n']} | {row['n_days']} | {hit_s} | {row['avg_ret_pct']} | {row['avg_equal_weight_day_ret_pct']} |"
        )
    lines.extend(
        [
            "",
            "## 局限",
            "",
            "- 涨停/连板/梯队为日线近似，不是官方涨停池与真实封单。",
            "- 适配度缺涨速、封单、领涨、炸板等盘中项。",
            "- 申万成分为回测时点目录，未做历史调样。",
            "- 未计交易成本；样本偏活跃股，不是全市场。",
            "- 这是离线验证，不是页面自动自选。",
            "",
        ]
    )
    return "\n".join(lines)


async def run(
    days: int,
    per_board: int,
    pct_lo: float,
    pct_hi: float,
    board_gate: str,
    board_avg_min: float,
) -> dict:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    started = time.time()
    async with httpx.AsyncClient(timeout=httpx.Timeout(25.0)) as client:
        march_by_date = await fetch_march_days(client)
        universe = await load_universe(client, per_board=per_board)
        sem = asyncio.Semaphore(8)
        # 多取几天用于连板回看
        tasks = [fetch_klines(client, sem, item["code"], days=days + 15) for item in universe]
        kline_lists = await asyncio.gather(*tasks, return_exceptions=True)

    bars: dict[str, list[dict]] = {}
    errors = 0
    for item, result in zip(universe, kline_lists):
        if isinstance(result, Exception):
            errors += 1
            continue
        if result:
            bars[item["code"]] = result

    picks, day_stats = build_strategy_samples(
        universe,
        bars,
        march_by_date,
        pct_lo=pct_lo,
        pct_hi=pct_hi,
        board_gate=board_gate,
        board_avg_min=board_avg_min,
    )
    # 只用最近 days 个交易日的信号（前面留给连板）
    keep_dates = sorted({p["date"] for p in picks})[-days:]
    keep = set(keep_dates)
    picks = [p for p in picks if p["date"] in keep]
    day_stats = [d for d in day_stats if d["date"] in keep]
    summary = summarize(
        picks,
        day_stats,
        pct_lo=pct_lo,
        pct_hi=pct_hi,
        board_gate=board_gate,
        board_avg_min=board_avg_min,
    )
    meta = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "score_version": VERSION,
        "variant": "strategy-watch-hist",
        "days_requested": days,
        "per_board": per_board,
        "pct_lo": pct_lo,
        "pct_hi": pct_hi,
        "board_gate": board_gate,
        "board_avg_min": board_avg_min,
        "n_stocks": len(bars),
        "n_boards": len({u["board_id"] for u in universe}),
        "fetch_errors": errors,
        "elapsed_sec": round(time.time() - started, 1),
        "march_source": "THS 883957 close_statuses",
        "limit_source": "daily-bar approximation",
    }
    payload = {"meta": meta, "summary": summary}
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    OUT_MD.write_text(render_md(meta, summary))
    return payload


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=250)
    parser.add_argument("--per-board", type=int, default=40)
    parser.add_argument("--pct-lo", type=float, default=PCT_LO)
    parser.add_argument("--pct-hi", type=float, default=PCT_HI)
    parser.add_argument("--board-gate", choices=["ladder", "avg_pct"], default=BOARD_GATE)
    parser.add_argument("--board-avg-min", type=float, default=BOARD_AVG_MIN)
    args = parser.parse_args()
    result = asyncio.run(
        run(
            days=args.days,
            per_board=args.per_board,
            pct_lo=args.pct_lo,
            pct_hi=args.pct_hi,
            board_gate=args.board_gate,
            board_avg_min=args.board_avg_min,
        )
    )
    print(json.dumps(result["meta"], ensure_ascii=False, indent=2))
    print("---")
    print(json.dumps(result["summary"]["ablation"], ensure_ascii=False, indent=2))
    print("gate_compare", json.dumps(result["summary"]["gate_compare"], ensure_ascii=False, indent=2))
    print("coverage", json.dumps(result["summary"]["coverage"], ensure_ascii=False))
    print("verdict", result["summary"].get("verdict"))
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_MD}")


if __name__ == "__main__":
    main()
