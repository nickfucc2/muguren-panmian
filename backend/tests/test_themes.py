import asyncio
import time

from app.market import Hub, attach_stock_themes, stock_public, theme_board_context


def test_stock_public_keeps_industry_and_adds_theme():
    row = stock_public({
        "code": "600519",
        "name": "贵州茅台",
        "industry_name": "食品饮料",
        "industry_id": "sw1_340000",
        "theme_tags": [
            {"id": "ths_301496", "name": "白酒概念", "pct": 1.2, "role": "relevant"},
            {"id": "ths_306750", "name": "超级品牌", "pct": 4.5, "role": "hot"},
        ],
        "theme_others": [{"name": "国企改革", "pct": None}],
    })
    assert row["industry_name"] == "食品饮料"
    assert row["industry_id"] == "sw1_340000"
    assert [tag["role"] for tag in row["theme_tags"]] == ["relevant", "hot"]
    assert row["theme_others"][0]["name"] == "国企改革"
    empty = stock_public({"code": "000001", "industry_name": "银行"})
    assert empty["theme_tags"] == []
    assert empty["theme_others"] == []
    assert empty["industry_name"] == "银行"


def test_attach_stock_themes_picks_highest_concept_and_tracks_pending():
    async def scenario():
        hub = Hub()
        hub.theme_disk_loaded = True
        hub.theme_members["600519"] = (time.monotonic(), [
            {"cid": "301496", "name": "白酒概念"},
            {"cid": "306750", "name": "超级品牌"},
        ])
        hub.theme_members["000001"] = (time.monotonic(), [])

        async def fake_catalog(_hub):
            return [
                {"id": "ths_301496", "name": "白酒概念", "pct": 1.2},
                {"id": "ths_306750", "name": "超级品牌", "pct": 4.5},
            ]

        import app.market as market

        original = market._concept_catalog
        market._concept_catalog = fake_catalog
        rows = [
            {"code": "600519", "industry_name": "食品饮料", "industry_id": "sw1_340000"},
            {"code": "000001", "industry_name": "银行", "industry_id": "sw1_480000"},
        ]
        try:
            pending = await attach_stock_themes(hub, rows)
            assert pending is False
            assert [(tag["role"], tag["name"]) for tag in rows[0]["theme_tags"]] == [
                ("hot", "超级品牌"),
                ("extra", "白酒概念"),
            ]
            assert rows[0]["industry_name"] == "食品饮料"
            assert rows[0]["industry_id"] == "sw1_340000"
            assert rows[1]["theme_tags"] == []
            assert rows[1]["industry_name"] == "银行"

            pending_board = await attach_stock_themes(
                hub,
                rows,
                scope="board",
                node="ths_301496",
                board_name="白酒概念",
            )
            assert pending_board is False
            assert [(tag["role"], tag["name"]) for tag in rows[0]["theme_tags"]] == [
                ("relevant", "白酒概念"),
                ("hot", "超级品牌"),
            ]

            await attach_stock_themes(hub, rows, scope="strategy")
            assert [(tag["role"], tag["name"]) for tag in rows[0]["theme_tags"]] == [
                ("hot", "超级品牌"),
                ("extra", "白酒概念"),
            ]
        finally:
            market._concept_catalog = original
            await hub.aclose()

    asyncio.run(scenario())


def test_theme_board_context_skips_market_strategy_sw3_and_bare_watchlist():
    catalog = [{"id": "ths_306750", "name": "超级品牌", "pct": 1.0}]
    assert theme_board_context("market", "hs_a", "沪深A股", catalog) is None
    assert theme_board_context("strategy", "strategy", "策略选股", catalog) is None
    assert theme_board_context("codes", "", "自选", catalog) is None
    assert theme_board_context("codes", "sw3_850101", "自选", catalog, {"name": "白酒Ⅲ"}) is None
    assert theme_board_context("board", "sw1_340000", "食品饮料", catalog) == {
        "id": "sw1_340000",
        "name": "食品饮料",
    }
    assert theme_board_context("codes", "ths_306750", "自选", catalog) == {
        "id": "ths_306750",
        "name": "超级品牌",
    }
    assert theme_board_context("board", "cls80457", "芯片产业链", catalog) == {
        "id": "cls80457",
        "name": "芯片产业链",
    }
