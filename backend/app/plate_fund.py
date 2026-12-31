"""财联社板块主力净流入排行：直接展示净流入前 N 与净流出前 N，并支持点击联动成分股。

交易时段实时刷新，收盘后和休市日展示财联社最近一个交易日的板块主力资金榜。
点击板块时优先匹配已有的申万一级/二级或同花顺概念；匹配不上时直接拉取财联社板块成分股兜底。
"""

from __future__ import annotations

import asyncio
import os
import re

from app.cache import UpstreamError
from app.clock import now_sh, session_info
from app.parsers import is_st_name, market_of

CLS_PLATE_LIST = "https://x-quote.cls.cn/web_quote/plate/plate_list"
CLS_PLATE_STOCKS = "https://x-quote.cls.cn/web_quote/plate/stocks"
CLS_PLATE_INFO = "https://x-quote.cls.cn/web_quote/plate/info"
CLS_SOURCE = "财联社"
FUND_NOTE = "财联社主力净流入（超大单+大单）；盘中实时刷新，收盘后展示最近交易日榜单"
TOP_N = 20
CLS_MAX_MEMBERS = 200
YI = 100_000_000
KINDS = ("industry", "concept")
# 测试里关掉，避免单测启动时去拉财联社板块榜。
PLATE_FUND_AUTO = os.environ.get("MUGUREN_PLATE_FUND", "1") != "0"
_STOCK_CODE_RE = re.compile(r"(\d{6})")
_ASHARE_CODE_RE = re.compile(r"^[036489]\d{5}$")
_CONCEPT_SUFFIX_RE = re.compile(r"(?:概念股?|板块)$")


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


def _norm_name(text: str) -> str:
    return re.sub(r"\s+", "", text or "").upper()


def _strip_concept_suffix(text: str) -> str:
    norm = _norm_name(text)
    stripped = _CONCEPT_SUFFIX_RE.sub("", norm)
    return stripped or norm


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


def parse_cls_plate_stocks(payload: object, *, limit: int = CLS_MAX_MEMBERS) -> tuple[list[dict], bool]:
    if not isinstance(payload, dict):
        raise UpstreamError(CLS_SOURCE, "财联社板块成分无法解析")
    if payload.get("code") not in (200, "200", None) and payload.get("data") is None:
        raise UpstreamError(CLS_SOURCE, "财联社板块成分没有返回")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    raw_stocks = data.get("stocks") if isinstance(data, dict) else None
    if not isinstance(raw_stocks, list) or not raw_stocks:
        raise UpstreamError(CLS_SOURCE, "财联社该板块没有返回成分股")

    candidates: list[tuple[int, float, dict]] = []
    seen: set[str] = set()
    for item in raw_stocks:
        if not isinstance(item, dict):
            continue
        code_raw = str(item.get("secu_code") or "").strip()
        match = _STOCK_CODE_RE.search(code_raw)
        if not match:
            continue
        code = match.group(1)
        if not _ASHARE_CODE_RE.fullmatch(code) or code in seen:
            continue
        name = str(item.get("secu_name") or "").strip()
        if not name:
            continue
        seen.add(code)
        is_core = 1 if item.get("is_core") else 0
        change = _opt_float(item.get("change"))
        pct_val = None if change is None else round(change * 100, 2)
        price_val = _opt_float(item.get("last_px"))
        row = {
            "code": code,
            "name": name,
            "symbol": "",
            "price": price_val,
            "pct": pct_val,
            "change": None,
            "open": None,
            "high": None,
            "low": None,
            "prev_close": None,
            "amount": None,
            "turnover": None,
            "float_mv": _opt_float(item.get("cmc")),
            "total_mv": None,
            "amplitude": None,
            "vs_open": None,
            "volume_ratio": None,
            "time": "",
            "market": market_of(code),
            "st": is_st_name(name),
        }
        candidates.append((is_core, pct_val if pct_val is not None else -999.0, row))

    if not candidates:
        raise UpstreamError(CLS_SOURCE, "财联社该板块没有可用的 A 股成分")

    truncated = len(candidates) > limit
    if truncated:
        candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        candidates = candidates[:limit]
    return [item[2] for item in candidates], truncated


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


def _remember_cls_meta(hub, rows: list[dict]) -> None:
    board_meta = getattr(hub, "board_meta", None)
    if not isinstance(board_meta, dict):
        return
    for row in rows:
        code = row.get("code")
        if not code:
            continue
        leader = row.get("leader") or {}
        board_meta[code] = {
            "name": row.get("name") or code,
            "pct": row.get("pct"),
            "leader_code": leader.get("code") if isinstance(leader, dict) else None,
            "note": "财联社板块涨幅",
        }


