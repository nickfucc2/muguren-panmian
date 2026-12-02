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
