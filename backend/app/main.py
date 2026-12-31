"""牧股人 · 短线盘面 HTTP 接口。

开发时页面由 Vite 提供。生产构建把 frontend/dist 交给本进程：
/api/* 仍是接口，其余路径返回构建产物，找不到的页面回退到 index.html。
"""

import hashlib
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.api_router import build_api_router
from app.market import Hub


@asynccontextmanager
async def lifespan(app: FastAPI):
    hub = Hub()
    app.state.hub = hub
    hub.start_warmer()
    yield
    await hub.aclose()


def hub_of(request: Request) -> Hub:
    hub: Hub = request.app.state.hub
    if request.url.path != "/api/health":
        hub.note_request()
    return hub


class ApiETagMiddleware(BaseHTTPMiddleware):
    """对 /api/* GET 响应加弱 ETag；休市或数据未变时回 304 零字节，省出站流量且不损体验。"""

    SKIP_PATHS = frozenset({"/api/health", "/api/session"})

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if (
            request.method != "GET"
            or not path.startswith("/api/")
            or path in self.SKIP_PATHS
            or response.status_code != 200
        ):
            return response

        body = b""
        async for chunk in response.body_iterator:
            body += chunk

        etag = f'W/"{hashlib.sha256(body).hexdigest()[:16]}"'
        inm = request.headers.get("if-none-match") or ""
        headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
        headers["etag"] = etag
        headers["cache-control"] = "no-cache"

        if inm and (inm.strip() == etag or etag in [t.strip() for t in inm.split(",")]):
            headers.pop("content-type", None)
            return Response(status_code=304, headers=headers)

        return Response(
            content=body,
            status_code=response.status_code,
            headers=headers,
            media_type=response.media_type,
        )


app = FastAPI(title="牧股人 · 短线盘面", lifespan=lifespan)
# 中间件按 LIFO 包裹：ApiETagMiddleware 在内层先判定 304（跳过 GZip 压缩），GZipMiddleware 在外层压缩 200 响应。
app.add_middleware(ApiETagMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=1200)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)
app.include_router(build_api_router(hub_of), prefix="/api")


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
        headers = {"Cache-Control": "public, max-age=31536000, immutable"} if full_path.startswith("assets/") else None
        return FileResponse(asset, headers=headers)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
