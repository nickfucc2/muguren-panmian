"""财联社板块主力净流入：交易时段每分钟采集榜单快照，落盘后供趋势图使用。

公开接口只有当前榜单，没有板块资金分时。曲线由本站按分钟记下的
main_fund_diff 连成，缺的分钟留空，不用收盘快照回填，也不编造。
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path

from app.cache import UpstreamError
from app.clock import now_sh

CLS_PLATE_LIST = "https://x-quote.cls.cn/web_quote/plate/plate_list"
CLS_SOURCE = "财联社"
FUND_NOTE = "财联社主力净流入（超大单+大单）；分时由本站每分钟采集财联社快照生成"
EMPTY_NOTE = (
    "今天还没有采集到板块资金分时。交易时段（9:30–11:30、13:00–15:00，北京时间）"
    "本站每分钟采集财联社快照后才会画出曲线；收盘快照不会被画成分时。"
)
TOP_N = 10
YI = 100_000_000
KINDS = ("industry", "concept")
# 测试里关掉，避免单测启动时去拉财联社板块榜。
PLATE_FUND_AUTO = os.environ.get("MUGUREN_PLATE_FUND", "1") != "0"


def cache_dir() -> Path:
    from app.market import CACHE_DIR

    return CACHE_DIR


def snap_path(day: str) -> Path:
    return cache_dir() / f"plate-fund-{day}.json"


def in_collect_window(now: datetime | None = None) -> bool:
    """连续竞价含 11:30 与 15:00 这两个收盘分钟。"""
    current = now_sh(now)
    if current.weekday() >= 5:
        return False
    minutes = current.hour * 60 + current.minute
    morning = 9 * 60 + 30 <= minutes <= 11 * 60 + 30
    afternoon = 13 * 60 <= minutes <= 15 * 60
    return morning or afternoon


def minute_key(now: datetime | None = None) -> str:
    current = now_sh(now)
    return f"{current.hour:02d}:{current.minute:02d}"


def session_slots() -> list[str]:
    slots: list[str] = []
    for start, end in ((9 * 60 + 30, 11 * 60 + 30), (13 * 60, 15 * 60)):
        for minutes in range(start, end + 1):
            slots.append(f"{minutes // 60:02d}:{minutes % 60:02d}")
    return slots


def empty_day(day: str) -> dict:
    return {
        "date": day,
        "source": CLS_SOURCE,
        "kinds": {kind: {"plates": {}, "minutes": {}} for kind in KINDS},
        "last_ok": {},
        "last_error": {},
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
        raw = row.get("main_fund_diff")
        if not code or not name or code in seen:
            continue
        try:
            net = float(raw)
        except (TypeError, ValueError):
            continue
        seen.add(code)
        parsed.append({"code": code, "name": name, "net": net})
    if not parsed:
        raise UpstreamError(CLS_SOURCE, "板块资金榜没有可用的主力净流入")
    return parsed


def rank_top_bottom(rows: list[dict], n: int = TOP_N) -> tuple[list[dict], list[dict]]:
    ordered = sorted(rows, key=lambda item: item["net"], reverse=True)
    inflow = [row for row in ordered if row["net"] > 0][:n]
    outflow = [row for row in reversed(ordered) if row["net"] < 0][:n]
    return inflow, outflow


def latest_rows(kind_state: dict) -> list[dict]:
    minutes = kind_state.get("minutes") or {}
    plates = kind_state.get("plates") or {}
    if not minutes:
        return []
    last_key = max(minutes)
    values = minutes.get(last_key) or {}
    rows = []
    for code, net in values.items():
        meta = plates.get(code) or {}
        try:
            value = float(net)
        except (TypeError, ValueError):
            continue
        rows.append({"code": code, "name": meta.get("name") or code, "net": value})
    return rows


def display_codes(kind_state: dict) -> list[str]:
    """展示集合以最新成功快照的净流入前 10 和净流出前 10 为准。"""
    inflow, outflow = rank_top_bottom(latest_rows(kind_state))
    codes: list[str] = []
    for row in inflow + outflow:
        if row["code"] not in codes:
            codes.append(row["code"])
    return codes


def record_snapshot(day_state: dict, kind: str, rows: list[dict], stamp: str, when: str) -> dict:
    kinds = day_state.setdefault("kinds", {})
    state = kinds.setdefault(kind, {"plates": {}, "minutes": {}})
    plates = state.setdefault("plates", {})
    minutes = state.setdefault("minutes", {})
    bucket = dict(minutes.get(stamp) or {})
    for row in rows:
        plates[row["code"]] = {"name": row["name"]}
        bucket[row["code"]] = row["net"]
    minutes[stamp] = bucket
    day_state.setdefault("last_ok", {})[kind] = when
    day_state.setdefault("last_error", {}).pop(kind, None)
    return day_state


def series_for_chart(kind_state: dict) -> dict:
    minutes_map = kind_state.get("minutes") or {}
    plates = kind_state.get("plates") or {}
    recorded = sorted(minutes_map)
    codes = display_codes(kind_state)
    latest = {row["code"]: row for row in latest_rows(kind_state)}
    inflow, outflow = rank_top_bottom(latest_rows(kind_state))
    inflow_codes = {row["code"] for row in inflow}
    series = []
    for code in codes:
        values = []
        for stamp in recorded:
            raw = (minutes_map.get(stamp) or {}).get(code)
            if raw is None:
                values.append(None)
            else:
                try:
                    values.append(round(float(raw) / YI, 4))
                except (TypeError, ValueError):
                    values.append(None)
        last = latest.get(code) or {}
        net = last.get("net")
        series.append({
            "code": code,
            "name": (plates.get(code) or {}).get("name") or last.get("name") or code,
            "side": "in" if code in inflow_codes else "out",
            "net": net,
            "net_yi": None if net is None else round(float(net) / YI, 2),
            "values": values,
        })
    return {"minutes": recorded, "series": series}


def read_day(day: str) -> dict | None:
    path = snap_path(day)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("date") != day:
        return None
    kinds = payload.get("kinds")
    if not isinstance(kinds, dict):
        return None
    return payload


def write_day(payload: dict) -> None:
    day = str(payload.get("date") or "")
    if not day:
        return
    path = snap_path(day)
    try:
        cache_dir().mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        return


def load_today(hub, day: str | None = None) -> dict:
    today = day or now_sh().date().isoformat()
    current = getattr(hub, "plate_fund", None)
    if isinstance(current, dict) and current.get("date") == today:
        return current
    loaded = read_day(today)
    hub.plate_fund = loaded if loaded else empty_day(today)
    return hub.plate_fund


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


async def trade_date_ok(hub, now: datetime | None = None) -> bool:
    current = now_sh(now)
    if current.weekday() >= 5:
        return False
    today = current.date().isoformat()
    try:
        from app.market import get_indices

        data, _stale = await get_indices(hub)
        quote_date = str((data or {}).get("quote_date") or "")
        if quote_date and quote_date != today:
            return False
    except Exception:
        return True
    return True


async def collect_once(hub, now: datetime | None = None, *, force: bool = False) -> dict:
    current = now_sh(now)
    day = current.date().isoformat()
    state = load_today(hub, day)
    if not force and not in_collect_window(current):
        return state
    if not force and not await trade_date_ok(hub, current):
        return state
    stamp = minute_key(current)
    when = current.isoformat(timespec="seconds")
    changed = False
    for kind in KINDS:
        minutes = ((state.get("kinds") or {}).get(kind) or {}).get("minutes") or {}
        if stamp in minutes and not force:
            continue
        try:
            rows = await fetch_plate_rows(hub, kind)
        except Exception as exc:
            message = str(exc) if isinstance(exc, UpstreamError) else "板块资金榜暂时没有返回"
            state.setdefault("last_error", {})[kind] = message
            continue
        record_snapshot(state, kind, rows, stamp, when)
        changed = True
    hub.plate_fund = state
    if changed:
        write_day(state)
    return state


def chart_payload(hub, kind: str, now: datetime | None = None) -> dict:
    if kind not in KINDS:
        raise UpstreamError("参数", "板块资金只支持行业或概念")
    current = now_sh(now)
    day = current.date().isoformat()
    state = load_today(hub, day)
    kind_state = ((state.get("kinds") or {}).get(kind) or {"plates": {}, "minutes": {}})
    chart = series_for_chart(kind_state)
    has_points = bool(chart["minutes"] and chart["series"])
    collecting = in_collect_window(current) and current.weekday() < 5
    last_error = (state.get("last_error") or {}).get(kind) or ""
    note = FUND_NOTE
    empty_reason = None
    if not has_points:
        empty_reason = EMPTY_NOTE
        if last_error:
            empty_reason = f"{EMPTY_NOTE}最近一次采集失败：{last_error}。"
    elif last_error:
        note = f"{FUND_NOTE}。最近一次采集失败，曲线保留已记下的分钟。"
    return {
        "kind": kind,
        "date": day,
        "unit": "亿元",
        "source": CLS_SOURCE,
        "note": note,
        "empty_reason": empty_reason,
        "collecting": collecting,
        "last_ok": (state.get("last_ok") or {}).get(kind),
        "minutes": chart["minutes"],
        "slots": session_slots(),
        "series": chart["series"],
        "policy": "展示最新快照净流入前10和净流出前10；入选板块画出当天已采集到的曲线，中途掉出榜的板块不再显示。",
    }


async def get_plate_fund_flow(hub, kind: str = "industry") -> tuple[dict, bool]:
    wanted = kind if kind in KINDS else "industry"
    now = now_sh()
    # 页面打开时若正处于采集窗口且这一分钟还没记下，补采一次。失败则沿用已有序列。
    auto = os.environ.get("MUGUREN_PLATE_FUND", "1") != "0"
    if auto and in_collect_window(now):
        try:
            await collect_once(hub, now)
        except Exception:
            load_today(hub)
    payload = chart_payload(hub, wanted, now)
    stale = bool((load_today(hub).get("last_error") or {}).get(wanted))
    return payload, stale


async def plate_fund_loop(hub) -> None:
    await asyncio.sleep(0.6)
    while not hub._warm_stop.is_set():
        now = now_sh()
        delay = 20.0
        try:
            if in_collect_window(now):
                await collect_once(hub, now)
                nxt = now.replace(second=0, microsecond=0)
                # 对齐到下一分钟过 2 秒，给上游榜单一点刷新时间。
                elapsed = now.second + now.microsecond / 1_000_000
                delay = max(2.0, 62.0 - elapsed)
            else:
                load_today(hub)
                delay = 30.0
        except Exception:
            delay = 15.0
        try:
            await asyncio.wait_for(hub._warm_stop.wait(), timeout=delay)
            break
        except asyncio.TimeoutError:
            continue
