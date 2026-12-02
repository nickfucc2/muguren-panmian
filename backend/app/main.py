"""牧股人 · 短线盘面 HTTP 接口。

开发时页面由 Vite 提供。生产构建把 frontend/dist 交给本进程：
/api/* 仍是接口，其余路径返回构建产物，找不到的页面回退到 index.html。
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app.cache import UpstreamError
from app.clock import session_info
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
    get_hot,
    get_lhb,
    get_limits,
    get_rhythm,
    get_stock_detail,
    get_stock_list,
    get_strategy_picks,
    get_unusual,
    search,
    stock_public,
)
from app.score import spec_payload


@asynccontextmanager
async def lifespan(app: FastAPI):
    hub = Hub()
    app.state.hub = hub
    hub.start_warmer()
    yield
    await hub.aclose()


app = FastAPI(title="牧股人 · 短线盘面", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


def fail(exc: UpstreamError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"ok": False, "error": str(exc), "source": exc.source})


def ok(data, stale: bool = False, source: str = ""):
    return {"ok": True, "stale": stale, "source": source, "data": data}


def hub_of(request: Request) -> Hub:
    return request.app.state.hub


@app.get("/api/health")
def health():
    info = session_info()
    return {"status": "ok", "app": "muguren", "time": info["now"], "phase": info["phase"]}


@app.get("/api/session")
def session():
    return ok(session_info(), source="本地时钟")


@app.get("/api/score/spec")
def score_spec():
    return ok(spec_payload(), source="牧股人 · 短线盘面")


@app.get("/api/indices")
async def indices(request: Request):
    try:
        data, stale = await get_indices(hub_of(request))
    except UpstreamError as exc:
        return fail(exc)
    payload = {**data, "session": session_info()["label"]}
    return ok(payload, stale, "腾讯行情")


@app.get("/api/global")
async def global_indices(request: Request):
    try:
        data, stale = await get_global(hub_of(request))
    except UpstreamError as exc:
        return fail(exc)
    return ok(data, stale, (data or {}).get("source") or "东方财富外围指数")


@app.get("/api/breadth")
async def breadth(request: Request):
    try:
        data, stale = await get_breadth(hub_of(request))
    except UpstreamError as exc:
        return fail(exc)
    return ok(data, stale, "东方财富")


@app.get("/api/boards")
async def boards(request: Request, kind: str = Query("industry"), parent: str = Query("")):
    try:
        data, stale = await get_boards(hub_of(request), kind, parent or None)
    except UpstreamError as exc:
        return fail(exc)
    payload = {**data, "items": [board_public(row) for row in data["items"]]}
    return ok(payload, stale, data.get("source") or "")


@app.get("/api/stocks")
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
            data, stale = await get_stock_list(hub_of(request), node=node or "hs_a", codes=None, scope="market")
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
    payload = {**data, "items": [stock_public(row) for row in data["items"]]}
    if scope == "strategy" and "strategy" in data:
        payload["strategy"] = data["strategy"]
    return ok(payload, stale, data.get("source") or "")


@app.get("/api/stock/{code}")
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


@app.get("/api/rhythm")
async def rhythm(request: Request):
    try:
        data, stale = await get_rhythm(hub_of(request))
    except UpstreamError as exc:
        return fail(exc)
    return ok(data, stale, data.get("source") or "")


@app.get("/api/limits")
async def limits(request: Request):
    try:
        data, stale = await get_limits(hub_of(request))
    except UpstreamError as exc:
        return fail(exc)
    return ok(data, stale, data.get("source") or "")


@app.get("/api/ladder")
async def ladder(request: Request, node: str = Query("")):
    try:
        data, stale = await get_board_ladder(hub_of(request), node)
    except UpstreamError as exc:
        return fail(exc)
    return ok(data, stale, data.get("source") or "")


@app.get("/api/flow")
async def flow(request: Request, node: str = Query(""), kind: str = Query("board")):
    try:
        data, stale = await get_flow(hub_of(request), kind or "board", node or None)
    except UpstreamError as exc:
        return fail(exc)
    return ok(data, stale, data.get("source") or "")


@app.get("/api/lhb")
async def lhb(request: Request):
    try:
        data, stale = await get_lhb(hub_of(request))
    except UpstreamError as exc:
        return fail(exc)
    return ok(data, stale, data.get("source") or "")


@app.get("/api/unusual")
async def unusual(request: Request, node: str = Query("")):
    try:
        data, stale = await get_unusual(hub_of(request), node or None)
    except UpstreamError as exc:
        return fail(exc)
    return ok(data, stale, "行情差分 + 东方财富涨停专题")


@app.get("/api/hot")
async def hot(request: Request, node: str = Query("")):
    try:
        data, stale = await get_hot(hub_of(request), node or None)
    except UpstreamError as exc:
        return fail(exc)
    return ok(data, stale, "东财人气 + 股吧热股 + 同花顺热榜")


@app.get("/api/search")
async def search_api(request: Request, q: str = Query("")):
    try:
        data = await search(hub_of(request), q)
    except UpstreamError as exc:
        return fail(exc)
    return ok(data, source="申万/概念目录 + 东方财富搜索")


def frontend_dist() -> Path:
    configured = os.environ.get("STATIC_DIR")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[2] / "frontend" / "dist"


def _safe_asset(dist: Path, full_path: str) -> Path | None:
    if not full_path or full_path.endswith("/"):
        return None
    root = dist.resolve()
    candidate = (dist / full_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    if candidate.is_file():
        return candidate
    return None


@app.get("/", include_in_schema=False)
@app.get("/{full_path:path}", include_in_schema=False)
async def frontend(full_path: str = ""):
    if full_path == "api" or full_path.startswith("api/"):
        return JSONResponse(status_code=404, content={"ok": False, "error": "没有这个接口"})
    dist = frontend_dist()
    index = dist / "index.html"
    if not index.is_file():
        return JSONResponse(status_code=404, content={"ok": False, "error": "前端尚未构建"})
    asset = _safe_asset(dist, full_path)
    if asset is not None:
        return FileResponse(asset)
    return FileResponse(index)
