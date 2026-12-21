"""牧股人 · 短线盘面 HTTP 接口。

开发时页面由 Vite 提供。生产构建把 frontend/dist 交给本进程：
/api/* 仍是接口，其余路径返回构建产物，找不到的页面回退到 index.html。
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse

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
    return request.app.state.hub


app = FastAPI(title="牧股人 · 短线盘面", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1200)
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
        return FileResponse(asset)
    return FileResponse(index)
