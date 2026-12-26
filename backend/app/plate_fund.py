"""财联社板块主力净流入排行：直接展示净流入前 N 与净流出前 N。

交易时段实时刷新，收盘后和休市日展示财联社最近一个交易日的板块主力资金榜。
"""

from __future__ import annotations

import asyncio
import os
import re

from app.cache import UpstreamError
from app.clock import now_sh, session_info

CLS_PLATE_LIST = "https://x-quote.cls.cn/web_quote/plate/plate_list"
CLS_SOURCE = "财联社"
FUND_NOTE = "财联社主力净流入（超大单+大单）；盘中实时刷新，收盘后展示最近交易日榜单"
TOP_N = 20
YI = 100_000_000
KINDS = ("industry", "concept")
# 测试里关掉，避免单测启动时去拉财联社板块榜。
PLATE_FUND_AUTO = os.environ.get("MUGUREN_PLATE_FUND", "1") != "0"
_STOCK_CODE_RE = re.compile(r"(\d{6})")


def _opt_float(raw: object) -> float | None:
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _opt_int(raw: object) -> int | None:
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _parse_leader(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("secu_name") or "").strip()
    code_raw = str(raw.get("secu_code") or "").strip()
    match = _STOCK_CODE_RE.search(code_raw)
    if not name or not match:
        return None
    change = _opt_float(raw.get("change"))
    return {
        "code": match.group(1),
        "name": name,
        "pct": None if change is None else round(change * 100, 2),
    }


def parse_plate_rows(payload: object) -> list[dict]:
    if not isinstance(payload, dict):
        raise UpstreamError(CLS_SOURCE, "板块资金榜无法解析")
    if payload.get("code") not in (200, "200", None) and payload.get("data") is None:
        raise UpstreamError(CLS_SOURCE, "板块资金榜没有返回")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    rows = data.get("plate_data") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise UpstreamError(CLS_SOURCE, "板块资金榜是空的")
    parsed: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get("secu_code") or "").strip()
        name = str(row.get("secu_name") or "").strip()
        net = _opt_float(row.get("main_fund_diff"))
        if not code or not name or net is None or code in seen:
            continue
        seen.add(code)
        change = _opt_float(row.get("change"))
        parsed.append(
            {
                "code": code,
                "name": name,
                "net": net,
                "net_yi": round(net / YI, 2),
                "pct": None if change is None else round(change * 100, 2),
                "up": _opt_int(row.get("limit_up")),
                "down": _opt_int(row.get("limit_down")),
                "limit_up": _opt_int(row.get("limit_up_num")),
                "limit_down": _opt_int(row.get("limit_down_num")),
                "leader": _parse_leader(row.get("first_stock")),
            }
        )
    if not parsed:
        raise UpstreamError(CLS_SOURCE, "板块资金榜没有可用的主力净流入")
    return parsed


def rank_top_bottom(rows: list[dict], n: int = TOP_N) -> tuple[list[dict], list[dict]]:
    ordered = sorted(rows, key=lambda item: item["net"], reverse=True)
    inflow = [row for row in ordered if row["net"] > 0][:n]
    outflow = [row for row in reversed(ordered) if row["net"] < 0][:n]
    return inflow, outflow


def summarize_rows(rows: list[dict]) -> dict:
    inflow_rows = [row for row in rows if row["net"] > 0]
    outflow_rows = [row for row in rows if row["net"] < 0]
    flat_count = len(rows) - len(inflow_rows) - len(outflow_rows)
    inflow_sum = sum(row["net"] for row in inflow_rows)
    outflow_sum = sum(row["net"] for row in outflow_rows)
    return {
        "total": len(rows),
        "inflow_count": len(inflow_rows),
        "outflow_count": len(outflow_rows),
        "flat_count": flat_count,
        "inflow_yi": round(inflow_sum / YI, 2),
        "outflow_yi": round(outflow_sum / YI, 2),
        "net_yi": round((inflow_sum + outflow_sum) / YI, 2),
    }


def board_payload(kind: str, rows: list[dict], *, top_n: int = TOP_N) -> dict:
    if kind not in KINDS:
        raise UpstreamError("参数", "板块资金只支持行业或概念")
    now = now_sh()
    inflow, outflow = rank_top_bottom(rows, top_n)
    return {
        "kind": kind,
        "date": now.date().isoformat(),
        "updated_at": now.isoformat(timespec="seconds"),
        "unit": "亿元",
        "source": CLS_SOURCE,
        "note": FUND_NOTE,
        "summary": summarize_rows(rows),
        "inflow": inflow,
        "outflow": outflow,
    }


async def fetch_plate_rows(hub, kind: str) -> list[dict]:
    from app.market import _json

    if kind not in KINDS:
        raise UpstreamError("参数", "板块资金只支持行业或概念")
    payload = await _json(
        hub,
        CLS_PLATE_LIST,
        {"type": kind, "way": "main_fund_diff", "page": 40, "rever": 1},
        8,
        CLS_SOURCE,
    )
    return parse_plate_rows(payload)


async def get_plate_fund_flow(hub, kind: str = "industry") -> tuple[dict, bool]:
    wanted = kind if kind in KINDS else "industry"
    info = session_info()
    ttl = 20 if info["active"] else 120

    async def factory():
        rows = await fetch_plate_rows(hub, wanted)
        return board_payload(wanted, rows)

    return await hub.store.fetch(f"plate_fund:{wanted}", ttl, factory, stale=600)


async def plate_fund_loop(hub) -> None:
    """进程启动后轻预热一次行业资金榜，避免首次切到资金页签等待。"""
    if not PLATE_FUND_AUTO:
        return
    try:
        await asyncio.wait_for(hub._warm_stop.wait(), timeout=1.0)
        return
    except asyncio.TimeoutError:
        pass
    try:
        await get_plate_fund_flow(hub, "industry")
    except Exception:
        return
