"""HTTP 业务路由（不含 /api 前缀）。

本地 uvicorn 挂在 /api 下；EdgeOne Cloud Functions 由文件路径提供 /api 前缀。
"""

from __future__ import annotations

from typing import Callable

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from app.cache import UpstreamError
from app.clock import now_sh, session_info
from app.market import (
    Hub,
    board_public,
    clean_codes,
    get_boards,
    get_breadth,
    get_flow,
    get_board_ladder,
    get_global,
    get_indices,
    get_market_turnover,
    get_hot,
    get_lhb,
    get_limits,
    get_rhythm,
    get_stock_detail,
    get_stock_list,
    get_market_public_list,
    get_cached_adapt,
    attach_stock_themes,
    get_strategy_picks,
    get_unusual,
    search,
    stock_public,
)
from app.score import spec_payload
from app.turnover import empty_turnover

HubGetter = Callable[[Request], Hub]


def fail(exc: UpstreamError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"ok": False, "error": str(exc), "source": exc.source})


def ok(data, stale: bool = False, source: str = ""):
    return {"ok": True, "stale": stale, "source": source, "data": data}


def build_api_router(hub_of: HubGetter) -> APIRouter:
    router = APIRouter()

    @router.get("/health")
    def health():
        info = session_info()
        return {"status": "ok", "app": "muguren", "time": info["now"], "phase": info["phase"]}

    @router.get("/session")
    def session():
        return ok(session_info(), source="本地时钟")

    @router.get("/score/spec")
    def score_spec():
        return ok(spec_payload(), source="牧股人 · 短线盘面")

    @router.get("/indices")
    async def indices(request: Request):
        try:
            data, stale = await get_indices(hub_of(request))
        except UpstreamError as exc:
            return fail(exc)
        payload = {**data, "session": session_info()["label"]}
        return ok(payload, stale, "腾讯行情")

    @router.get("/turnover")
    async def turnover(request: Request):
        # 独立于 /indices：K 线失败或变慢时，指数条照常返回。
        try:
            data, stale = await get_market_turnover(hub_of(request))
        except Exception:
            data, stale = empty_turnover(now_sh()), False
        return ok(data, stale, "腾讯行情 + 新浪5分钟K线")

    @router.get("/global")
    async def global_indices(request: Request):
        try:
            data, stale = await get_global(hub_of(request))
        except UpstreamError as exc:
            return fail(exc)
        return ok(data, stale, (data or {}).get("source") or "东方财富外围指数")

    @router.get("/breadth")
    async def breadth(request: Request):
        try:
            data, stale = await get_breadth(hub_of(request))
        except UpstreamError as exc:
            return fail(exc)
        return ok(data, stale, "东方财富")

    @router.get("/boards")
    async def boards(request: Request, kind: str = Query("industry"), parent: str = Query("")):
        try:
            data, stale = await get_boards(hub_of(request), kind, parent or None)
        except UpstreamError as exc:
            return fail(exc)
        payload = {**data, "items": [board_public(row) for row in data["items"]]}
        return ok(payload, stale, data.get("source") or "")

    @router.get("/stocks")
    async def stocks(
        request: Request,
        scope: str = Query("board"),
        node: str = Query(""),
        codes: str = Query(""),
    ):
        try:
            if scope == "codes":
                parsed = clean_codes(codes)
                data, stale = await get_stock_list(
                    hub_of(request),
                    node=node or None,
                    codes=parsed,
                    scope="codes",
                )
            elif scope == "market":
                data, stale = await get_market_public_list(hub_of(request), node or "hs_a")
            elif scope == "board":
                if not node:
                    raise UpstreamError("参数", "还没有选择板块")
                data, stale = await get_stock_list(hub_of(request), node=node, codes=None, scope="board")
            elif scope == "strategy":
                data, stale = await get_strategy_picks(hub_of(request))
            else:
                raise UpstreamError("参数", "个股范围不正确")
        except UpstreamError as exc:
            return fail(exc)
        if scope == "market":
            # 快照里已经是公开字段，并且去掉了逐只适配度拆解。
            return ok(data, stale, data.get("source") or "")
        themes_pending = await attach_stock_themes(
            hub_of(request),
            data.get("items") or [],
            scope=scope,
            node=data.get("node"),
            board_name=data.get("name") if scope == "board" else None,
        )
        payload = {**data, "items": [stock_public(row) for row in data["items"]], "themes_pending": themes_pending}
        if scope == "strategy" and "strategy" in data:
            payload["strategy"] = data["strategy"]
        return ok(payload, stale, data.get("source") or "")

    @router.get("/adapt")
    async def adapt_detail(
        request: Request,
        code: str = Query(""),
        scope: str = Query("market"),
        node: str = Query(""),
        codes: str = Query(""),
    ):
        try:
            parsed = clean_codes(codes) if scope == "codes" else None
            data = await get_cached_adapt(
                hub_of(request),
                code,
                scope=scope,
                node=node or None,
                codes=parsed,
            )
        except UpstreamError as exc:
            return fail(exc)
        return ok(data, source="牧股人适配度")

    @router.get("/stock/{code}")
    async def stock_detail(
        code: str,
        request: Request,
        industry_pct: str = Query(""),
        leader: str = Query(""),
        industry_name: str = Query(""),
    ):
        parsed_pct = None
        if industry_pct != "":
            try:
                parsed_pct = float(industry_pct)
            except ValueError:
                return fail(UpstreamError("参数", "板块涨幅参数不正确"))
        leader_flag = True if leader == "1" else False if leader == "0" else None
        try:
            data, stale = await get_stock_detail(hub_of(request), code, parsed_pct, leader_flag, industry_name or None)
        except UpstreamError as exc:
            return fail(exc)
        payload = {**data, "quote": stock_public(data["quote"])}
        return ok(payload, stale, data.get("source") or "腾讯行情")

    @router.get("/rhythm")
    async def rhythm(request: Request):
        try:
            data, stale = await get_rhythm(hub_of(request))
        except UpstreamError as exc:
            return fail(exc)
        return ok(data, stale, data.get("source") or "")

    @router.get("/limits")
    async def limits(request: Request):
        try:
            data, stale = await get_limits(hub_of(request))
        except UpstreamError as exc:
            return fail(exc)
        return ok(data, stale, data.get("source") or "")

    @router.get("/ladder")
    async def ladder(request: Request, node: str = Query("")):
        try:
            data, stale = await get_board_ladder(hub_of(request), node)
        except UpstreamError as exc:
            return fail(exc)
        return ok(data, stale, data.get("source") or "")

    @router.get("/flow")
    async def flow(request: Request, node: str = Query(""), kind: str = Query("industry")):
        try:
            data, stale = await get_flow(hub_of(request), kind or "industry", node or None)
        except UpstreamError as exc:
            return fail(exc)
        return ok(data, stale, data.get("source") or "")

    @router.get("/lhb")
    async def lhb(request: Request):
        try:
            data, stale = await get_lhb(hub_of(request))
        except UpstreamError as exc:
            return fail(exc)
        return ok(data, stale, data.get("source") or "")

    @router.get("/unusual")
    async def unusual(request: Request, node: str = Query("")):
        try:
            data, stale = await get_unusual(hub_of(request), node or None)
        except UpstreamError as exc:
            return fail(exc)
        return ok(data, stale, "行情差分 + 东方财富涨停专题")

    @router.get("/hot")
    async def hot(request: Request, node: str = Query("")):
        try:
            data, stale = await get_hot(hub_of(request), node or None)
        except UpstreamError as exc:
            return fail(exc)
        return ok(data, stale, "东财人气 + 股吧热股 + 同花顺热榜")

    @router.get("/auction")
    async def auction(request: Request):
        from app.auction_service import get_auction

        try:
            data, stale = await get_auction(hub_of(request))
        except UpstreamError as exc:
            return fail(exc)
        return ok(data, stale, data.get("source") or "东方财富 + 腾讯行情 + 同花顺涨停原因")

    @router.get("/search")
    async def search_api(request: Request, q: str = Query("")):
        try:
            data = await search(hub_of(request), q)
        except UpstreamError as exc:
            return fail(exc)
        return ok(data, source="申万/概念目录 + 东方财富搜索")

    return router
