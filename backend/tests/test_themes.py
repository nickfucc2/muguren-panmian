import asyncio
import time

from app.market import Hub, attach_stock_themes, stock_public


def test_stock_public_keeps_level3_and_adds_theme():
    row = stock_public({
        "code": "600519",
        "name": "贵州茅台",
        "industry_name": "白酒",
        "industry_id": "sw3_850101",
        "theme_id": "ths_306750",
        "theme_name": "超级品牌",
        "theme_pct": 4.5,
        "theme_others": [{"name": "白酒概念", "pct": 1.2}],
    })
    assert row["industry_name"] == "白酒"
    assert row["industry_id"] == "sw3_850101"
    assert row["theme_name"] == "超级品牌"
    assert row["theme_id"] == "ths_306750"
    assert row["theme_pct"] == 4.5
    assert row["theme_others"][0]["name"] == "白酒概念"
    empty = stock_public({"code": "000001", "industry_name": "银行"})
    assert empty["theme_name"] == ""
    assert empty["theme_id"] == ""
    assert empty["theme_others"] == []
    assert empty["industry_name"] == "银行"


def test_attach_stock_themes_picks_highest_concept_without_touching_industry():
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
            {"code": "600519", "industry_name": "白酒", "industry_id": "sw3_850101"},
            {"code": "000001", "industry_name": "银行", "industry_id": "sw3_480201"},
        ]
        try:
            await attach_stock_themes(hub, rows)
        finally:
            market._concept_catalog = original
            await hub.aclose()
        assert rows[0]["theme_id"] == "ths_306750"
        assert rows[0]["theme_name"] == "超级品牌"
        assert rows[0]["industry_name"] == "白酒"
        assert rows[0]["industry_id"] == "sw3_850101"
        assert rows[1]["theme_name"] == ""
        assert rows[1]["industry_name"] == "银行"

    asyncio.run(scenario())
