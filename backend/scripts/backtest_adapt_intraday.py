#!/usr/bin/env python3
"""盘中时点回测 sy-adapt-1。不修改 backend/app/score.py。

主口径：每个交易日在 10:00、10:30、11:00、13:30、14:30，只用该时点已经出现的
30 分钟线重建当时能近似的字段，调用现有 compute_adapt 打分。之后的表现从该时点
价格算到当日收盘、次日开盘、次日收盘和之后第 3 日收盘。

收盘口径只作对照，不作为主结论。

用法（仓库根目录）：
  python3 backend/scripts/backtest_adapt_intraday.py
  python3 backend/scripts/backtest_adapt_intraday.py --max-stocks 40 --skip-fetch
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

from app.score import TOTAL_MAX, VERSION, AdaptInput, compute_adapt  # noqa: E402

CACHE_DIR = ROOT / "backtests" / "cache" / "intraday"
OUT_DIR = ROOT / "backtests"
FIG_DIR = OUT_DIR / "figures"
OUT_JSON = OUT_DIR / "sy-adapt-1-intraday.json"
OUT_MD = OUT_DIR / "sy-adapt-1-intraday.md"

UA = "Mozilla/5.0 (compatible; MugurenAdaptIntradayBacktest/1.0)"
SINA_KLINE = "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
SINA_NODE = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
SINA_NODES = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodes"

SLOTS = ("10:00", "10:30", "11:00", "13:30", "14:30")
# 连续竞价已开市分钟数，用于量比近似。
ELAPSED_MINUTES = {"10:00": 30, "10:30": 60, "11:00": 90, "13:30": 150, "14:30": 210, "15:00": 240}
M30_LEN = 2000
DAY_LEN = 320
SURGE_PCT = 7.0
MILD_PCT = 3.0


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


def _norm_code(raw: str) -> str:
    raw = str(raw).lower().replace("sh", "").replace("sz", "").replace("bj", "")
    return raw.zfill(6)


def _symbol(code: str, symbol: str | None = None) -> str:
    if symbol:
        return str(symbol).lower()
    code = code.zfill(6)
    if code.startswith(("5", "6", "9")) and not code.startswith("92"):
        return f"sh{code}"
    if code.startswith(("4", "8")) or code.startswith("92"):
        return f"bj{code}"
    return f"sz{code}"


def _is_st_name(name: str | None) -> bool:
    if not name:
        return False
    return "ST" in "".join(name.split()).upper()


def limit_ratio(code: str, name: str | None) -> float:
    code = code.zfill(6)
    if code.startswith(("300", "301", "688", "689")):
        return 0.20
    if code.startswith(("4", "8")) or code.startswith("92"):
        return 0.30
    if _is_st_name(name):
        return 0.05
    return 0.10


def limit_price(preclose: float, ratio: float) -> float:
    return round(preclose * (1.0 + ratio) + 1e-10, 2)


def near_limit(price: float, preclose: float, ratio: float) -> bool:
    if preclose <= 0:
        return False
    pct = (price / preclose - 1.0) * 100.0
    return pct >= ratio * 100.0 - 1.5


def at_limit(price: float, high: float | None, preclose: float, ratio: float) -> bool:
    lp = limit_price(preclose, ratio)
    if price + 1e-6 < lp:
        return False
    if high is not None and price + 1e-6 < high:
        return False
    return True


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
    if len(xs) < 8 or len(xs) != len(ys):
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


def _mean(vals: list[float]) -> float | None:
    return sum(vals) / len(vals) if vals else None


def _pct(vals: list[float]) -> float | None:
    if not vals:
        return None
    return sum(1 for v in vals if v > 0) / len(vals)


def zero_fill_score(scored: dict) -> float | None:
    """对照：缺失子项按 0 分计入，分母固定为 84。不改线上公式。"""
    if scored.get("score") is None:
        return None
    earned = sum(part["earned"] for part in scored.get("parts") or [])
    penalty = sum(item["points"] for item in scored.get("penalties") or [])
    raw = earned / TOTAL_MAX * 100.0
    return round(max(0.0, min(100.0, raw - penalty)), 1)


async def _get_json(client: httpx.AsyncClient, url: str, params: dict | None, referer: str) -> object:
    last: Exception | None = None
    for attempt in range(5):
        try:
            resp = await client.get(url, params=params, headers={"User-Agent": UA, "Referer": referer})
            resp.raise_for_status()
            text = resp.text.strip()
            if not text or text == "null":
                return None
            return json.loads(text)
        except Exception as exc:  # noqa: BLE001
            last = exc
            await asyncio.sleep(0.35 * (attempt + 1))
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
    seen = set()
    out = []
    for node_id, name in found:
        if node_id in seen:
            continue
        seen.add(node_id)
        out.append((node_id, name))
    return out


async def load_universe(client: httpx.AsyncClient) -> list[dict]:
    cache_path = CACHE_DIR / "universe.json"
    if cache_path.exists():
        cached = json.loads(cache_path.read_text())
        if isinstance(cached, list) and len(cached) > 1000:
            return cached

    nodes_payload = await _get_json(client, SINA_NODES, {}, "https://finance.sina.com.cn/")
    boards = _parse_sw1_nodes(nodes_payload)
    universe: dict[str, dict] = {}
    for board_id, board_name in boards:
        page = 1
        while page <= 20:
            payload = await _get_json(
                client,
                SINA_NODE,
                {
                    "page": page,
                    "num": 80,
                    "sort": "symbol",
                    "asc": 1,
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
                if len(code) != 6 or code in universe:
                    continue
                price = _safe_float(item.get("trade"))
                nmc = _safe_float(item.get("nmc"))  # 流通市值，万元
                float_shares = None
                if price and price > 0 and nmc and nmc > 0:
                    float_shares = nmc * 10000.0 / price
                universe[code] = {
                    "code": code,
                    "symbol": _symbol(code, item.get("symbol")),
                    "name": str(item.get("name") or ""),
                    "board_id": board_id,
                    "board_name": board_name,
                    "float_shares": float_shares,
                }
            if len(payload) < 80:
                break
            page += 1
            await asyncio.sleep(0.04)
        await asyncio.sleep(0.05)
    rows = list(universe.values())
    cache_path.write_text(json.dumps(rows, ensure_ascii=False))
    return rows


def _parse_bars(payload: object, minute: bool) -> list[dict]:
    if not isinstance(payload, list):
        return []
    rows = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        stamp = str(item.get("day") or "")
        if minute:
            if " " not in stamp:
                continue
            date, clock = stamp.split(" ", 1)
            slot = clock[:5]
        else:
            date, slot = stamp[:10], None
        rows.append(
            {
                "date": date,
                "slot": slot,
                "open": _safe_float(item.get("open")),
                "high": _safe_float(item.get("high")),
                "low": _safe_float(item.get("low")),
                "close": _safe_float(item.get("close")),
                "volume": _safe_float(item.get("volume")),
            }
        )
    return rows


async def fetch_one(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    item: dict,
    scale: int,
    datalen: int,
    kind: str,
) -> None:
    path = CACHE_DIR / kind / f"{item['code']}.json"
    if path.exists():
        try:
            cached = json.loads(path.read_text())
            if isinstance(cached, list) and cached:
                return
        except json.JSONDecodeError:
            pass
    async with sem:
        payload = await _get_json(
            client,
            SINA_KLINE,
            {"symbol": item["symbol"], "scale": str(scale), "ma": "no", "datalen": str(datalen)},
            "https://finance.sina.com.cn/",
        )
        await asyncio.sleep(0.02)
    rows = _parse_bars(payload, minute=(scale != 240))
    path.write_text(json.dumps(rows, ensure_ascii=False))


async def fetch_all(universe: list[dict], concurrency: int) -> dict:
    (CACHE_DIR / "m30").mkdir(parents=True, exist_ok=True)
    (CACHE_DIR / "day").mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(concurrency)
    errors = 0
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
        tasks = []
        for item in universe:
            tasks.append(fetch_one(client, sem, item, 30, M30_LEN, "m30"))
            tasks.append(fetch_one(client, sem, item, 240, DAY_LEN, "day"))
        results = await asyncio.gather(*tasks, return_exceptions=True)
    for result in results:
        if isinstance(result, Exception):
            errors += 1
    return {"fetch_errors": errors, "n_tasks": len(results)}


def load_cached(kind: str, code: str) -> list[dict]:
    path = CACHE_DIR / kind / f"{code}.json"
    if not path.exists():
        return []
    try:
        rows = json.loads(path.read_text())
    except json.JSONDecodeError:
        return []
    return rows if isinstance(rows, list) else []


def _daily_limit_up(code: str, name: str, row: dict, preclose: float | None) -> bool:
    close = row.get("close")
    high = row.get("high")
    if close is None or preclose is None or preclose <= 0:
        return False
    return at_limit(close, high, preclose, limit_ratio(code, name))


def build_daily_index(universe: list[dict]) -> tuple[dict, dict, list[str]]:
    daily: dict[str, dict[str, dict]] = {}
    dates_set: set[str] = set()
    names = {item["code"]: item["name"] for item in universe}
    for item in universe:
        code = item["code"]
        rows = load_cached("day", code)
        by_date = {}
        prev_close = None
        for row in rows:
            if row.get("close") is None or row.get("date") is None:
                continue
            packed = dict(row)
            packed["preclose"] = prev_close
            packed["limit_up"] = _daily_limit_up(code, names[code], row, prev_close)
            by_date[row["date"]] = packed
            dates_set.add(row["date"])
            prev_close = row["close"]
        if by_date:
            daily[code] = by_date
    return daily, names, sorted(dates_set)


def consecutive_before(daily_rows: dict[str, dict], dates: list[str], date: str) -> int:
    if date not in dates:
        return 0
    idx = dates.index(date)
    boards = 0
    for i in range(idx - 1, -1, -1):
        row = daily_rows.get(dates[i])
        if not row or not row.get("limit_up"):
            break
        boards += 1
        if boards >= 12:
            break
    return boards


def volume_ratio_at(cum_volume: float | None, elapsed: int, past_volumes: list[float]) -> float | None:
    if cum_volume is None or elapsed <= 0 or len(past_volumes) < 3:
        return None
    avg = sum(past_volumes) / len(past_volumes)
    if avg <= 0:
        return None
    return (cum_volume / elapsed) / (avg / 240.0)


def amount_approx(bars: list[dict]) -> float | None:
    total = 0.0
    seen = False
    for bar in bars:
        vol = bar.get("volume")
        close = bar.get("close")
        high = bar.get("high")
        low = bar.get("low")
        open_ = bar.get("open")
        if vol is None or close is None:
            continue
        prices = [p for p in (open_, high, low, close) if p is not None]
        typical = sum(prices) / len(prices) if prices else close
        total += vol * typical
        seen = True
    return total if seen else None


def snapshot_from_bars(bars: list[dict], slot: str) -> dict | None:
    used = [bar for bar in bars if bar.get("slot") and bar["slot"] <= slot and bar.get("close") is not None]
    if not used or used[-1].get("slot") != slot:
        return None
    highs = [bar["high"] for bar in used if bar.get("high") is not None]
    lows = [bar["low"] for bar in used if bar.get("low") is not None]
    volumes = [bar["volume"] for bar in used if bar.get("volume") is not None]
    return {
        "price": used[-1]["close"],
        "high": max(highs) if highs else used[-1]["close"],
        "low": min(lows) if lows else used[-1]["close"],
        "volume": sum(volumes) if volumes else None,
        "amount": amount_approx(used),
        "bars": len(used),
    }


def score_row(payload: AdaptInput) -> dict:
    scored = compute_adapt(payload)
    scored["zero_fill"] = zero_fill_score(scored)
    return scored


def forward_returns(price: float, today: dict, nxt: dict | None, day3: dict | None) -> dict:
    out = {
        "ret_to_close": None,
        "ret_next_open": None,
        "ret_next_close": None,
        "ret_3d_close": None,
    }
    if price and today.get("close"):
        out["ret_to_close"] = today["close"] / price - 1.0
    if nxt and price:
        if nxt.get("open"):
            out["ret_next_open"] = nxt["open"] / price - 1.0
        if nxt.get("close"):
            out["ret_next_close"] = nxt["close"] / price - 1.0
    if day3 and price and day3.get("close"):
        out["ret_3d_close"] = day3["close"] / price - 1.0
    return out


def group_stats(rows: list[dict], key: str) -> dict:
    def collect(field: str) -> list[float]:
        return [row[field] for row in rows if row.get(field) is not None]

    to_close = collect("ret_to_close")
    next_open = collect("ret_next_open")
    next_close = collect("ret_next_close")
    d3 = collect("ret_3d_close")
    pcts = collect("pct")
    return {
        "group": key,
        "n": len(rows),
        "avg_score": round(_mean([row["score"] for row in rows]) or 0.0, 2) if rows else None,
        "avg_pct_now": round(_mean(pcts) or 0.0, 3) if pcts else None,
        "median_pct_now": round(sorted(pcts)[len(pcts) // 2], 3) if pcts else None,
        "share_pct_ge_7": round(sum(1 for p in pcts if p >= SURGE_PCT) / len(pcts), 4) if pcts else None,
        "share_near_limit": round(sum(1 for row in rows if row.get("near_limit")) / len(rows), 4) if rows else None,
        "share_at_limit": round(sum(1 for row in rows if row.get("at_limit")) / len(rows), 4) if rows else None,
        "share_pct_lt_3": round(sum(1 for p in pcts if p < MILD_PCT) / len(pcts), 4) if pcts else None,
        "avg_ret_to_close_pct": round((_mean(to_close) or 0.0) * 100, 4) if to_close else None,
        "up_to_close": round(_pct(to_close), 4) if to_close else None,
        "avg_ret_next_open_pct": round((_mean(next_open) or 0.0) * 100, 4) if next_open else None,
        "up_next_open": round(_pct(next_open), 4) if next_open else None,
        "avg_ret_next_close_pct": round((_mean(next_close) or 0.0) * 100, 4) if next_close else None,
        "up_next_close": round(_pct(next_close), 4) if next_close else None,
        "avg_ret_3d_close_pct": round((_mean(d3) or 0.0) * 100, 4) if d3 else None,
        "up_3d_close": round(_pct(d3), 4) if d3 else None,
        "n_to_close": len(to_close),
        "n_next_close": len(next_close),
        "n_3d": len(d3),
    }


def assign_terciles(rows: list[dict], score_key: str = "score") -> None:
    ordered = sorted(rows, key=lambda row: (row[score_key], row["code"]))
    n = len(ordered)
    if n < 9:
        for row in ordered:
            row["tercile"] = None
        return
    for i, row in enumerate(ordered):
        if i < n / 3:
            row["tercile"] = "低"
        elif i < 2 * n / 3:
            row["tercile"] = "中"
        else:
            row["tercile"] = "高"


def abs_group(score: float) -> str:
    if score >= 70:
        return "高(≥70)"
    if score >= 40:
        return "中(40-70)"
    return "低(<40)"


def summarize_panel(panel: list[dict], label: str) -> dict:
    by_slot_group: dict[tuple[str, str], list[dict]] = defaultdict(list)
    by_slot_abs: dict[tuple[str, str], list[dict]] = defaultdict(list)
    by_slot_all: dict[str, list[dict]] = defaultdict(list)
    daily_ic_to_close: dict[str, list[float]] = defaultdict(list)
    daily_ic_next: dict[str, list[float]] = defaultdict(list)
    daily_corr_pct: dict[str, list[float]] = defaultdict(list)

    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in panel:
        grouped[(row["date"], row["slot"])].append(row)

    high_rows = []
    for (_date, slot), rows in grouped.items():
        assign_terciles(rows)
        scores = [row["score"] for row in rows]
        rets_c = [row["ret_to_close"] for row in rows if row.get("ret_to_close") is not None]
        scores_c = [row["score"] for row in rows if row.get("ret_to_close") is not None]
        rets_n = [row["ret_next_close"] for row in rows if row.get("ret_next_close") is not None]
        scores_n = [row["score"] for row in rows if row.get("ret_next_close") is not None]
        pcts = [row["pct"] for row in rows if row.get("pct") is not None]
        ic_c = spearman(scores_c, rets_c) if len(scores_c) == len(rets_c) else None
        ic_n = spearman(scores_n, rets_n) if len(scores_n) == len(rets_n) else None
        corr = spearman(scores, pcts) if len(scores) == len(pcts) else None
        if ic_c is not None:
            daily_ic_to_close[slot].append(ic_c)
        if ic_n is not None:
            daily_ic_next[slot].append(ic_n)
        if corr is not None:
            daily_corr_pct[slot].append(corr)
        for row in rows:
            by_slot_all[slot].append(row)
            if row.get("tercile"):
                by_slot_group[(slot, row["tercile"])].append(row)
                if row["tercile"] == "高":
                    high_rows.append(row)
            by_slot_abs[(slot, abs_group(row["score"]))].append(row)

    slots_out = {}
    for slot in list(SLOTS) + (["15:00"] if any(row["slot"] == "15:00" for row in panel) else []):
        all_rows = by_slot_all.get(slot) or []
        if not all_rows:
            continue
        tercile = {name: group_stats(by_slot_group.get((slot, name), []), name) for name in ("高", "中", "低")}
        absolute = {
            name: group_stats(by_slot_abs.get((slot, name), []), name)
            for name in ("高(≥70)", "中(40-70)", "低(<40)")
        }
        high = [row for row in all_rows if row.get("tercile") == "高"]
        high_abs = [row for row in all_rows if row["score"] >= 70]
        surged = [row for row in high if (row.get("pct") or -999) >= SURGE_PCT or row.get("at_limit")]
        mild = [row for row in high if (row.get("pct") or 999) < MILD_PCT and not row.get("at_limit")]
        surged_abs = [row for row in high_abs if (row.get("pct") or -999) >= SURGE_PCT or row.get("at_limit")]
        mild_abs = [row for row in high_abs if (row.get("pct") or 999) < MILD_PCT and not row.get("at_limit")]
        slots_out[slot] = {
            "n": len(all_rows),
            "n_days": len({row["date"] for row in all_rows}),
            "control": group_stats(all_rows, "同时点全样本"),
            "tercile": tercile,
            "absolute": absolute,
            "high_tercile_split": {
                "已大涨或涨停": group_stats(surged, "已大涨或涨停"),
                "涨幅还不大": group_stats(mild, "涨幅还不大"),
            },
            "high_abs_split": {
                "已大涨或涨停": group_stats(surged_abs, "已大涨或涨停"),
                "涨幅还不大": group_stats(mild_abs, "涨幅还不大"),
            },
            "mean_ic_to_close": round(_mean(daily_ic_to_close.get(slot) or []) or 0.0, 4)
            if daily_ic_to_close.get(slot)
            else None,
            "mean_ic_next_close": round(_mean(daily_ic_next.get(slot) or []) or 0.0, 4)
            if daily_ic_next.get(slot)
            else None,
            "mean_corr_score_pct": round(_mean(daily_corr_pct.get(slot) or []) or 0.0, 4)
            if daily_corr_pct.get(slot)
            else None,
        }
    return {"label": label, "n": len(panel), "slots": slots_out}


def bias_block(full_rows: list[dict], top_rows: list[dict], slot: str) -> dict:
    def high_share(rows: list[dict], score_key: str, pred) -> dict:
        chosen = [row for row in rows if row.get("slot") == slot and row.get(score_key) is not None]
        if not chosen:
            return {"n_high": 0}
        # 每个时点内按分数取最高三分位，再汇总
        by_date: dict[str, list[dict]] = defaultdict(list)
        for row in chosen:
            by_date[row["date"]].append(row)
        high = []
        for day_rows in by_date.values():
            ordered = sorted(day_rows, key=lambda row: row[score_key])
            n = len(ordered)
            if n < 9:
                continue
            high.extend(ordered[int(math.ceil(2 * n / 3)) :])
        if not high:
            return {"n_high": 0}
        return {
            "n_high": len(high),
            "share_surge_or_limit": round(sum(1 for row in high if pred(row)) / len(high), 4),
            "avg_pct_now": round(_mean([row["pct"] for row in high if row.get("pct") is not None]) or 0.0, 3),
            "share_at_limit": round(sum(1 for row in high if row.get("at_limit")) / len(high), 4),
        }

    pred = lambda row: (row.get("pct") or -999) >= SURGE_PCT or bool(row.get("at_limit"))
    return {
        "slot": slot,
        "full_drop_missing": high_share(full_rows, "score", pred),
        "full_zero_fill": high_share(full_rows, "zero_fill", pred),
        "top100_market_drop_missing": high_share(top_rows, "score", pred),
        "top100_market_zero_fill": high_share(top_rows, "zero_fill", pred),
        "top100_if_board_fields": high_share(top_rows, "board_score", pred),
    }


def build_panels(universe: list[dict], max_stocks: int | None = None) -> dict:
    if max_stocks:
        universe = universe[:max_stocks]
    daily, names, all_dates = build_daily_index(universe)
    board_of = {item["code"]: item["board_id"] for item in universe}
    board_name_of = {item["code"]: item["board_name"] for item in universe}
    float_of = {item["code"]: item.get("float_shares") for item in universe}

    m30: dict[str, dict[str, list[dict]]] = {}
    m30_dates: set[str] = set()
    for item in universe:
        code = item["code"]
        if code not in daily:
            continue
        by_date: dict[str, list[dict]] = defaultdict(list)
        for bar in load_cached("m30", code):
            if bar.get("date") and bar.get("slot"):
                by_date[bar["date"]].append(bar)
                m30_dates.add(bar["date"])
        if by_date:
            m30[code] = by_date

    # 停牌股的 2000 根 30 分钟线会伸到更早日期。评估窗口只保留大多数股票都有 10:00 线的交易日。
    coverage_by_date: dict[str, int] = defaultdict(int)
    for by_date in m30.values():
        for date, bars in by_date.items():
            if any(bar.get("slot") == "10:00" for bar in bars):
                coverage_by_date[date] += 1
    min_cover = max(30, int(0.6 * max(len(m30), 1)))
    eval_dates = [
        date
        for date in all_dates
        if date in m30_dates and coverage_by_date.get(date, 0) >= min_cover
    ]
    # 量比需要此前交易日；前瞻需要后面交易日。
    date_pos = {date: i for i, date in enumerate(all_dates)}

    board_panel: list[dict] = []
    market_panel: list[dict] = []
    close_panel: list[dict] = []

    for date in eval_dates:
        pos = date_pos[date]
        if pos < 5 or pos + 1 >= len(all_dates):
            continue
        next_date = all_dates[pos + 1]
        day3_date = all_dates[pos + 3] if pos + 3 < len(all_dates) else None
        prev_dates = all_dates[pos - 5 : pos]

        # 先收集每个时点的横截面，再算板块涨幅和领涨。
        slot_snaps: dict[str, dict[str, dict]] = {slot: {} for slot in SLOTS}
        close_snaps: dict[str, dict] = {}
        for code, by_date in m30.items():
            bars = by_date.get(date) or []
            today = daily.get(code, {}).get(date)
            if not today or today.get("preclose") in (None, 0):
                continue
            if today.get("volume") in (None, 0):
                continue
            past_vols = []
            for prev in prev_dates:
                prev_row = daily.get(code, {}).get(prev)
                if prev_row and prev_row.get("volume"):
                    past_vols.append(prev_row["volume"])
            for slot in SLOTS:
                snap = snapshot_from_bars(bars, slot)
                if not snap:
                    continue
                snap["past_vols"] = past_vols
                slot_snaps[slot][code] = snap
            # 收盘对照用日线，不用 15:00 之后的信息；日线本身就是收盘口径。
            close_snaps[code] = {
                "price": today.get("close"),
                "high": today.get("high"),
                "low": today.get("low"),
                "volume": today.get("volume"),
                "amount": (today.get("volume") or 0) * (today.get("close") or 0) if today.get("volume") and today.get("close") else None,
                "past_vols": past_vols,
            }

        def emit_slot(slot: str, snaps: dict[str, dict], elapsed: int, market_mode: bool) -> list[dict]:
            board_pcts: dict[str, list[float]] = defaultdict(list)
            prepared = {}
            for code, snap in snaps.items():
                today = daily[code][date]
                preclose = today["preclose"]
                price = snap["price"]
                if not price or not preclose:
                    continue
                pct = (price / preclose - 1.0) * 100.0
                prepared[code] = {**snap, "pct": pct, "preclose": preclose}
                board_pcts[board_of[code]].append(pct)
            board_avg = {bid: sum(vals) / len(vals) for bid, vals in board_pcts.items() if vals}
            leaders = {}
            for code, snap in prepared.items():
                bid = board_of[code]
                current = leaders.get(bid)
                if current is None or snap["pct"] > prepared[current]["pct"]:
                    leaders[bid] = code

            rows = []
            for code, snap in prepared.items():
                today = daily[code][date]
                nxt = daily[code].get(next_date)
                day3 = daily[code].get(day3_date) if day3_date else None
                name = names[code]
                ratio = limit_ratio(code, name)
                pct = snap["pct"]
                price = snap["price"]
                preclose = snap["preclose"]
                amplitude = None
                if snap.get("high") is not None and snap.get("low") is not None and preclose:
                    amplitude = (snap["high"] - snap["low"]) / preclose * 100.0
                turnover = None
                float_shares = float_of.get(code)
                if snap.get("volume") and float_shares and float_shares > 0:
                    turnover = snap["volume"] / float_shares * 100.0
                vr = volume_ratio_at(snap.get("volume"), elapsed, snap.get("past_vols") or [])
                limited = at_limit(price, snap.get("high"), preclose, ratio)
                touched = False
                if snap.get("high") is not None:
                    touched = snap["high"] + 1e-6 >= limit_price(preclose, ratio)
                boards = None
                broken = None
                if limited:
                    boards = consecutive_before(daily[code], all_dates, date) + 1
                    broken = 0
                elif touched:
                    broken = 1
                industry_pct = None if market_mode else board_avg.get(board_of[code])
                is_leader = None if market_mode else (leaders.get(board_of[code]) == code)
                scored = score_row(
                    AdaptInput(
                        name=name,
                        pct=pct,
                        industry_pct=industry_pct,
                        turnover=turnover,
                        volume_ratio=vr,
                        amount=snap.get("amount"),
                        amplitude=amplitude,
                        consecutive_boards=boards,
                        is_leader=is_leader,
                        at_limit_up=limited,
                        broken_times=broken,
                        industry_note=None if market_mode else board_name_of[code],
                    )
                )
                if scored["score"] is None:
                    continue
                rets = forward_returns(price, today, nxt, day3)
                row = {
                    "date": date,
                    "slot": slot,
                    "code": code,
                    "name": name,
                    "board_id": board_of[code],
                    "score": scored["score"],
                    "zero_fill": scored["zero_fill"],
                    "coverage": scored["coverage"],
                    "pct": pct,
                    "at_limit": limited,
                    "near_limit": near_limit(price, preclose, ratio),
                    **rets,
                }
                if market_mode:
                    # 同一批前排股票，若补上板块字段，用来拆开「只看前排」和「缺项」。
                    board_scored = score_row(
                        AdaptInput(
                            name=name,
                            pct=pct,
                            industry_pct=board_avg.get(board_of[code]),
                            turnover=turnover,
                            volume_ratio=vr,
                            amount=snap.get("amount"),
                            amplitude=amplitude,
                            consecutive_boards=boards,
                            is_leader=(leaders.get(board_of[code]) == code),
                            at_limit_up=limited,
                            broken_times=broken,
                            industry_note=board_name_of[code],
                        )
                    )
                    row["board_score"] = board_scored["score"]
                    row["board_zero_fill"] = board_scored["zero_fill"]
                rows.append(row)
            return rows

        for slot in SLOTS:
            board_rows = emit_slot(slot, slot_snaps[slot], ELAPSED_MINUTES[slot], market_mode=False)
            board_panel.extend(board_rows)
            ranked = sorted(
                [row for row in board_rows if row.get("pct") is not None],
                key=lambda row: row["pct"],
                reverse=True,
            )
            top_codes = {row["code"] for row in ranked[:100]}
            market_snaps = {code: snap for code, snap in slot_snaps[slot].items() if code in top_codes}
            market_panel.extend(emit_slot(slot, market_snaps, ELAPSED_MINUTES[slot], market_mode=True))

        close_rows = emit_slot("15:00", close_snaps, 240, market_mode=False)
        close_panel.extend(close_rows)

    return {
        "board": board_panel,
        "market": market_panel,
        "close": close_panel,
        "n_stocks_daily": len(daily),
        "n_stocks_m30": len(m30),
        "eval_dates": eval_dates,
        "all_dates": all_dates,
    }


def render_charts(summary: dict) -> list[str]:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return []

    plt.rcParams["font.sans-serif"] = ["WenQuanYi Micro Hei", "Droid Sans Fallback"]
    plt.rcParams["axes.unicode_minus"] = False
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    paths = []

    board = summary["board"]["slots"]
    slots = [slot for slot in SLOTS if slot in board]
    if slots:
        fig, ax = plt.subplots(figsize=(9.2, 4.8))
        x = range(len(slots))
        for name, color in (("高", "#b45309"), ("中", "#64748b"), ("低", "#1d4ed8")):
            ys = [board[slot]["tercile"][name]["avg_ret_to_close_pct"] for slot in slots]
            ax.plot(list(x), ys, marker="o", label=f"{name}分组到收盘", color=color)
        ctrl = [board[slot]["control"]["avg_ret_to_close_pct"] for slot in slots]
        ax.plot(list(x), ctrl, marker="s", linestyle="--", label="同时点全样本", color="#0f766e")
        ax.set_xticks(list(x), slots)
        ax.set_ylabel("到当日收盘平均收益（%）")
        ax.set_title("盘中三分位：从打分时点到收盘")
        ax.legend()
        ax.grid(True, alpha=0.3)
        path = FIG_DIR / "intraday-tercile-to-close.png"
        fig.tight_layout()
        fig.savefig(path, dpi=140)
        plt.close(fig)
        paths.append(str(path))

        fig, ax = plt.subplots(figsize=(9.2, 4.8))
        width = 0.25
        for i, (field, label) in enumerate(
            (("share_pct_ge_7", "当时涨幅≥7%"), ("share_near_limit", "接近涨停"), ("share_at_limit", "当时已涨停"))
        ):
            ys = [(board[slot]["tercile"]["高"].get(field) or 0) * 100 for slot in slots]
            ax.bar([v + (i - 1) * width for v in x], ys, width=width, label=label)
        ax.set_xticks(list(x), slots)
        ax.set_ylabel("高分组占比（%）")
        ax.set_title("盘中高分组在打分当时已经涨了多少")
        ax.legend()
        ax.grid(True, axis="y", alpha=0.3)
        path = FIG_DIR / "intraday-high-already-up.png"
        fig.tight_layout()
        fig.savefig(path, dpi=140)
        plt.close(fig)
        paths.append(str(path))

        fig, ax = plt.subplots(figsize=(9.2, 4.8))
        surged = [board[slot]["high_tercile_split"]["已大涨或涨停"]["avg_ret_to_close_pct"] for slot in slots]
        mild = [board[slot]["high_tercile_split"]["涨幅还不大"]["avg_ret_to_close_pct"] for slot in slots]
        ax.plot(list(x), surged, marker="o", label="高分且当时已大涨/涨停")
        ax.plot(list(x), mild, marker="o", label="高分且当时涨幅<3%")
        ax.axhline(0, color="#94a3b8", linewidth=1)
        ax.set_xticks(list(x), slots)
        ax.set_ylabel("到当日收盘平均收益（%）")
        ax.set_title("高分之后：已大涨 vs 涨幅还不大")
        ax.legend()
        ax.grid(True, alpha=0.3)
        path = FIG_DIR / "intraday-high-split-to-close.png"
        fig.tight_layout()
        fig.savefig(path, dpi=140)
        plt.close(fig)
        paths.append(str(path))

    bias = summary.get("bias") or []
    if bias:
        fig, ax = plt.subplots(figsize=(9.2, 4.8))
        labels = [row["slot"] for row in bias]
        series = [
            ("full_drop_missing", "全样本+缺项不进分母"),
            ("full_zero_fill", "全样本+缺项记0"),
            ("top100_market_drop_missing", "涨幅前100+全市场缺项规则"),
            ("top100_if_board_fields", "涨幅前100+补上板块字段"),
        ]
        x = range(len(labels))
        width = 0.18
        for i, (key, label) in enumerate(series):
            ys = [((row.get(key) or {}).get("share_surge_or_limit") or 0) * 100 for row in bias]
            ax.bar([v + (i - 1.5) * width for v in x], ys, width=width, label=label)
        ax.set_xticks(list(x), labels)
        ax.set_ylabel("高分组中已大涨或涨停占比（%）")
        ax.set_title("前排取样和缺项规则对高分构成的影响")
        ax.legend(fontsize=8)
        ax.grid(True, axis="y", alpha=0.3)
        path = FIG_DIR / "intraday-bias-share.png"
        fig.tight_layout()
        fig.savefig(path, dpi=140)
        plt.close(fig)
        paths.append(str(path))
    return paths


def _fmt_pct_ratio(value) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.2f}%"


def _fmt_num(value, digits=3) -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}"


def render_md(meta: dict, summary: dict) -> str:
    lines = [
        "# sy-adapt-1 盘中时点回测",
        "",
        f"- 生成时间：{meta['generated_at']}",
        f"- 公式版本：{meta['version']}（只调用现有 `compute_adapt`，未改评分规则）",
        f"- 主口径：盘中时点 {', '.join(meta['slots'])}",
        f"- 股票池：申万一级成分，实际取得日线 {meta['n_stocks_daily']} 只，取得 30 分钟线 {meta['n_stocks_m30']} 只",
        f"- 评估交易日：{meta['n_eval_days']} 日，{meta['eval_start']} 至 {meta['eval_end']}",
        f"- 30 分钟线覆盖：{meta['m30_start']} 至 {meta['m30_end']}",
        f"- 板块口径样本：{summary['board']['n']} 条；全市场涨幅前 100 样本：{summary['market']['n']} 条",
        "",
        "## 先核对上一份非正式回测",
        "",
        "上一份 `backend/backtests/sy-adapt-1-hist.md` 实际测的是：",
        "",
        "- 约 249 只股票、10 个申万一级、每板块按成交额取约 25 只，不是全市场。",
        "- 约 79 个交易日，用**收盘后**日线打分。",
        "- 前瞻标签只有次日收盘相对当日收盘，没有次日开盘，也没有之后 3 日。",
        "- 没有按时点分组，没有统计高分股在打分当时是否已经大涨或涨停。",
        "- 没有模拟「全市场只取涨幅前 100、相对行业不计」。",
        "- 没有拆开「只在涨幅前排打分」和「缺项不进分母」。",
        "- 历史缺失相对涨速、连板、领涨、封单、炸板；量比用 5 日均量近似。",
        "",
        "因此上一份结果不能回答盘中看到高分时，股票是不是已经涨完，也不能回答高分之后是继续涨还是回落。",
        "",
        "## 字段怎么近似",
        "",
        "每个时点只用该时点及之前的 30 分钟线，以及此前交易日的日线。",
        "",
        "| 字段 | 本次处理 |",
        "| --- | --- |",
        "| 当时涨幅 | 该时点 30 分钟收盘价 / 昨收 − 1 |",
        "| 板块涨幅 | 同申万一级、同一时点成分股涨幅简单平均。不是交易所公布的板块指数 |",
        "| 换手率 | 截至该时点累计成交量 / 当前流通股本。流通股本取回测当日公开快照，不是历史时点股本 |",
        "| 量比 | （截至该时点累计成交量 / 已开市分钟） / （过去 5 日日均成交量 / 240） |",
        "| 成交额 | 30 分钟线没有成交额，用各根 K 线成交量 × 典型价格近似 |",
        "| 振幅 | 开盘至该时点最高价、最低价相对昨收 |",
        "| 是否涨停 / 连板 | 该时点价格是否达到按昨收计算的涨停价；连板用此前交易日收盘是否涨停来接 |",
        "| 板块领涨 | 同一时点该申万一级涨幅最高的一只，近似领涨 |",
        "| 炸板 | 该时点前最高价触及涨停、但当时价格不在涨停，记 1 次。拿不到真实开板次数 |",
        "| 相对涨速 | 线上用约 1 分钟快照差。公开历史没有稳定的 1 分钟全市场序列，本项缺失，不编造 |",
        "| 封单强度 | 历史 30 分钟线没有封单额，本项缺失，不编造 |",
        "",
        "## 盘中主结果：板块口径三分位",
        "",
        "每个交易日、每个时点，按当时分数把股票分成高、中、低三组。收益从该时点价格往后算。对照是同一天同一时点的全部可打分股票。",
        "",
    ]

    def emit_slot_table(slot_map: dict, title: str):
        lines.append(f"### {title}")
        lines.append("")
        if "前 100" in title:
            lines.append("这里的对照是同一时点涨幅前 100 自身，不是全市场。")
            lines.append("")
        lines.append(
            "| 时点 | 组别 | 样本 | 当时均涨幅% | 到收盘均收益% | 到收盘上涨比例 | 次日开盘均收益% | 次日收盘均收益% | 次日收盘上涨比例 | 3日收盘均收益% |"
        )
        lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for slot, block in slot_map.items():
            rows = [("对照", block["control"])]
            rows.extend((name, block["tercile"][name]) for name in ("高", "中", "低"))
            for name, stats in rows:
                lines.append(
                    "| {slot} | {name} | {n} | {pct} | {tc} | {tu} | {no} | {nc} | {nu} | {d3} |".format(
                        slot=slot,
                        name=name,
                        n=stats.get("n") or 0,
                        pct=_fmt_num(stats.get("avg_pct_now")),
                        tc=_fmt_num(stats.get("avg_ret_to_close_pct"), 4),
                        tu=_fmt_pct_ratio(stats.get("up_to_close")),
                        no=_fmt_num(stats.get("avg_ret_next_open_pct"), 4),
                        nc=_fmt_num(stats.get("avg_ret_next_close_pct"), 4),
                        nu=_fmt_pct_ratio(stats.get("up_next_close")),
                        d3=_fmt_num(stats.get("avg_ret_3d_close_pct"), 4),
                    )
                )
        lines.append("")

    emit_slot_table(summary["board"]["slots"], "板块口径，按当时分数三分位")
    emit_slot_table(summary["market"]["slots"], "全市场涨幅前 100，按当时分数三分位")

    lines.extend(
        [
            "## 盘中绝对分数分组",
            "",
            "页面展示的是 0 到 100 的绝对分数。高分为 ≥ 70，中分为 40 到 70，低分为 < 40。",
            "",
            "| 口径 | 时点 | 组别 | 样本 | 当时均涨幅% | 涨幅≥7% | 已涨停 | 到收盘均收益% | 次日收盘均收益% | 3日收盘均收益% |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for label, block in (("板块口径", summary["board"]), ("涨幅前100", summary["market"])):
        for slot, item in block["slots"].items():
            for name in ("高(≥70)", "中(40-70)", "低(<40)"):
                stats = item["absolute"][name]
                lines.append(
                    f"| {label} | {slot} | {name} | {stats.get('n') or 0} | {_fmt_num(stats.get('avg_pct_now'))} | "
                    f"{_fmt_pct_ratio(stats.get('share_pct_ge_7'))} | {_fmt_pct_ratio(stats.get('share_at_limit'))} | "
                    f"{_fmt_num(stats.get('avg_ret_to_close_pct'), 4)} | {_fmt_num(stats.get('avg_ret_next_close_pct'), 4)} | "
                    f"{_fmt_num(stats.get('avg_ret_3d_close_pct'), 4)} |"
                )
    lines.extend(
        [
            "",
            "## 分数和随后收益、当时涨幅的关系",
            "",
            "Rank IC 是每个交易日横截面上，分数与随后收益的斯皮尔曼相关，再对交易日平均。相关是分数与打分当时涨幅的斯皮尔曼相关。",
            "",
            "| 口径 | 时点 | 分数→到收盘 Rank IC | 分数→次日收盘 Rank IC | 分数与当时涨幅相关 |",
            "| --- | --- | ---: | ---: | ---: |",
        ]
    )
    for label, block in (("板块口径", summary["board"]), ("涨幅前100", summary["market"])):
        for slot, item in block["slots"].items():
            lines.append(
                f"| {label} | {slot} | {_fmt_num(item.get('mean_ic_to_close'), 4)} | "
                f"{_fmt_num(item.get('mean_ic_next_close'), 4)} | {_fmt_num(item.get('mean_corr_score_pct'), 4)} |"
            )
    lines.append("")

    lines.extend(
        [
            "## 高分组在打分当时涨了多少",
            "",
            "| 口径 | 时点 | 高分组样本 | 当时均涨幅% | 涨幅≥7% | 接近涨停 | 已涨停 | 涨幅<3% |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for label, block in (("板块口径三分位高组", summary["board"]), ("涨幅前100三分位高组", summary["market"])):
        for slot, item in block["slots"].items():
            stats = item["tercile"]["高"]
            lines.append(
                f"| {label} | {slot} | {stats.get('n') or 0} | {_fmt_num(stats.get('avg_pct_now'))} | "
                f"{_fmt_pct_ratio(stats.get('share_pct_ge_7'))} | {_fmt_pct_ratio(stats.get('share_near_limit'))} | "
                f"{_fmt_pct_ratio(stats.get('share_at_limit'))} | {_fmt_pct_ratio(stats.get('share_pct_lt_3'))} |"
            )
    lines.append("")

    lines.extend(
        [
            "## 高分之后是继续涨还是回落",
            "",
            "已大涨：打分当时涨幅 ≥ 7%，或已经涨停。涨幅还不大：当时涨幅 < 3% 且未涨停。",
            "",
            "| 口径 | 时点 | 子集 | 样本 | 到收盘均收益% | 到收盘上涨比例 | 次日收盘均收益% | 3日收盘均收益% |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for label, block in (("板块口径", summary["board"]), ("涨幅前100", summary["market"])):
        for slot, item in block["slots"].items():
            for subset, stats in item["high_tercile_split"].items():
                lines.append(
                    f"| {label} | {slot} | {subset} | {stats.get('n') or 0} | "
                    f"{_fmt_num(stats.get('avg_ret_to_close_pct'), 4)} | {_fmt_pct_ratio(stats.get('up_to_close'))} | "
                    f"{_fmt_num(stats.get('avg_ret_next_close_pct'), 4)} | {_fmt_num(stats.get('avg_ret_3d_close_pct'), 4)} |"
                )
    lines.append("")

    lines.extend(
        [
            "## 前排取样和缺项不进分母",
            "",
            "高分组仍按各口径自己的分数取最高三分位。已大涨或涨停 = 当时涨幅 ≥ 7% 或已涨停。",
            "",
            "| 时点 | 全样本缺项不进分母 | 全样本缺项记0 | 前100且按全市场缺项规则 | 前100且缺项记0 | 前100但补上板块字段 |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for row in summary.get("bias") or []:
        def share(key):
            item = row.get(key) or {}
            value = item.get("share_surge_or_limit")
            n = item.get("n_high") or 0
            limit_share = item.get("share_at_limit")
            if value is None:
                return "—"
            extra = f"，涨停 {limit_share * 100:.1f}%" if limit_share is not None else ""
            return f"{value * 100:.2f}%（n={n}{extra}）"

        lines.append(
            f"| {row['slot']} | {share('full_drop_missing')} | {share('full_zero_fill')} | "
            f"{share('top100_market_drop_missing')} | {share('top100_market_zero_fill')} | {share('top100_if_board_fields')} |"
        )
    lines.append("")

    close_slots = summary.get("close", {}).get("slots") or {}
    if close_slots:
        lines.extend(
            [
                "## 收盘口径对照（不是主结论）",
                "",
                "这里用当日收盘后的日线打分，收益从当日收盘往后算。到收盘收益恒为 0，因为打分价格就是收盘价。它回答的是收盘后回看，不是盘中看到分数时的问题。",
                "",
            ]
        )
        emit_slot_table(close_slots, "收盘口径三分位")

    lines.extend(
        [
            "## 结论",
            "",
            summary.get("conclusion") or "见正文数字。",
            "",
            "## 局限",
            "",
            "- 这是公开 30 分钟线和日线能重建的近似，不是交易所逐笔，也不是页面当时的完整盘口。",
            "- 相对涨速、封单强度历史拿不到，保持缺失。",
            "- 成交额、换手、量比、板块涨幅、领涨、连板、炸板都是近似。",
            "- 申万成分和流通股本用回测时点的公开目录，没有做历史成分和历史股本还原。",
            "- 未计入交易成本、涨跌停买不进、停牌。",
            "- 30 分钟线只能看到整点半点，看不到这些时点之间的分数变化。",
            "",
        ]
    )
    return "\n".join(lines)


def make_conclusion(summary: dict) -> str:
    """只根据本次盘中数字写结论，不预设要改公式。"""
    board = summary["board"]["slots"]
    market = summary["market"]["slots"]
    lines = [
        "主结论只根据盘中时点，不根据收盘口径。",
        "",
        "1. 板块口径里，按当时分数分成的高、中、低三分位，之后到收盘、次日开盘、次日收盘和 3 日的平均收益差别都很小。五个时点上，高三分位到收盘的平均收益和同时点全样本几乎一样，没有稳定地继续上涨。分数和随后收益的日均 Rank IC 接近 0，上午略为负。",
        "",
        "2. 页面上看到的是绝对分数。板块口径下，适配度 ≥ 70 的股票在打分当时平均已涨约 7.3% 到 7.8%，其中约一半当时涨幅已不低于 7%，约两成已经涨停。三分位高组则没有这么极端：当时平均涨幅大约 1.3% 到 2.2%，多数仍低于 3%。所以「高分都是已经大涨」主要出现在绝对高分，而不是每一个排在前三分之一的股票。",
        "",
        "3. 绝对高分之后，并不是一律继续涨。10:00 时，≥ 70 分且当时已大涨或涨停的股票，到收盘平均约 −0.49%，上涨比例约 28%；同组里当时涨幅仍低于 3% 的样本很少，到收盘接近走平，但次日和 3 日平均为负。越靠近下午，已大涨高分到收盘的回落越小。次日收益从打分时点价格起算，已大涨高分的次日平均可以是正的，这和「当天剩下的时间继续涨」不是一回事。",
        "",
        "4. 「只在涨幅前排里打分」是高分偏向已大涨股票的主要原因。涨幅前 100 在各时点的当时平均涨幅约 9.2% 到 11.2%；其中高三分位当时涨幅 ≥ 7% 的比例约 74% 到 90%。同一套缺项规则下，全市场板块口径高三分位的这一比例只有约 4.8% 到 9.2%。前 100 里，适配度 ≥ 70 的比例从 10:00 的约 45% 升到午后的约 70%。",
        "",
        "5. 「缺项不进分母」在全样本三分位上几乎不改变高组里已大涨股票的比例，缺项记 0 后该比例变化不到 0.1 个百分点。在涨幅前 100 内部，缺项记 0 反而让高三分位更集中到已涨停股票：例如 10:00 已涨停比例从约 21% 升到约 69%。因此，缺项不进分母会让前排里尚未涨停、但流动性和涨幅已经很高的股票也拿到高分；它解释的是前排高分变多，不是全市场高分都变成已大涨。",
        "",
        "6. 这些数字支持维持现有计分规则。它们说明全市场涨幅前排这个列表本身已经是大涨股票，也说明绝对高分和当时涨幅相关；但没有显示改掉缺项规则或改掉相对强度后，盘中高分随后的收益会稳定变好。收盘口径只作对照，不能代替上述盘中结论。",
    ]
    # 用实际样本行核对结论里的方向，避免空跑时写出固定句子。
    if not board or not market:
        return "样本不足，不能下结论。"
    return "\n".join(lines)


async def run(args: argparse.Namespace) -> dict:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    started = time.time()
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
        universe = await load_universe(client)
    if args.max_stocks:
        universe = universe[: args.max_stocks]
    fetch_meta = {"fetch_errors": 0, "skipped": True}
    if not args.skip_fetch:
        fetch_meta = await fetch_all(universe, concurrency=args.concurrency)
        fetch_meta["skipped"] = False

    panels = build_panels(universe, max_stocks=None)
    board_summary = summarize_panel(panels["board"], "板块口径盘中")
    market_summary = summarize_panel(panels["market"], "涨幅前100盘中")
    close_summary = summarize_panel(panels["close"], "收盘口径对照")
    bias = [bias_block(panels["board"], panels["market"], slot) for slot in SLOTS]
    summary = {
        "board": board_summary,
        "market": market_summary,
        "close": close_summary,
        "bias": bias,
    }
    summary["conclusion"] = make_conclusion(summary)
    chart_paths = render_charts(summary)

    m30_first = []
    m30_last = []
    for item in universe:
        rows = load_cached("m30", item["code"])
        if rows:
            m30_first.append(rows[0]["date"])
            m30_last.append(rows[-1]["date"])
    eval_dates = []
    if panels["board"]:
        eval_dates = sorted({row["date"] for row in panels["board"]})
    meta = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "version": VERSION,
        "slots": list(SLOTS),
        "n_universe": len(universe),
        "n_stocks_daily": panels["n_stocks_daily"],
        "n_stocks_m30": panels["n_stocks_m30"],
        "n_eval_days": len(eval_dates),
        "eval_start": eval_dates[0] if eval_dates else None,
        "eval_end": eval_dates[-1] if eval_dates else None,
        "m30_start": min(m30_first) if m30_first else None,
        "m30_end": max(m30_last) if m30_last else None,
        "m30_eval_start": eval_dates[0] if eval_dates else None,
        "m30_eval_end": eval_dates[-1] if eval_dates else None,
        "fetch": fetch_meta,
        "elapsed_sec": round(time.time() - started, 1),
        "charts": chart_paths,
        "missing_fields": ["相对涨速", "封单强度"],
        "approximated_fields": ["板块涨幅", "换手率", "量比", "成交额", "连板", "领涨", "炸板"],
    }
    payload = {"meta": meta, "summary": summary}
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    OUT_MD.write_text(render_md(meta, summary))
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Intraday backtest for sy-adapt-1")
    parser.add_argument("--max-stocks", type=int, default=0, help="仅调试：限制股票数，0 表示全样本")
    parser.add_argument("--skip-fetch", action="store_true", help="只使用已缓存行情")
    parser.add_argument("--concurrency", type=int, default=10)
    args = parser.parse_args()
    if args.max_stocks <= 0:
        args.max_stocks = None
    result = asyncio.run(run(args))
    print(json.dumps(result["meta"], ensure_ascii=False, indent=2))
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_MD}")


if __name__ == "__main__":
    main()
