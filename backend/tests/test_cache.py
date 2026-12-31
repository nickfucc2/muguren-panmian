import asyncio

from app.cache import Store, UpstreamError


def test_prefer_stale_returns_old_while_refreshing():
    async def scenario():
        store = Store()
        calls = {"n": 0}

        async def factory():
            calls["n"] += 1
            await asyncio.sleep(0.05)
            return {"n": calls["n"]}

        first, stale = await store.fetch("k", ttl=0.01, factory=factory, stale=2, prefer_stale=True)
        assert first == {"n": 1} and stale is False

        await asyncio.sleep(0.02)
        second, stale2 = await store.fetch("k", ttl=0.01, factory=factory, stale=2, prefer_stale=True)
        assert second == {"n": 1} and stale2 is True

        await asyncio.sleep(0.1)
        third, _stale3 = await store.fetch("k", ttl=10, factory=factory, stale=2, prefer_stale=True)
        assert third["n"] >= 2

    asyncio.run(scenario())


def test_fetch_awaits_when_no_cache():
    async def scenario():
        store = Store()

        async def factory():
            await asyncio.sleep(0.01)
            return "ok"

        value, stale = await store.fetch("empty", ttl=1, factory=factory, prefer_stale=True)
        assert value == "ok" and stale is False

    asyncio.run(scenario())


def test_failed_refresh_still_serves_stale():
    async def scenario():
        store = Store()
        state = {"ok": True}

        async def factory():
            if state["ok"]:
                return "good"
            raise UpstreamError("测", "挂了")

        await store.fetch("f", ttl=0.01, factory=factory, stale=2)
        await asyncio.sleep(0.02)
        state["ok"] = False
        value, stale = await store.fetch("f", ttl=0.01, factory=factory, stale=2, prefer_stale=False)
        assert value == "good" and stale is True

    asyncio.run(scenario())


def test_sweep_keeps_fresh_and_stale_fallback_entries(monkeypatch):
    from app import cache

    clock = {"now": 100.0}
    monkeypatch.setattr(cache.time, "monotonic", lambda: clock["now"])

    async def scenario():
        store = Store()

        async def good():
            return "fresh"

        await store.fetch("live", ttl=50, factory=good, stale=10)
        store.seed_stale("fallback", "old", stale=20)

        clock["now"] = 110.0
        removed = store.sweep_expired(force=True)
        assert removed == 0
        assert "live" in store._data
        assert "fallback" in store._data
        value, stale = await store.fetch("live", ttl=50, factory=good, stale=10)
        assert value == "fresh" and stale is False
        stale_value, stale_flag = await store.fetch(
            "fallback",
            ttl=5,
            factory=good,
            stale=20,
            prefer_stale=True,
        )
        assert stale_value == "old" and stale_flag is True

    asyncio.run(scenario())


def test_sweep_removes_only_fully_expired_entries(monkeypatch):
    from app import cache

    clock = {"now": 100.0}
    monkeypatch.setattr(cache.time, "monotonic", lambda: clock["now"])

    async def scenario():
        store = Store()

        async def good():
            return "data"

        async def bad():
            raise UpstreamError("test", "failed")

        await store.fetch("short", ttl=5, factory=good, stale=10)
        await store.fetch("long", ttl=5, factory=good, stale=1000)
        try:
            await store.fetch("failed", ttl=5, factory=bad, fail_cooldown=8)
        except UpstreamError:
            pass

        clock["now"] = 110.0
        store.sweep_expired(force=True)
        assert "short" in store._data  # 仍可用于故障回退
        assert "failed" not in store._fail_until
        assert "failed" not in store._fail_error
        value, stale = await store.fetch("short", ttl=5, factory=bad, stale=10, prefer_stale=False)
        assert value == "data" and stale is True

        clock["now"] = 115.0
        store.sweep_expired(force=True)
        assert "short" not in store._data
        assert "long" in store._data

        clock["now"] = 119.0
        store.sweep_expired(force=True)
        assert "failed" not in store._fail_until
        assert await store.fetch("short", ttl=5, factory=good, stale=10) == ("data", False)

    asyncio.run(scenario())


def test_sweep_keeps_active_fail_cooldown(monkeypatch):
    from app import cache

    clock = {"now": 100.0}
    monkeypatch.setattr(cache.time, "monotonic", lambda: clock["now"])

    async def scenario():
        store = Store()
        calls = {"n": 0}

        async def bad():
            calls["n"] += 1
            raise UpstreamError("test", "failed")

        try:
            await store.fetch("failed", ttl=5, factory=bad, fail_cooldown=8)
        except UpstreamError:
            pass
        assert calls["n"] == 1

        clock["now"] = 105.0
        store.sweep_expired(force=True)
        assert "failed" in store._fail_until
        try:
            await store.fetch("failed", ttl=5, factory=bad, fail_cooldown=8)
            raise AssertionError("cooldown should still reject")
        except UpstreamError:
            pass
        assert calls["n"] == 1

    asyncio.run(scenario())


def test_sweep_rate_limit_skips_until_forced(monkeypatch):
    from app import cache

    clock = {"now": 100.0}
    monkeypatch.setattr(cache.time, "monotonic", lambda: clock["now"])

    async def scenario():
        store = Store()

        async def good():
            return "data"

        await store.fetch("short", ttl=1, factory=good, stale=1)
        clock["now"] = 103.0
        assert store.sweep_expired() == 0
        assert "short" in store._data
        assert store.sweep_expired(force=True) == 1
        assert "short" not in store._data

    asyncio.run(scenario())
