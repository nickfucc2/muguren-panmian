"""短 TTL 缓存、单飞合并、失败退避，以及可选的 stale-while-revalidate。"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable


class UpstreamError(Exception):
    def __init__(self, source: str, message: str):
        super().__init__(message)
        self.source = source


class Store:
    def __init__(self) -> None:
        self._data: dict[str, tuple[object, float, float]] = {}
        self._inflight: dict[str, asyncio.Task] = {}
        self._fail_until: dict[str, float] = {}
        self._fail_error: dict[str, UpstreamError] = {}
        self._lock = asyncio.Lock()
        self._last_sweep = 0.0

    def sweep_expired(self, *, force: bool = False) -> int:
        """只删除已超过备用期限的数据；仍可用于正常响应或故障回退的数据保留。

        本方法不 await，可在持有 ``_lock`` 时调用，也可在 asyncio 单线程里直接调用。
        """
        now = time.monotonic()
        if not force and now - self._last_sweep < 60:
            return 0
        self._last_sweep = now
        expired = [key for key, item in self._data.items() if item[2] <= now]
        for key in expired:
            self._data.pop(key, None)
        expired_fail = [key for key, until in self._fail_until.items() if until <= now]
        for key in expired_fail:
            self._fail_until.pop(key, None)
            self._fail_error.pop(key, None)
        for key in [key for key in self._fail_error if key not in self._fail_until]:
            self._fail_error.pop(key, None)
        return len(expired)

    def seed_stale(self, key: str, value: object, *, stale: float) -> None:
        """在内存里种一份可过期使用的旧照，供 fail_cooldown / prefer_stale 直接返回。"""
        now = time.monotonic()
        item = self._data.get(key)
        if item and item[2] > now:
            return
        # fresh_until 设为已过期，只保留 stale 窗口。
        self._data[key] = (value, now - 1, now + stale)

    async def fetch(
        self,
        key: str,
        ttl: float,
        factory: Callable[[], Awaitable[object]],
        *,
        stale: float = 600,
        fail_cooldown: float = 8,
        prefer_stale: bool = False,
    ) -> tuple[object, bool]:
        now = time.monotonic()
        async with self._lock:
            self.sweep_expired()
            item = self._data.get(key)
            if item and item[1] > now:
                return item[0], False

            if self._fail_until.get(key, 0) > now:
                if item and item[2] > now:
                    return item[0], True
                err = self._fail_error.get(key) or UpstreamError("上游", "刚刚请求失败，稍后再试")
                raise err

            task = self._inflight.get(key)
            usable_stale = item is not None and item[2] > now

            # 有可展示的旧数据：立刻返回，后台刷新。
            if prefer_stale and usable_stale:
                if task is None:
                    task = asyncio.create_task(self._run(key, ttl, factory, stale, fail_cooldown))
                    task.add_done_callback(self._discard_task_error)
                    self._inflight[key] = task
                return item[0], True

            if task is None:
                task = asyncio.create_task(self._run(key, ttl, factory, stale, fail_cooldown))
                task.add_done_callback(self._discard_task_error)
                self._inflight[key] = task

        try:
            value = await task
        except Exception as exc:
            async with self._lock:
                item = self._data.get(key)
                if item and item[2] > time.monotonic():
                    return item[0], True
                if isinstance(exc, UpstreamError):
                    raise
                raise UpstreamError("上游", "行情源暂时没有返回") from exc
        return value, False

    @staticmethod
    def _discard_task_error(task: asyncio.Task) -> None:
        if task.cancelled():
            return
        try:
            task.exception()
        except (asyncio.CancelledError, asyncio.InvalidStateError):
            return

    async def _run(
        self,
        key: str,
        ttl: float,
        factory: Callable[[], Awaitable[object]],
        stale: float,
        fail_cooldown: float,
    ) -> object:
        try:
            value = await factory()
        except Exception as exc:
            async with self._lock:
                if self._inflight.get(key) is asyncio.current_task():
                    self._inflight.pop(key, None)
                err = exc if isinstance(exc, UpstreamError) else UpstreamError("上游", "行情源暂时没有返回")
                self._fail_until[key] = time.monotonic() + fail_cooldown
                self._fail_error[key] = err
            raise err
        async with self._lock:
            if self._inflight.get(key) is asyncio.current_task():
                self._inflight.pop(key, None)
            fresh_until = time.monotonic() + ttl
            self._data[key] = (value, fresh_until, fresh_until + stale)
            self._fail_until.pop(key, None)
            self._fail_error.pop(key, None)
        return value
