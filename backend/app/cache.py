"""短 TTL 缓存、单飞合并，以及失败后的短暂退避。"""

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

    async def fetch(
        self,
        key: str,
        ttl: float,
        factory: Callable[[], Awaitable[object]],
        *,
        stale: float = 600,
        fail_cooldown: float = 8,
    ) -> tuple[object, bool]:
        now = time.monotonic()
        async with self._lock:
            item = self._data.get(key)
            if item and item[1] > now:
                return item[0], False
            if self._fail_until.get(key, 0) > now:
                if item and item[2] > now:
                    return item[0], True
                err = self._fail_error.get(key) or UpstreamError("上游", "刚刚请求失败，稍后再试")
                raise err
            task = self._inflight.get(key)
            if task is None:
                task = asyncio.create_task(factory())
                self._inflight[key] = task

        try:
            value = await task
        except Exception as exc:
            async with self._lock:
                if self._inflight.get(key) is task:
                    self._inflight.pop(key, None)
                err = exc if isinstance(exc, UpstreamError) else UpstreamError("上游", "行情源暂时没有返回")
                self._fail_until[key] = time.monotonic() + fail_cooldown
                self._fail_error[key] = err
                item = self._data.get(key)
                if item and item[2] > time.monotonic():
                    return item[0], True
            raise err
        else:
            async with self._lock:
                if self._inflight.get(key) is task:
                    self._inflight.pop(key, None)
                fresh_until = time.monotonic() + ttl
                self._data[key] = (value, fresh_until, fresh_until + stale)
                self._fail_until.pop(key, None)
            return value, False
