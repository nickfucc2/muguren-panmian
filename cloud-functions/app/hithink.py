"""同花顺官方金融数据（hithink / Financial-API）。

密钥只读环境变量 HITHINK_FINANCE_API_KEY。没配密钥时这里不会发请求，
调用方继续走原来的公开抓取。
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from app.cache import UpstreamError
from app.parsers import fnum, is_st_name, market_of, norm_code

HITHINK_BASE = "https://fuyao.aicubes.cn"
CATALOG_PATH = "/api/a-share-index/catalog/ths-index-list"
CONSTITUENTS_PATH = "/api/a-share-index/constituents/ths-stock-list"
HOT_PATH = "/api/a-share/special-data/hot-stock-list"
LHB_PATH = "/api/a-share/special-data/dragon-tiger-list"
LIMIT_UP_POOL_PATH = "/api/a-share/special-data/limit-up-pool"

CATALOG_TTL = 6 * 3600
CATALOG_STALE = 24 * 3600
MEMBERS_TTL = 30 * 60
MEMBERS_STALE = 6 * 3600
HOT_TTL = 5 * 60
HOT_STALE = 30 * 60
LHB_TTL = 10 * 60
LHB_STALE = 6 * 3600
LIMIT_UP_TTL = 60
LIMIT_UP_STALE = 15 * 60
LIMIT_UP_PAGE_SIZE = 200
LIMIT_UP_MAX_PAGES = 5
FAIL_COOLDOWN = 60
SHANGHAI = ZoneInfo("Asia/Shanghai")

_CODE_RE = re.compile(r"^\d{6}$")


def hithink_api_key() -> str | None:
    text = os.environ.get("HITHINK_FINANCE_API_KEY", "").strip()
    return text or None


def concept_catalog_params() -> dict:
    return {"tag": "cn_concept"}


def concept_constituent_params(thscode: str) -> dict:
    return {"thscode": thscode}


def hot_stock_params(limit: int) -> dict:
    # 默认 period=day 是 24 小时榜，和站内同花顺列对不上。
    size = min(max(int(limit), 1), 100)
    return {"period": "hour", "limit": size}


def lhb_params(trade_date: str | None = None) -> dict:
    params = {"board_type": "all"}
    if trade_date:
        params["date"] = trade_date
    return params


def shanghai_midnight_ms(trade_date: str | None) -> int | None:
    """官方涨停池的 date_ms 是上海时区当天 00:00:00 的毫秒戳。"""
    text = str(trade_date or "").strip().replace("-", "")
    if not re.fullmatch(r"\d{8}", text):
        return None
    stamp = datetime(int(text[0:4]), int(text[4:6]), int(text[6:8]), tzinfo=SHANGHAI)
    return int(stamp.timestamp() * 1000)


def limit_up_pool_params(trade_date: str | None = None, page: int = 1, size: int = LIMIT_UP_PAGE_SIZE) -> dict:
    params = {
        "page": max(int(page), 1),
        "size": min(max(int(size), 1), LIMIT_UP_PAGE_SIZE),
        "sort_field": "limit_up_time",
        "sort_dir": "asc",
    }
    date_ms = shanghai_midnight_ms(trade_date)
    if date_ms is not None:
        params["date_ms"] = date_ms
    return params


def official_limit_up_reasons(data: dict) -> dict[str, str]:
    """只取涨停原因。continue_day_text 可能是「2连板」，几天几板仍用东财 days/ct。"""
    items = data.get("item") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return {}
    reasons: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        code = _a_share_code(item) or norm_code(item.get("ticker"))
        if not code:
            continue
        reason = str(item.get("limit_up_reason") or "").strip()
        if reason and code not in reasons:
            reasons[code] = reason
    return reasons


def official_limit_up_pages(data: dict) -> int:
    pagination = data.get("pagination") if isinstance(data, dict) else None
    if not isinstance(pagination, dict):
        return 1
    try:
        pages = int(pagination.get("pages") or 1)
    except (TypeError, ValueError):
        pages = 1
    return min(max(pages, 1), LIMIT_UP_MAX_PAGES)


async def hithink_get(http: httpx.AsyncClient, path: str, params: dict | None = None, timeout: float = 12.0) -> dict:
    key = hithink_api_key()
    if not key:
        raise UpstreamError("同花顺官方", "未配置官方数据密钥")
    try:
        response = await http.get(
            HITHINK_BASE + path,
            params=params or None,
            headers={"X-api-key": key, "Accept": "application/json"},
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise UpstreamError("同花顺官方", "官方接口暂时没有返回") from exc
    if response.status_code != 200:
        raise UpstreamError("同花顺官方", "官方接口暂时没有返回")
    try:
        payload = response.json()
    except ValueError as exc:
        raise UpstreamError("同花顺官方", "官方接口返回无法解析") from exc
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise UpstreamError("同花顺官方", "官方接口没有成功返回")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise UpstreamError("同花顺官方", "官方接口没有成功返回")
    return data


def concept_name_key(name: str | None) -> str:
    """去掉空白后再对名称。线上唯一的写法差是「WiFi 6」对「WiFi6」。"""
    return re.sub(r"\s+", "", str(name or ""))


def resolve_concept_thscode(platecode: str | None, name: str | None, catalog: list[dict] | None = None) -> str | None:
    """站内 platecode 加 .TI 就是官方 thscode。没有 platecode 时才按名称对目录。

    站内 cid（如 300188）不能当 thscode。调用方不要把 cid 传进 platecode。
    """
    plate = str(platecode or "").strip()
    if plate.isdigit():
        return f"{plate}.TI"
    target = concept_name_key(name)
    if not target or not catalog:
        return None
    hits: list[str] = []
    for item in catalog:
        if not isinstance(item, dict):
            continue
        if concept_name_key(item.get("name")) != target:
            continue
        thscode = str(item.get("thscode") or "").strip()
        if thscode and thscode not in hits:
            hits.append(thscode)
    if len(hits) == 1:
        return hits[0]
    return None


def index_catalog_rows(data: dict) -> list[dict]:
    items = data.get("item") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        thscode = str(item.get("thscode") or "").strip()
        name = str(item.get("name") or "").strip()
        if thscode and name:
            rows.append({"thscode": thscode, "name": name})
    return rows


def _a_share_code(item: dict) -> str:
    ticker = str(item.get("ticker") or "").strip()
    if _CODE_RE.fullmatch(ticker):
        return ticker
    head = str(item.get("thscode") or "").split(".", 1)[0].strip()
    if _CODE_RE.fullmatch(head):
        return head
    return ""


def _member_row(code: str, name: str) -> dict:
    return {
        "code": code,
        "name": name,
        "symbol": "",
        "price": None,
        "pct": None,
        "change": None,
        "open": None,
        "high": None,
        "low": None,
        "prev_close": None,
        "amount": None,
        "turnover": None,
        "float_mv": None,
        "total_mv": None,
        "amplitude": None,
        "vs_open": None,
        "volume_ratio": None,
        "time": "",
        "market": market_of(code),
        "st": is_st_name(name),
    }


def concept_member_rows(data: dict) -> list[dict]:
    """官方成分只有代码和名称，顺序是代码序。涨跌幅稍后用行情补，再按涨幅排。"""
    items = data.get("item") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    rows = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        code = _a_share_code(item)
        if not code or code in seen:
            continue
        seen.add(code)
        rows.append(_member_row(code, str(item.get("name") or "").strip()))
    return rows


def hot_stock_items(data: dict, limit: int) -> list[dict]:
    """小时榜有排名、代码、名称、热度。没有涨跌幅和旁注，旁注留空，不编。"""
    items = data.get("item") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    rows = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        code = _a_share_code(item)
        if not code:
            continue
        try:
            rank = int(item.get("rank"))
        except (TypeError, ValueError):
            rank = index
        rows.append({
            "rank": rank,
            "code": code,
            "name": str(item.get("name") or ""),
            "heat": fnum(item.get("heat")),
            "hint": None,
        })
        if len(rows) >= limit:
            break
    return rows


def dragon_tiger_rows(data: dict) -> list[dict]:
    """同一只股票的 1 日榜和 3 日榜合成一条。金额用 1 日榜（没有则用区间更短的那条）。

    change 是小数，涨跌幅要乘 100。没有收盘价。limit_reason 是涨停题材，不是上榜原因，这里不采用。
    """
    items = data.get("stock_items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    trade_date = str(data.get("trade_date") or "")[:10]
    grouped: dict[str, list[dict]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        code = _a_share_code(item)
        if not code:
            continue
        try:
            range_days = int(item.get("range_days"))
        except (TypeError, ValueError):
            range_days = 99
        change = fnum(item.get("change"))
        grouped.setdefault(code, []).append({
            "code": code,
            "name": str(item.get("name") or ""),
            "reason": "",
            "pct": None if change is None else change * 100,
            "close": None,
            "net": fnum(item.get("net_value")),
            "buy": fnum(item.get("buy_value")),
            "sell": fnum(item.get("sell_value")),
            "date": trade_date,
            "range_days": range_days,
        })
    chosen = []
    for group in grouped.values():
        picked = min(group, key=lambda row: (row["range_days"], 0 if row["range_days"] == 1 else 1))
        chosen.append({key: picked[key] for key in ("code", "name", "reason", "pct", "close", "net", "buy", "sell", "date")})
    chosen.sort(key=lambda row: row["net"] if isinstance(row["net"], (int, float)) else float("-inf"), reverse=True)
    return chosen


def merge_lhb_reasons(rows: list[dict], eastmoney_rows: list[dict]) -> list[dict]:
    """上榜原因和收盘价只从东方财富补。官方题材原因不会进 reason。"""
    index: dict[str, dict] = {}
    for item in eastmoney_rows:
        if not isinstance(item, dict):
            continue
        code = str(item.get("code") or "")
        if not code:
            continue
        slot = index.setdefault(code, {"reasons": [], "close": None})
        reason = str(item.get("reason") or "").strip()
        if reason and reason not in slot["reasons"]:
            slot["reasons"].append(reason)
        if slot["close"] is None and item.get("close") is not None:
            slot["close"] = item.get("close")
    merged = []
    for row in rows:
        extra = index.get(str(row.get("code") or ""))
        merged.append({
            "code": row.get("code") or "",
            "name": row.get("name") or "",
            "reason": "；".join(extra["reasons"]) if extra else "",
            "pct": row.get("pct"),
            "close": extra["close"] if extra else None,
            "net": row.get("net"),
            "buy": row.get("buy"),
            "sell": row.get("sell"),
            "date": row.get("date") or "",
        })
    return merged
