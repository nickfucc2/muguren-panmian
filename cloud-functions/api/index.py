"""EdgeOne Cloud Functions 入口：对外路径仍是 /api/*。

平台把 /api 前缀剥掉后再交给本 FastAPI，因此路由写成 /health、/stocks …
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api_router import build_api_router
from app.market import Hub

_hub: Hub | None = None


def hub_of(_request: Request) -> Hub:
    global _hub
    if _hub is None:
        _hub = Hub()
        # Serverless 不跑常驻预热循环；依赖函数实例复用时的内存缓存。
    return _hub


app = FastAPI(title="牧股人 · 短线盘面")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1200)
app.include_router(build_api_router(hub_of))