async def _attach_board_targets(hub, kind: str, rows: list[dict]) -> list[dict]:
    """为财联社板块行匹配已有的申万/同花顺板块编号；匹配不上时保留财联社编号兜底。"""
    sw1_map: dict[str, tuple[str, str]] = {}
    sw2_map: dict[str, tuple[str, str]] = {}
    ths_exact: dict[str, tuple[str, str]] = {}
    ths_stripped: dict[str, tuple[str, str]] = {}

    board_meta = getattr(hub, "board_meta", None)
    if isinstance(board_meta, dict):
        for node_id, meta in board_meta.items():
            if not isinstance(meta, dict):
                continue
            name = str(meta.get("name") or "").strip()
            if not name:
                continue
            if node_id.startswith("sw1_"):
                sw1_map.setdefault(_norm_name(name), (node_id, name))
            elif node_id.startswith("sw2_"):
                sw2_map.setdefault(_norm_name(name), (node_id, name))
            elif node_id.startswith("ths_"):
                ths_exact.setdefault(_norm_name(name), (node_id, name))
                ths_stripped.setdefault(_strip_concept_suffix(name), (node_id, name))

    if kind == "industry":
        try:
            from app.market import _load_catalog

            catalog = await _load_catalog(hub)
            for item in catalog or []:
                node_id = str(item.get("id") or "")
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                if node_id.startswith("sw1_"):
                    sw1_map.setdefault(_norm_name(name), (node_id, name))
                elif node_id.startswith("sw2_"):
                    sw2_map.setdefault(_norm_name(name), (node_id, name))
        except Exception:
            pass
    elif kind == "concept":
        try:
            from app.market import _read_concept_board_snap

            snap = _read_concept_board_snap()
            if isinstance(snap, dict):
                for item in snap.get("items") or []:
                    node_id = str(item.get("id") or "")
                    name = str(item.get("name") or "").strip()
                    if node_id.startswith("ths_") and name:
                        ths_exact.setdefault(_norm_name(name), (node_id, name))
                        ths_stripped.setdefault(_strip_concept_suffix(name), (node_id, name))
        except Exception:
            pass

    enriched: list[dict] = []
    for row in rows:
        item = dict(row)
        norm = _norm_name(item["name"])
        matched: tuple[str, str, str, str] | None = None
        if kind == "industry":
            hit = sw1_map.get(norm) or sw2_map.get(norm)
            if hit:
                matched = (hit[0], "industry", hit[1], "sw")
        else:
            hit = ths_exact.get(norm) or ths_stripped.get(_strip_concept_suffix(item["name"]))
            if hit:
                matched = (hit[0], "concept", hit[1], "ths")

        if matched:
            item["board_id"], item["board_kind"], item["board_name"], item["board_source"] = matched
        else:
            item["board_id"] = item["code"]
            item["board_kind"] = kind
            item["board_name"] = item["name"]
            item["board_source"] = "cls"
        enriched.append(item)
    return enriched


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


async def fetch_cls_plate_members(hub, cls_code: str) -> tuple[list[dict], bool]:
    from app.market import _json

    payload = await _json(
        hub,
        CLS_PLATE_STOCKS,
        {"secu_code": cls_code},
        10,
        CLS_SOURCE,
    )
    return parse_cls_plate_stocks(payload)


async def ensure_cls_board_meta(hub, cls_code: str) -> None:
    board_meta = getattr(hub, "board_meta", None)
    if isinstance(board_meta, dict) and cls_code in board_meta:
        return
    try:
        from app.market import _json

        payload = await _json(hub, CLS_PLATE_INFO, {"secu_code": cls_code}, 6, CLS_SOURCE)
        data = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else {}
        name = str(data.get("secu_name") or "").strip()
        change = _opt_float(data.get("change"))
        if isinstance(board_meta, dict) and name:
            board_meta[cls_code] = {
                "name": name,
                "pct": None if change is None else round(change * 100, 2),
                "leader_code": None,
                "note": "财联社板块涨幅",
            }
    except Exception:
        return


async def get_plate_fund_flow(hub, kind: str = "industry") -> tuple[dict, bool]:
    wanted = kind if kind in KINDS else "industry"
    info = session_info()
    ttl = 20 if info["active"] else 120

    async def factory():
        rows = await fetch_plate_rows(hub, wanted)
        _remember_cls_meta(hub, rows)
        payload = board_payload(wanted, rows)
        payload["inflow"] = await _attach_board_targets(hub, wanted, payload["inflow"])
        payload["outflow"] = await _attach_board_targets(hub, wanted, payload["outflow"])
        return payload

    return await hub.store.fetch(f"plate_fund:{wanted}", ttl, factory, stale=600, prefer_stale=True)


async def plate_fund_loop(hub) -> None:
    """进程启动后轻预热一次默认的概念资金榜，避免首次切到资金页签等待。"""
    if not PLATE_FUND_AUTO:
        return
    try:
        await asyncio.wait_for(hub._warm_stop.wait(), timeout=1.0)
        return
    except asyncio.TimeoutError:
        pass
    try:
        await get_plate_fund_flow(hub, "concept")
    except Exception:
        return
