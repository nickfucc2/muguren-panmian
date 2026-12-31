"""集合竞价选股服务：候选池组装、09:15–09:25 实时盘前采样落盘、09:25 竞价额还原与综合打分。"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

from app.auction import (
    OTHER_AUCTION_GROUP,
    AuctionTick,
    annotate_auction_roles,
    auction_threshold,
    parse_tencent_auction_ticks,
    parse_tencent_first_minute,
    score_auction_candidate,
    tick_from_dict,
    tick_to_dict,
)
from app.cache import UpstreamError
from app.clock import now_sh, session_info
from app.parsers import (
    cluster_limit_themes,
    days_boards_text,
    fnum,
    is_st_name,
    norm_code,
    parse_limit_pool,
    tencent_symbol,
)

if TYPE_CHECKING:
    from app.market import Hub

AUCTION_MAX_CANDIDATES = 120
AUCTION_MINUTE_CONCURRENCY = 12
AUCTION_SNAPSHOT_DIR = Path(os.environ.get("MUGUREN_CACHE_DIR", "/tmp/muguren-cache")) / "auction"


def _snap_path(trade_date: str) -> Path:
    return AUCTION_SNAPSHOT_DIR / f"{trade_date}.json"


def _read_auction_disk(trade_date: str) -> dict[str, dict]:
    try:
        payload = json.loads(_snap_path(trade_date).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    ticks_raw = payload.get("ticks")
    minute_raw = payload.get("first_min")
    ticks: dict[str, list[AuctionTick]] = {}
    if isinstance(ticks_raw, dict):
        for code, rows in ticks_raw.items():
            if not isinstance(rows, list):
                continue
            parsed = [t for r in rows if (t := tick_from_dict(r)) is not None]
            if parsed:
                ticks[str(code)] = parsed
    first_min: dict[str, dict] = {}
    if isinstance(minute_raw, dict):
        for code, item in minute_raw.items():
            if isinstance(item, dict) and fnum(item.get("amount")) is not None:
                first_min[str(code)] = item
    return {"ticks": ticks, "first_min": first_min}


def _write_auction_disk(trade_date: str, ticks: dict[str, list[AuctionTick]], first_min: dict[str, dict]) -> None:
    try:
        AUCTION_SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
        body = {
            "trade_date": trade_date,
            "ticks": {code: [tick_to_dict(t) for t in rows[-200:]] for code, rows in ticks.items() if rows},
            "first_min": first_min,
        }
        path = _snap_path(trade_date)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        return


def _ensure_date_state(hub: Hub, trade_date: str) -> dict:
    state = hub.auction_snaps.get(trade_date)
    if state is None:
        disk = _read_auction_disk(trade_date)
        state = {
            "ticks": disk.get("ticks") or {},
            "first_min": disk.get("first_min") or {},
        }
        hub.auction_snaps[trade_date] = state
    return state


async def _resolve_auction_dates(hub: Hub) -> tuple[str, str, bool]:
    """返回 (target_date, prev_date, is_preopen_watch)。"""
    from app.market import _pool_date, _ths_history

    info = session_info()
    now = now_sh()
    clock_date = now.strftime("%Y%m%d")
    hhmm = now.strftime("%H%M")
    phase = str(info.get("phase") or "")

    trade_dates: list[str] = []
    try:
        bars, _missing = await _ths_history(hub, "883957", 2025)
        trade_dates = sorted({str(b.get("date") or "") for b in bars if len(str(b.get("date") or "")) == 8})
    except UpstreamError:
        trade_dates = []

    pool_date = await _pool_date(hub)

    def _prev_before(target: str) -> str:
        earlier = [d for d in trade_dates if d < target]
        if earlier:
            return earlier[-1]
        from app.pulse import _previous_weekday
        return _previous_weekday(target)

    # 工作日 09:00–09:15：展示今日盘前预备池，等待 09:15 开始实时竞价打分
    if phase == "pre" and hhmm >= "0900":
        prev_d = _prev_before(clock_date)
        return clock_date, prev_d, True

    # 盘前更早或周末：展示最近一个已完成交易日的竞价复盘
    if phase in {"pre", "weekend"}:
        target = pool_date if len(pool_date) == 8 else (trade_dates[-1] if trade_dates else clock_date)
        return target, _prev_before(target), False

    # 集合竞价/盘中/午休/盘后：若为工作日休市（pool_date < clock_date 且非竞价早盘），回到最近已完成日
    if phase == "auction":
        return clock_date, _prev_before(clock_date), False
    target = pool_date if (len(pool_date) == 8 and pool_date <= clock_date) else clock_date
    return target, _prev_before(target), False


class _EmptyCandidates(Exception):
    pass


async def _fetch_em_pool_for_date(hub: Hub, kind: str, path: str, trade_date: str, page_size: int = 120) -> list[dict]:
    from app.market import _json, _pool_sort

    for attempt in range(2):
        try:
            payload = await _json(
                hub,
                "https://push2ex.eastmoney.com" + path,
                {
                    "ut": "7eea3edcaed734bea9cbfc24409ed989",
                    "dpt": "wz.ztzt",
                    "Pageindex": 0,
                    "pagesize": page_size,
                    "sort": _pool_sort(kind),
                    "date": trade_date,
                },
                8,
                "东方财富涨跌停池",
            )
            parsed = parse_limit_pool(payload, kind)
            rows = parsed.get("rows") or []
            if rows or attempt == 1:
                return rows
        except Exception:
            if attempt == 1:
                return []
        await asyncio.sleep(0.4)
    return []


async def _load_candidates(hub: Hub, prev_date: str) -> list[dict]:
    """组装候选池：昨日涨停 + 昨日炸板（剔除 ST），并补齐昨日涨停原因与所属行业。"""
    from app.market import _code_to_sw1, _limit_up_reason_map, get_boards

    cache_key = f"auction_candidates:{prev_date}"

    async def factory():
        zt_rows, zb_rows, reasons_raw = await asyncio.gather(
            _fetch_em_pool_for_date(hub, "zt", "/getTopicZTPool", prev_date, 120),
            _fetch_em_pool_for_date(hub, "zb", "/getTopicZBPool", prev_date, 60),
            _limit_up_reason_map(hub, prev_date),
        )
        reasons = reasons_raw[0] if isinstance(reasons_raw, tuple) else (reasons_raw or {})
        if not isinstance(reasons, dict):
            reasons = {}
        try:
            await get_boards(hub, "industry")
        except UpstreamError:
            pass
        sw1_map = _code_to_sw1(hub)

        seen: set[str] = set()
        candidates: list[dict] = []

        def _push(row: dict, prev_kind: str) -> None:
            code = norm_code(row.get("code") or "")
            name = str(row.get("name") or "").strip()
            if not code or not name or code in seen or is_st_name(name):
                return
            seen.add(code)
            boards = int(row.get("boards") or (1 if prev_kind == "zt" else 0))
            if prev_kind == "zb":
                label = "昨炸板"
            else:
                label = days_boards_text(row) or (f"{boards}连板" if boards >= 2 else "首板")
            sw1_id = sw1_map.get(code) or ""
            sw1_meta = hub.board_meta.get(sw1_id) if sw1_id else None
            industry = (sw1_meta.get("name") if isinstance(sw1_meta, dict) else "") or str(row.get("industry") or "")
            candidates.append({
                "code": code,
                "name": name,
                "st": is_st_name(name),
                "prev_kind": prev_kind,
                "prev_boards": boards,
                "prev_ct": int(row.get("count_in_days") or 0),
                "prev_board_label": label,
                "prev_reason": str(reasons.get(code) or "").strip(),
                "prev_amount": fnum(row.get("amount")),
                "prev_turnover": fnum(row.get("turnover")),
                "float_mv": fnum(row.get("float_mv")),
                "industry": industry,
                "board_id": sw1_id,
            })

        for row in zt_rows:
            _push(row, "zt")
        # 昨日炸板按昨日成交额从高到低优先保留活跃股
        zb_sorted = sorted(zb_rows, key=lambda r: fnum(r.get("amount")) or 0.0, reverse=True)
        for row in zb_sorted:
            if len(candidates) >= AUCTION_MAX_CANDIDATES:
                break
            _push(row, "zb")
        if not candidates:
            # 切勿把东财瞬时超时导致的空列表写进 30 分钟缓存
            raise _EmptyCandidates(prev_date)
        return candidates

    try:
        rows, _stale = await hub.store.fetch(cache_key, 1800, factory, stale=12 * 3600, prefer_stale=True)
        return rows
    except _EmptyCandidates:
        return []


async def _fetch_tencent_batch(hub: Hub, codes: list[str]) -> dict[str, AuctionTick]:
    from app.market import _request

    out: dict[str, AuctionTick] = {}
    for start in range(0, len(codes), 60):
        chunk = codes[start : start + 60]
        symbols = ",".join(tencent_symbol(code) for code in chunk)
        try:
            text = await _request(hub, f"https://qt.gtimg.cn/q={symbols}", None, 6, "腾讯行情", prefer="gbk")
        except UpstreamError:
            continue
        out.update(parse_tencent_auction_ticks(text))
    return out


async def _fetch_tencent_raw_quotes(hub: Hub, codes: list[str]) -> dict[str, dict]:
    """批量拉取腾讯当前完整行情（含 open, price, pct, high, low, prev_close, float_mv）。"""
    from app.market import _request
    from app.parsers import parse_tencent_quotes

    out: dict[str, dict] = {}
    for start in range(0, len(codes), 60):
        chunk = codes[start : start + 60]
        symbols = ",".join(tencent_symbol(code) for code in chunk)
        try:
            text = await _request(hub, f"https://qt.gtimg.cn/q={symbols}", None, 6, "腾讯行情", prefer="gbk")
        except UpstreamError:
            continue
        for row in parse_tencent_quotes(text):
            code = row.get("code")
            if code:
                out[code] = row
    return out


async def _fill_first_minute_amounts(hub: Hub, trade_date: str, codes: list[str], state: dict) -> None:
    """盘中/盘后若缺盘前实时快照，通过腾讯分时 0930 第一根柱精确还原 09:25 竞价成交额。"""
    from app.market import _json

    first_min: dict[str, dict] = state["first_min"]
    missing = [code for code in codes if code not in first_min]
    if not missing:
        return

    sem = asyncio.Semaphore(AUCTION_MINUTE_CONCURRENCY)

    async def one(code: str) -> None:
        sym = tencent_symbol(code)
        async with sem:
            try:
                payload = await _json(
                    hub,
                    "https://web.ifzq.gtimg.cn/appstock/app/minute/query",
                    {"code": sym},
                    6,
                    "腾讯分时",
                )
            except UpstreamError:
                return
            price, vol, amount = parse_tencent_first_minute(payload, sym)
            if price is not None and amount is not None:
                first_min[code] = {"price": price, "vol": vol, "amount": amount}

    await asyncio.gather(*(one(code) for code in missing), return_exceptions=True)
    if missing:
        _write_auction_disk(trade_date, state["ticks"], first_min)


async def auction_loop(hub: Hub) -> None:
    """交易日 09:15–09:25 实时盘前采样器 + 启动/09:26 轻预热一次（避免首次点开竞价选股等 5 秒）。"""
    try:
        await asyncio.wait_for(hub._warm_stop.wait(), timeout=5.0)
        return
    except asyncio.TimeoutError:
        pass

    last_saved_hhmm = ""
    warmed_date = ""
    while not hub._warm_stop.is_set():
        now = now_sh()
        weekday = now.weekday() < 5
        today_str = now.strftime("%Y%m%d")
        hhmmss = now.strftime("%H%M%S")
        in_window = weekday and "091430" <= hhmmss <= "092600"

        if not in_window:
            # 启动后或 09:26 竞价结束后，每个自然日仅轻预热一次（补齐候选池与 0930 首分钟额），不增加后台轮询
            need_warm = (warmed_date != today_str) and (not weekday or hhmmss >= "092605" or hhmmss < "090000")
            if need_warm:
                try:
                    await get_auction(hub)
                    warmed_date = today_str
                except Exception:
                    pass
            try:
                await asyncio.wait_for(hub._warm_stop.wait(), timeout=30.0)
                break
            except asyncio.TimeoutError:
                continue

        try:
            target_date, prev_date, _watch = await _resolve_auction_dates(hub)
            candidates = await _load_candidates(hub, prev_date)
            codes = [c["code"] for c in candidates]
            if codes and "091500" <= hhmmss <= "092530":
                state = _ensure_date_state(hub, target_date)
                snap = await _fetch_tencent_batch(hub, codes)
                ticks_map: dict[str, list[AuctionTick]] = state["ticks"]
                for code, tick in snap.items():
                    # 若接口时间戳缺失则补本地上海时钟
                    if not tick.ts:
                        tick = AuctionTick(
                            ts=hhmmss,
                            price=tick.price,
                            prev_close=tick.prev_close,
                            open_price=tick.open_price,
                            matched_vol=tick.matched_vol,
                            bid_unmatched_vol=tick.bid_unmatched_vol,
                            ask_unmatched_vol=tick.ask_unmatched_vol,
                            total_vol=tick.total_vol,
                            total_amount=tick.total_amount,
                            float_mv=tick.float_mv,
                        )
                    bucket = ticks_map.setdefault(code, [])
                    if not bucket or bucket[-1].ts != tick.ts:
                        bucket.append(tick)
                hhmm = hhmmss[:4]
                if hhmm in {"0920", "0924", "0925"} and hhmm != last_saved_hhmm:
                    _write_auction_disk(target_date, ticks_map, state["first_min"])
                    last_saved_hhmm = hhmm
        except Exception:
            pass

        try:
            await asyncio.wait_for(hub._warm_stop.wait(), timeout=4.0)
            break
        except asyncio.TimeoutError:
            continue


async def get_auction(hub: Hub) -> tuple[dict, bool]:
    """返回「竞价选股」打分列表、相似题材聚簇与龙头/中军/前排标注。"""
    from app.market import _load_limit_themes, get_rhythm

    info = session_info()
    phase = str(info.get("phase") or "")
    ttl = 4 if phase == "auction" else (20 if info["active"] else 300)

    async def base_factory():
        target_date, prev_date, is_preopen_watch = await _resolve_auction_dates(hub)
        candidates = await _load_candidates(hub, prev_date)

        march: str | None = None
        action: str | None = None
        try:
            rhythm, _r_stale = await get_rhythm(hub)
            march = rhythm.get("march")
            action = rhythm.get("action")
        except UpstreamError:
            pass

        threshold = auction_threshold(march)
        if not candidates:
            raise _EmptyCandidates(
                json.dumps(
                    {
                        "target_date": target_date,
                        "prev_date": prev_date,
                        "phase": phase,
                        "march": march,
                        "action": action,
                        "threshold": threshold,
                        "is_preopen_watch": is_preopen_watch,
                    },
                    ensure_ascii=False,
                )
            )

        codes = [c["code"] for c in candidates]
        state = _ensure_date_state(hub, target_date)
        ticks_map: dict[str, list[AuctionTick]] = state["ticks"]

        live_ticks_now: dict[str, AuctionTick] = {}
        raw_quotes: dict[str, dict] = {}
        if is_preopen_watch:
            raw_quotes = await _fetch_tencent_raw_quotes(hub, codes)
        elif phase == "auction":
            hhmmss = now_sh().strftime("%H%M%S")
            live_ticks_now = await _fetch_tencent_batch(hub, codes)
            for code, tick in live_ticks_now.items():
                if not tick.ts:
                    tick = AuctionTick(
                        ts=hhmmss,
                        price=tick.price,
                        prev_close=tick.prev_close,
                        open_price=tick.open_price,
                        matched_vol=tick.matched_vol,
                        bid_unmatched_vol=tick.bid_unmatched_vol,
                        ask_unmatched_vol=tick.ask_unmatched_vol,
                        total_vol=tick.total_vol,
                        total_amount=tick.total_amount,
                        float_mv=tick.float_mv,
                    )
                bucket = ticks_map.setdefault(code, [])
                if not bucket or bucket[-1].ts != tick.ts:
                    bucket.append(tick)
        else:
            raw_quotes = await _fetch_tencent_raw_quotes(hub, codes)
            # 对没有盘前实时轨迹的股票，用腾讯 0930 第一根分钟线还原精确 09:25 竞价成交额
            need_min = [c for c in codes if not ticks_map.get(c)]
            if need_min:
                await _fill_first_minute_amounts(hub, target_date, need_min, state)

        return {
            "target_date": target_date,
            "prev_date": prev_date,
            "phase": phase,
            "march": march,
            "action": action,
            "threshold": threshold,
            "is_preopen_watch": is_preopen_watch,
            "candidates": candidates,
            "raw_quotes": raw_quotes,
            "live_ticks_now": live_ticks_now,
        }

    try:
        base, stale = await hub.store.fetch("auction_picks_base", ttl, base_factory, stale=3600, prefer_stale=True)
    except _EmptyCandidates as exc:
        meta = json.loads(str(exc))
        return {
            "trade_date": meta["target_date"],
            "prev_date": meta["prev_date"],
            "phase": meta["phase"],
            "march": meta["march"],
            "action": meta["action"],
            "threshold": meta["threshold"],
            "live_captured": False,
            "is_preopen_watch": meta["is_preopen_watch"],
            "qualified_count": 0,
            "total_count": 0,
            "one_word_count": 0,
            "note": f"暂未拿到 {meta['prev_date']} 昨日涨停/炸板候选池，请稍后刷新重试。",
            "items": [],
            "theme_groups": [],
            "themes_pending": False,
            "source": "东方财富 + 腾讯行情 + 同花顺涨停原因",
        }, False
    target_date = base["target_date"]
    prev_date = base["prev_date"]
    march = base["march"]
    action = base["action"]
    threshold = base["threshold"]
    is_preopen_watch = base["is_preopen_watch"]
    candidates: list[dict] = base["candidates"]
    raw_quotes: dict[str, dict] = base["raw_quotes"]
    live_ticks_now: dict[str, AuctionTick] = base["live_ticks_now"]

    codes = [c["code"] for c in candidates]
    state = _ensure_date_state(hub, target_date)
    ticks_map: dict[str, list[AuctionTick]] = state["ticks"]
    first_min: dict[str, dict] = state["first_min"]

    # 相似题材聚簇（放在 base cache 外部，确保后台 F10 概念补齐后 2 秒内立即可见）
    theme_members, concept_catalog, themes_pending = await _load_limit_themes(hub, codes)
    cluster_input = [
        {
            "code": c["code"],
            "name": c["name"],
            "reason": c.get("prev_reason") or "",
            "boards": c.get("prev_boards") or 1,
            "industry": c.get("industry") or "",
            "sw1_name": c.get("industry") or "",
        }
        for c in candidates
    ]
    clustered_rows = cluster_limit_themes(cluster_input, theme_members, concept_catalog, pool_kind="zt")
    theme_by_code = {
        r["code"]: (str(r.get("theme_group") or OTHER_AUCTION_GROUP), str(r.get("theme_board_id") or ""))
        for r in clustered_rows
    }

    # 统计同题材组 / 同行业候选共振家数（独立逻辑组按 1 家算，不虚增共振分）
    industry_counts: dict[str, int] = {}
    theme_group_counts: dict[str, int] = {}
    for c in candidates:
        ind = c.get("industry") or ""
        if ind:
            industry_counts[ind] = industry_counts.get(ind, 0) + 1
        tg, _tbid = theme_by_code.get(c["code"], (OTHER_AUCTION_GROUP, ""))
        if tg and tg != OTHER_AUCTION_GROUP:
            theme_group_counts[tg] = theme_group_counts.get(tg, 0) + 1

    items: list[dict] = []
    any_live_captured = False
    for c in candidates:
        code = c["code"]
        q = raw_quotes.get(code) or {}
        t_list = ticks_map.get(code) or []
        fm = first_min.get(code) or {}
        lt = live_ticks_now.get(code)

        if is_preopen_watch:
            open_price = None
            prev_close = fnum(q.get("price")) or fnum(q.get("prev_close"))
            live_price = None
            live_pct = None
            low_price = None
            high_price = None
            auction_amt = None
        elif base["phase"] == "auction":
            open_price = lt.price if lt else None
            prev_close = lt.prev_close if lt else None
            live_price = open_price
            live_pct = ((open_price / prev_close - 1.0) * 100.0) if (open_price and prev_close and prev_close > 0) else None
            low_price = None
            high_price = None
            auction_amt = None
        else:
            open_price = fnum(q.get("open")) or fnum(fm.get("price"))
            prev_close = fnum(q.get("prev_close"))
            live_price = fnum(q.get("price"))
            live_pct = fnum(q.get("pct"))
            low_price = fnum(q.get("low"))
            high_price = fnum(q.get("high"))
            auction_amt = fnum(fm.get("amount"))

        float_mv = c.get("float_mv") or fnum(q.get("float_mv")) or (lt.float_mv if lt else None)
        ind = c.get("industry") or ""
        tg, tbid = theme_by_code.get(code, (OTHER_AUCTION_GROUP, ""))
        resonance = max(
            theme_group_counts.get(tg, 1) if tg != OTHER_AUCTION_GROUP else 1,
            industry_counts.get(ind, 1) if ind else 1,
        )
        scored = score_auction_candidate(
            code=code,
            name=c["name"],
            st=c["st"],
            prev_kind=c["prev_kind"],
            prev_boards=c["prev_boards"],
            prev_ct=c.get("prev_ct") or 0,
            prev_board_label=c["prev_board_label"],
            prev_reason=c["prev_reason"],
            prev_amount=c.get("prev_amount"),
            prev_turnover=c.get("prev_turnover"),
            float_mv=float_mv,
            open_price=open_price,
            prev_close=prev_close,
            live_price=live_price,
            live_pct=live_pct,
            low_price=low_price,
            high_price=high_price,
            auction_amount=auction_amt,
            ticks=t_list,
            board_resonance=resonance,
            march=march,
            industry=ind,
            board_id=c.get("board_id") or "",
            theme_group=tg,
            theme_board_id=tbid,
        )
        if scored["live_captured"]:
            any_live_captured = True
        items.append(scored)

    # 排序：可买且未否决优先 -> 竞价分降序 -> 竞价额降序；一字板与否决股沉底
    items.sort(
        key=lambda r: (
            1 if (r["is_one_word"] or r["veto"]) else 0,
            -(r["score"] if r["score"] is not None else -1.0),
            -(r["auction_amount"] if r["auction_amount"] is not None else -1.0),
        )
    )

    # 在每个相似概念共振组内按量化口径标注「龙头 / 中军 / 前排」并汇总
    theme_groups = annotate_auction_roles(items)

    qualified_count = sum(1 for r in items if r["qualified"])
    one_word_count = sum(1 for r in items if r["is_one_word"])

    if is_preopen_watch:
        note = f"盘前预备池（{prev_date} 涨停+炸板共 {len(items)} 只）：09:15 自动启动盘前 4 秒采样，实时计算撤单、斜率、爆量、资金量与未匹配承接。"
    elif any_live_captured:
        note = f"已录 {target_date} 盘前 09:15–09:25 实时轨迹（含 9:20 撤单、9:20–9:25 斜率与 9:24 未匹配净额）；全A「{march or '待定'}」建议买入线 ≥ {threshold:g} 分。"
    else:
        note = f"{target_date} 容器在 09:25 后启动，未录到盘前 9:15–9:25 逐秒轨迹；当前按 09:25 实际竞价额、爆量比、竞价换手、健康开盘区间与题材共振等比折算（全A「{march or '待定'}」线 ≥ {threshold:g} 分）。"

    return {
        "trade_date": target_date,
        "prev_date": prev_date,
        "phase": base["phase"],
        "march": march,
        "action": action,
        "threshold": threshold,
        "live_captured": any_live_captured,
        "is_preopen_watch": is_preopen_watch,
        "qualified_count": qualified_count,
        "total_count": len(items),
        "one_word_count": one_word_count,
        "note": note,
        "items": items,
        "theme_groups": theme_groups,
        "themes_pending": themes_pending,
        "source": "东方财富 + 腾讯行情 + 同花顺涨停原因/概念",
    }, stale
