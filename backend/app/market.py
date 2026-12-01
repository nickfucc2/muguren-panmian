"""行情聚合。浏览器只访问本服务，由这里去拉腾讯、新浪和东方财富。"""

import asyncio
import json
import re
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from app.cache import Store, UpstreamError
from app.clock import session_info, ttl_for
from app.parsers import (
    board_text,
    downsample,
    fnum,
    is_st_name,
    ladder_for_members,
    ladder_groups,
    node_kind,
    market_of,
    median,
    norm_code,
    parse_concepts,
    parse_em_diff_flow,
    parse_fenbu,
    parse_flow_rows,
    lhb_rows,
    parse_limit_pool,
    parse_minute,
    parse_node_catalog,
    parse_sina_stock,
    parse_suggest,
    parse_tencent_quotes,
    parse_ths_concept_stocks,
    parse_ths_gn_section,
    pinyin_keys,
    SHENWAN_LEVEL1_SOURCE,
    SHENWAN_LEVEL2_SOURCE,
    expand_truncated_sw2,
    shenwan_family,
    shenwan_level1_nodes,
    shenwan_level2_children,
    shenwan_level3_nodes,
    summarize_moves,
    summarize_shenwan_board,
    tencent_symbol,
)
from app.rhythm import close_statuses, is_new_high, march_status, rhythm_action, wider_anchor
from app.score import AdaptInput, compute_adapt
from app.tape import Tape

NODE_RE = re.compile(r"^[A-Za-z0-9_]{1,40}$")
CODE_RE = re.compile(r"^\d{6}$")

INDEXES = [
    ("sh000001", "上证指数"),
    ("sz399001", "深证成指"),
    ("sz399006", "创业板指"),
    ("sh000688", "科创50"),
    ("bj899050", "北证50"),
]

EM_HOSTS = [
    "https://72.push2.eastmoney.com",
    "https://82.push2.eastmoney.com",
    "https://79.push2.eastmoney.com",
    "https://88.push2.eastmoney.com",
    "https://push2.eastmoney.com",
    "https://48.push2.eastmoney.com",
]
SUGGEST_TOKEN = "D43BF722C8E33BDC906FB84D85E326E8"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
THS_HEXIN_JS = Path(__file__).resolve().parent / "ths_hexin_v.js"
THS_CONCEPT_SOURCE = "同花顺概念"
THS_CONCEPT_NOTE = "同花顺概念指数涨幅"


class Hub:
    def __init__(self) -> None:
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(8.0),
            headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
            follow_redirects=True,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
        self.store = Store()
        self.tape = Tape()
        self.em_host: str | None = None
        self.board_meta: dict[str, dict] = {}
        self.sw_members: dict[str, tuple[float, list, bool]] = {}
        self.sw3_map: dict[str, str] = {}
        self.sw3_family_at: dict[str, float] = {}
        self.sw3_tasks: dict[str, asyncio.Task] = {}
        self.ths_history: dict[str, tuple[float, list, list]] = {}
        self.ths_hexin: tuple[float, str] | None = None
        self.ths_concepts: list[dict] = []

    async def aclose(self) -> None:
        await self.http.aclose()


def clean_node(node: str) -> str:
    if not NODE_RE.fullmatch(node or ""):
        raise UpstreamError("参数", "板块编号不合法")
    return node


def clean_codes(raw: str) -> list[str]:
    codes = []
    for piece in (raw or "").split(","):
        code = norm_code(piece)
        if not code:
            continue
        if not CODE_RE.fullmatch(code):
            raise UpstreamError("参数", "股票代码不合法")
        codes.append(code)
    if len(codes) > 60:
        raise UpstreamError("参数", "一次最多查询 60 只股票")
    return codes


def _headers(url: str) -> dict[str, str]:
    if "eastmoney.com" in url:
        return {"Referer": "https://quote.eastmoney.com/"}
    if "sina.com" in url or "sina.cn" in url:
        return {"Referer": "https://finance.sina.com.cn/"}
    if "gtimg.cn" in url or "qq.com" in url:
        return {"Referer": "https://finance.qq.com/"}
    if "10jqka.com.cn" in url:
        return {"Referer": "https://q.10jqka.com.cn/"}
    return {}


def _decode(content: bytes, prefer: str) -> str:
    for encoding in (prefer, "utf-8", "gbk"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", "replace")


async def _request(hub: Hub, url: str, params: dict | None, timeout: float, source: str, prefer: str = "utf-8") -> str:
    try:
        response = await hub.http.get(url, params=params, headers=_headers(url), timeout=timeout)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise UpstreamError(source, "上游暂时没有返回") from exc
    return _decode(response.content, prefer)


async def _json(hub: Hub, url: str, params: dict | None, timeout: float, source: str, prefer: str = "utf-8"):
    text = await _request(hub, url, params, timeout, source, prefer)
    stripped = text.strip()
    if not stripped:
        raise UpstreamError(source, "上游返回是空的")
    try:
        return json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise UpstreamError(source, "上游返回无法解析") from exc


async def _em_json(hub: Hub, path: str, params: dict, source: str, timeout: float = 4.0):
    hosts = list(EM_HOSTS)
    if hub.em_host:
        hosts = [hub.em_host] + [host for host in hosts if host != hub.em_host]
    last: Exception | None = None
    for host in hosts[:4]:
        try:
            payload = await _json(hub, host + path, params, timeout, source)
        except UpstreamError as exc:
            last = exc
            continue
        hub.em_host = host
        return payload
    raise last or UpstreamError(source, "东方财富暂时不可用")


def _blank_board_counts() -> dict:
    return {
        "up": None,
        "down": None,
        "flat": None,
        "speed": None,
        "vs_open": None,
        "limit_up": None,
        "broken": None,
        "limit_down": None,
    }


def _remember_board(hub: Hub, row: dict) -> None:
    if not row.get("id"):
        return
    hub.board_meta[row["id"]] = {
        "pct": row.get("pct"),
        "leader_code": row.get("leader_code") or "",
        "name": row.get("name") or "",
        "source": row.get("source") or "",
        "kind": row.get("kind"),
        "note": row.get("stat_note") or "",
    }


async def get_indices(hub: Hub) -> tuple[dict, bool]:
    info = session_info()

    async def factory():
        symbols = [item[0] for item in INDEXES]
        text = await _request(
            hub,
            "https://qt.gtimg.cn/q=" + ",".join(symbols),
            None,
            8,
            "腾讯行情",
            "gbk",
        )
        quotes = {row["symbol"]: row for row in parse_tencent_quotes(text)}

        async def spark_for(symbol: str) -> tuple[str, list[float]]:
            try:
                minute = await _json(
                    hub,
                    "https://web.ifzq.gtimg.cn/appstock/app/minute/query",
                    {"code": symbol},
                    8,
                    "腾讯分时",
                )
                return symbol, downsample(parse_minute(minute, symbol))
            except UpstreamError:
                return symbol, []

        sparks = dict(await asyncio.gather(*(spark_for(symbol) for symbol, _label in INDEXES)))
        cards = []
        for symbol, label in INDEXES:
            quote = quotes.get(symbol)
            if quote is None or quote.get("price") is None:
                cards.append({"symbol": symbol, "name": label, "price": None, "pct": None, "change": None, "spark": [], "quote_time": None})
                continue
            spark = sparks.get(symbol) or []
            cards.append({
                "symbol": symbol,
                "name": label,
                "price": quote["price"],
                "pct": quote["pct"],
                "change": quote["change"],
                "quote_time": quote.get("quote_time"),
                "quote_date": quote.get("quote_date"),
                "spark": spark,
            })
        dated = [card["quote_date"] for card in cards if card.get("quote_date")]
        timed = [card["quote_time"] for card in cards if card.get("quote_time")]
        if not any(card.get("price") is not None for card in cards):
            raise UpstreamError("腾讯行情", "指数报价是空的")
        return {
            "items": cards,
            "quote_time": max(timed) if timed else None,
            "quote_date": max(dated) if dated else None,
            "session": info["label"],
        }

    data, stale = await hub.store.fetch("indices", ttl_for("indices", info), factory, stale=900)
    return data, stale


GLOBAL_SECIDS = (
    ("100.NDX", "NDX", "纳指"),
    ("100.DJIA", "DJIA", "道指"),
    ("100.HSI", "HSI", "恒生指数"),
    ("100.N225", "N225", "日经225"),
)


async def get_global(hub: Hub) -> tuple[dict, bool]:
    info = session_info()

    async def factory():
        payload = await _em_json(
            hub,
            "/api/qt/ulist.np/get",
            {
                "fltt": 2,
                "fields": "f2,f3,f4,f12,f14",
                "secids": ",".join(item[0] for item in GLOBAL_SECIDS),
            },
            "东方财富外围指数",
            6,
        )
        diff = ((payload.get("data") or {}).get("diff")) or []
        by_code = {item.get("f12"): item for item in diff if isinstance(item, dict)}
        items = []
        for _secid, code, label in GLOBAL_SECIDS:
            item = by_code.get(code)
            price = fnum(item.get("f2")) if item else None
            if price is None:
                continue
            items.append({
                "symbol": code,
                "name": label,
                "price": price,
                "pct": fnum(item.get("f3")),
                "change": fnum(item.get("f4")),
                "quote_time": None,
                "quote_date": None,
            })
        if not items:
            raise UpstreamError("东方财富外围指数", "外围指数是空的")
        return {"items": items, "source": "东方财富"}

    return await hub.store.fetch("global", ttl_for("heavy", info), factory, stale=1800)


async def _pool_date(hub: Hub) -> str:
    try:
        data, _stale = await get_indices(hub)
        quote = data.get("quote_date") or ""
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", quote):
            return quote.replace("-", "")
    except UpstreamError:
        pass
    return session_info()["now"][:10].replace("-", "")


async def _zt(hub: Hub, kind: str, path: str) -> dict:
    info = session_info()
    trade_date = await _pool_date(hub)

    async def factory():
        payload = await _json(
            hub,
            "https://push2ex.eastmoney.com" + path,
            {
                "ut": "7eea3edcaed734bea9cbfc24409ed989",
                "dpt": "wz.ztzt",
                "Pageindex": 0,
                "pagesize": 500,
                "sort": "fbt:asc",
                "date": trade_date,
            },
            8,
            "东方财富涨停专题",
        )
        if not isinstance(payload, dict) or payload.get("rc") not in (0, None) or not isinstance(payload.get("data"), dict):
            raise UpstreamError("东方财富涨停专题", "涨跌停池没有返回")
        return parse_limit_pool(payload, kind)

    data, _stale = await hub.store.fetch(f"pool-{kind}", ttl_for("heavy", info), factory, stale=900)
    return data


async def get_pools(hub: Hub) -> dict:
    zt = await _zt(hub, "zt", "/getTopicZTPool")
    zb = await _zt(hub, "zb", "/getTopicZBPool")
    dt = await _zt(hub, "dt", "/getTopicDTPool")
    hub.tape.note_pools(zt["rows"], zb["rows"], session_info()["active"])
    return {"zt": zt, "zb": zb, "dt": dt}


async def get_breadth(hub: Hub) -> tuple[dict, bool]:
    info = session_info()

    async def factory():
        errors = []
        breadth = None
        pools = None
        try:
            payload = await _json(
                hub,
                "https://push2ex.eastmoney.com/getTopicZDFenBu",
                {"ut": "7eea3edcaed734bea9cbfc24409ed989", "dpt": "wz.ztzt"},
                8,
                "东方财富涨跌分布",
            )
            breadth = parse_fenbu(payload)
        except UpstreamError as exc:
            errors.append(str(exc))
        try:
            pools = await get_pools(hub)
        except UpstreamError as exc:
            errors.append(str(exc))
        if breadth is None and pools is None:
            raise UpstreamError("东方财富", "涨跌分布和涨跌停池都没有返回")
        zt_rows = pools["zt"]["rows"] if pools else []
        zb_rows = pools["zb"]["rows"] if pools else []
        dt_rows = pools["dt"]["rows"] if pools else []
        limit_up = pools["zt"]["total"] if pools else None
        broken = pools["zb"]["total"] if pools else None
        limit_down = pools["dt"]["total"] if pools else None
        broken_rate = None
        if limit_up is not None and broken is not None and (limit_up + broken) > 0:
            broken_rate = broken / (limit_up + broken) * 100
        up = breadth["up"] if breadth else None
        down = breadth["down"] if breadth else None
        flat = breadth["flat"] if breadth else None
        ratio = None
        if up is not None and down is not None and flat is not None and (up + down + flat) > 0:
            ratio = up / (up + down + flat) * 100
        return {
            "up": up,
            "down": down,
            "flat": flat,
            "up_ratio": ratio,
            "limit_up": limit_up,
            "broken": broken,
            "limit_down": limit_down,
            "broken_rate": broken_rate,
            "quote_date": (breadth or {}).get("quote_date") or (pools or {}).get("zt", {}).get("quote_date"),
            "errors": errors,
            "samples": {"zt": len(zt_rows), "zb": len(zb_rows), "dt": len(dt_rows)},
            "note": "上涨、下跌、平盘来自东方财富涨跌分布；涨停、炸板、跌停来自涨停专题。炸板率 = 炸板 / (涨停 + 炸板)。",
        }

    return await hub.store.fetch("breadth", ttl_for("heavy", info), factory, stale=900)


async def _flow_pages(hub: Hub, fenlei: str) -> list[dict]:
    rows = []
    for page in range(1, 7):
        payload = await _json(
            hub,
            "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssl_bkzj_bk",
            {"page": page, "num": 80, "sort": "netamount", "asc": 0, "fenlei": fenlei},
            8,
            "新浪资金流",
        )
        batch = parse_flow_rows(payload)
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < 80:
            break
    if not rows:
        raise UpstreamError("新浪资金流", "资金流列表是空的")
    return rows


async def _sw_members(hub: Hub, node_id: str) -> tuple[list[dict], bool]:
    cached = hub.sw_members.get(node_id)
    if cached and time.monotonic() - cached[0] < 150:
        return cached[1], cached[2]
    last: Exception | None = None
    for _attempt in range(2):
        try:
            rows, truncated = await _sina_stocks(hub, node_id, 8, 100, "symbol")
            hub.sw_members[node_id] = (time.monotonic(), rows, truncated)
            return rows, truncated
        except UpstreamError as exc:
            last = exc
    raise last or UpstreamError(SHENWAN_LEVEL1_SOURCE, "申万成分股暂时没有返回")


async def _shenwan_industry_rows(hub: Hub) -> list[dict]:
    """申万2021一级。成分来自新浪行情里标明申万一级的节点，不用东财行业，也不退回新浪行业。"""
    last: Exception | None = None
    catalog = None
    for _attempt in range(2):
        try:
            catalog = await _catalog(hub)
            break
        except UpstreamError as exc:
            last = exc
    if catalog is None:
        raise last or UpstreamError(SHENWAN_LEVEL1_SOURCE, "申万行业目录暂时没有返回")
    try:
        nodes = shenwan_level1_nodes(catalog)
    except ValueError as exc:
        raise UpstreamError(SHENWAN_LEVEL1_SOURCE, "拿到的行业目录不是申万2021一级") from exc

    semaphore = asyncio.Semaphore(4)

    async def load(node: dict):
        async with semaphore:
            try:
                stocks, _truncated = await _sw_members(hub, node["id"])
            except UpstreamError:
                return None
            if not stocks:
                return None
            return summarize_shenwan_board(node, stocks)

    loaded = await asyncio.gather(*(load(node) for node in nodes))
    rows = [row for row in loaded if row and row.get("pct") is not None]
    if len(rows) < 24:
        raise UpstreamError(SHENWAN_LEVEL1_SOURCE, "申万一级成分行情不完整")
    try:
        pools = await get_pools(hub)
    except UpstreamError:
        pools = None
    if pools:
        zt = {item["code"] for item in pools["zt"]["rows"]}
        zb = {item["code"] for item in pools["zb"]["rows"]}
        dt = {item["code"] for item in pools["dt"]["rows"]}
        for row in rows:
            cached = hub.sw_members.get(row["id"])
            codes = {stock["code"] for stock in (cached[1] if cached else [])}
            row["limit_up"] = len(codes & zt)
            row["broken"] = len(codes & zb)
            row["limit_down"] = len(codes & dt)
    return rows


async def _load_catalog(hub: Hub) -> list[dict]:
    last: Exception | None = None
    for _attempt in range(2):
        try:
            return await _catalog(hub)
        except UpstreamError as exc:
            last = exc
    raise last or UpstreamError(SHENWAN_LEVEL1_SOURCE, "申万行业目录暂时没有返回")


async def _shenwan_level2_rows(hub: Hub, parent_id: str) -> list[dict]:
    """某个申万2021一级下面的二级。对不上二级时直接失败，不改用别的行业分类。"""
    catalog = await _load_catalog(hub)
    try:
        children = shenwan_level2_children(catalog, parent_id)
    except ValueError as exc:
        raise UpstreamError(SHENWAN_LEVEL2_SOURCE, str(exc)) from exc
    parent = next(row for row in catalog if row.get("id") == parent_id)
    semaphore = asyncio.Semaphore(4)

    async def load(node: dict):
        async with semaphore:
            try:
                stocks, _truncated = await _sw_members(hub, node["id"])
            except UpstreamError:
                return None
            if not stocks:
                return None
            board = summarize_shenwan_board(node, stocks, level=2)
            board["parent_id"] = parent_id
            board["parent_name"] = parent.get("name") or ""
            return board

    loaded = await asyncio.gather(*(load(node) for node in children))
    rows = [row for row in loaded if row and row.get("pct") is not None]
    if not rows:
        raise UpstreamError(SHENWAN_LEVEL2_SOURCE, "这个申万一级的二级行情没有返回")
    try:
        pools = await get_pools(hub)
    except UpstreamError:
        pools = None
    if pools:
        zt = {item["code"] for item in pools["zt"]["rows"]}
        zb = {item["code"] for item in pools["zb"]["rows"]}
        dt = {item["code"] for item in pools["dt"]["rows"]}
        for row in rows:
            cached = hub.sw_members.get(row["id"])
            codes = {stock["code"] for stock in (cached[1] if cached else [])}
            row["limit_up"] = len(codes & zt)
            row["broken"] = len(codes & zb)
            row["limit_down"] = len(codes & dt)
    return rows


async def _ths_hexin_v(hub: Hub) -> str:
    """同花顺 ajax 需要 hexin-v。按服务器时间现算，缓存约 90 秒。"""
    cached = hub.ths_hexin
    if cached and time.monotonic() - cached[0] < 90 and cached[1]:
        return cached[1]
    try:
        time_js = await _request(hub, "https://s.thsi.cn/js/chameleon/time.1.js", None, 8, "同花顺")
        matched = re.search(r"TOKEN_SERVER_TIME\s*=\s*([\d.]+)", time_js)
        server_time = int(float(matched.group(1))) if matched else int(time.time())
    except UpstreamError:
        server_time = int(time.time())
    opts = json.dumps({"serverTime": server_time, "userAgent": USER_AGENT})
    script = (
        "const { buildFingerprint, encodeHexinV } = require(process.argv[1]);"
        "process.stdout.write(encodeHexinV(buildFingerprint(JSON.parse(process.argv[2]))));"
    )
    proc = await asyncio.create_subprocess_exec(
        "node",
        "-e",
        script,
        str(THS_HEXIN_JS),
        opts,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    token = (stdout or b"").decode().strip()
    if proc.returncode != 0 or not token:
        detail = (stderr or b"").decode().strip() or "没有算出 hexin-v"
        raise UpstreamError("同花顺", detail)
    hub.ths_hexin = (time.monotonic(), token)
    return token


async def _ths_ajax(hub: Hub, url: str, referer: str) -> str:
    token = await _ths_hexin_v(hub)
    headers = {
        **hub.http.headers,
        "Referer": referer,
        "X-Requested-With": "XMLHttpRequest",
        "hexin-v": token,
        "Cookie": f"v={token}",
        "Accept": "text/html, */*; q=0.01",
    }
    try:
        response = await hub.http.get(url, headers=headers, timeout=12.0)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise UpstreamError("同花顺概念", "概念接口暂时不可用") from exc
    return _decode(response.content, "gbk")


async def _ths_concept_members(hub: Hub, cid: str, max_pages: int = 8) -> tuple[list[dict], bool]:
    """同花顺概念成分。每页约 10 只，默认最多 8 页。"""
    node = f"ths_{cid}"
    cached = hub.sw_members.get(node)
    if cached and time.monotonic() - cached[0] < 150:
        return cached[1], cached[2]
    first = await _ths_ajax(
        hub,
        f"https://q.10jqka.com.cn/gn/detail/field/199112/order/desc/page/1/ajax/1/code/{cid}/",
        f"https://q.10jqka.com.cn/gn/detail/code/{cid}/",
    )
    page_rows, total_pages = parse_ths_concept_stocks(first)
    rows = list(page_rows)
    pages = min(total_pages, max_pages)
    if pages > 1:
        semaphore = asyncio.Semaphore(4)

        async def load(page: int):
            async with semaphore:
                html = await _ths_ajax(
                    hub,
                    f"https://q.10jqka.com.cn/gn/detail/field/199112/order/desc/page/{page}/ajax/1/code/{cid}/",
                    f"https://q.10jqka.com.cn/gn/detail/code/{cid}/",
                )
                more, _total = parse_ths_concept_stocks(html)
                return more

        extras = await asyncio.gather(*(load(page) for page in range(2, pages + 1)))
        seen = {row["code"] for row in rows}
        for batch in extras:
            for row in batch:
                if row["code"] in seen:
                    continue
                seen.add(row["code"])
                rows.append(row)
    truncated = total_pages > max_pages
    hub.sw_members[node] = (time.monotonic(), rows, truncated)
    return rows, truncated


async def _concept_rows(hub: Hub) -> list[dict]:
    """同花顺概念。榜单涨跌幅用概念指数；点进去再按成分股拉明细。"""
    html = await _ths_ajax(
        hub,
        "https://q.10jqka.com.cn/gn/index/field/199112/sort/desc/page/1/ajax/1/",
        "https://q.10jqka.com.cn/gn/",
    )
    try:
        rows = parse_ths_gn_section(html)
    except ValueError as exc:
        raise UpstreamError("同花顺概念", str(exc)) from exc
    hub.ths_concepts = rows
    for row in rows:
        row["source"] = THS_CONCEPT_SOURCE
        row["standard"] = THS_CONCEPT_SOURCE
        row["stat_note"] = THS_CONCEPT_NOTE
    return [row for row in rows if row.get("pct") is not None]


async def get_boards(hub: Hub, kind: str, parent: str | None = None) -> tuple[dict, bool]:
    info = session_info()
    if kind not in {"industry", "concept"}:
        raise UpstreamError("参数", "板块类型只能是行业或概念")
    if parent and kind != "industry":
        raise UpstreamError("参数", "只有申万一级可以展开二级")
    if parent and not re.fullmatch(r"sw1_\d{6}", parent):
        raise UpstreamError("参数", "申万一级编号不正确")

    async def factory():
        if kind == "industry" and parent:
            rows = await _shenwan_level2_rows(hub, parent)
            source = SHENWAN_LEVEL2_SOURCE
        elif kind == "industry":
            rows = await _shenwan_industry_rows(hub)
            source = SHENWAN_LEVEL1_SOURCE
        else:
            rows = await _concept_rows(hub)
            source = THS_CONCEPT_SOURCE
        active = info["active"]
        cleaned = []
        for row in rows:
            if row.get("pct") is None or not row.get("id"):
                continue
            hub.tape.record_board(row["id"], row["pct"], active)
            speed = hub.tape.board_speed(row["id"], active)
            cleaned.append({**_blank_board_counts(), **row, "speed": speed})
            _remember_board(hub, cleaned[-1])
        cleaned.sort(key=lambda item: item["pct"], reverse=True)
        return {"kind": kind, "source": source, "items": cleaned}

    if kind == "industry":
        ttl = 90 if info["active"] else 300
        stale = 1800
    else:
        ttl = 90 if info["active"] else 300
        stale = 1200
    cache_key = f"boards-sw2-{parent}" if parent else f"boards-{kind}"
    return await hub.store.fetch(cache_key, ttl, factory, stale=stale, fail_cooldown=20)


async def _sina_stocks(hub: Hub, node: str, pages: int, num: int, sort: str) -> tuple[list[dict], bool]:
    rows = []
    seen = set()
    truncated = False
    for page in range(1, pages + 1):
        payload = await _json(
            hub,
            "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData",
            {"page": page, "num": num, "sort": sort, "asc": 0, "node": node, "symbol": ""},
            8,
            "新浪行情",
        )
        if payload is None:
            break
        if isinstance(payload, dict) and payload.get("__ERROR"):
            raise UpstreamError("新浪行情", payload.get("__ERRORMSG") or "板块成分查询失败")
        if not isinstance(payload, list):
            raise UpstreamError("新浪行情", "成分股格式异常")
        fresh = 0
        for item in payload:
            if not isinstance(item, dict):
                continue
            parsed = parse_sina_stock(item)
            if parsed is None or parsed["code"] in seen:
                continue
            seen.add(parsed["code"])
            rows.append(parsed)
            fresh += 1
        if fresh == 0 or len(payload) < num:
            break
        if page == pages and len(payload) >= num:
            truncated = True
    return rows, truncated


async def _enrich_tencent(hub: Hub, rows: list[dict]) -> None:
    symbols = [tencent_symbol(row["code"]) for row in rows]
    found: dict[str, dict] = {}
    for offset in range(0, len(symbols), 40):
        chunk = symbols[offset:offset + 40]
        if not chunk:
            continue
        text = await _request(hub, "https://qt.gtimg.cn/q=" + ",".join(chunk), None, 8, "腾讯行情", "gbk")
        for quote in parse_tencent_quotes(text):
            found[quote["code"]] = quote
    for row in rows:
        quote = found.get(row["code"])
        if not quote:
            continue
        if row.get("volume_ratio") is None and quote.get("volume_ratio") is not None:
            row["volume_ratio"] = quote["volume_ratio"]
        if row.get("amplitude") is None and quote.get("amplitude") is not None:
            row["amplitude"] = quote["amplitude"]
        if row.get("price") is None and quote.get("price") is not None:
            row["price"] = quote["price"]
            row["pct"] = quote.get("pct")
            row["change"] = quote.get("change")


def _score_rows(hub: Hub, rows: list[dict], pools: dict | None, industry_pct, industry_note: str | None, leader_code: str | None, board_id: str | None) -> None:
    info = session_info()
    active = info["active"]
    zt = {row["code"]: row for row in (pools or {}).get("zt", {}).get("rows", [])}
    zb = {row["code"]: row for row in (pools or {}).get("zb", {}).get("rows", [])}
    dt = {row["code"] for row in (pools or {}).get("dt", {}).get("rows", [])}
    pools_ok = pools is not None
    if board_id and industry_pct is not None:
        hub.tape.record_board(board_id, industry_pct, active)
    industry_speed = hub.tape.board_speed(board_id, active) if board_id else None
    for row in rows:
        hub.tape.record_stock(row["code"], row["name"], row.get("price"), row.get("pct"), row.get("amount"), row.get("volume_ratio"), active)
        speed = hub.tape.stock_speed(row["code"], active)
        row["speed"] = speed
        zt_row = zt.get(row["code"])
        zb_row = zb.get(row["code"])
        consecutive = None
        seal = None
        at_limit = None
        broken = None
        if pools_ok:
            at_limit = zt_row is not None
            if zt_row is not None and zt_row.get("boards"):
                consecutive = zt_row["boards"]
            if zt_row is not None:
                seal = zt_row.get("seal")
                broken = zt_row.get("broken") or 0
            elif zb_row is not None:
                broken = zb_row.get("broken") or 1
            else:
                broken = 0
        if zt_row is not None:
            row["limit_text"] = board_text(zt_row)
        else:
            row["limit_text"] = None
        row["adapt"] = compute_adapt(AdaptInput(
            name=row.get("name"),
            pct=row.get("pct"),
            industry_pct=industry_pct,
            speed=speed,
            industry_speed=industry_speed,
            turnover=row.get("turnover"),
            volume_ratio=row.get("volume_ratio"),
            amount=row.get("amount"),
            amplitude=row.get("amplitude"),
            consecutive_boards=consecutive,
            is_leader=(row["code"] == leader_code) if leader_code else None,
            seal_amount=seal if at_limit else None,
            float_mv=row.get("float_mv"),
            at_limit_up=at_limit,
            broken_times=broken,
            industry_note=industry_note,
        ))
        row["score"] = row["adapt"]["score"]
        row["in_limit_down"] = row["code"] in dt if pools_ok else False
        if len(rows) > 1:
            ranked = sorted((row for row in rows if row.get("amount") is not None), key=lambda item: item["amount"], reverse=True)
            for index, row in enumerate(ranked, start=1):
                row["amount_rank"] = index
        for row in rows:
            row.setdefault("amount_rank", None)


def _summary(rows: list[dict], pools: dict | None) -> dict:
    moves = summarize_moves([row.get("pct") for row in rows])
    opens = [row["vs_open"] for row in rows if row.get("vs_open") is not None]
    zt = {row["code"] for row in (pools or {}).get("zt", {}).get("rows", [])}
    zb = {row["code"] for row in (pools or {}).get("zb", {}).get("rows", [])}
    dt = {row["code"] for row in (pools or {}).get("dt", {}).get("rows", [])}
    codes = {row["code"] for row in rows}
    return {
        "up": moves["up"],
        "down": moves["down"],
        "flat": moves["flat"],
        "vs_open": median(opens),
        "limit_up": len(codes & zt) if pools else None,
        "broken": len(codes & zb) if pools else None,
        "limit_down": len(codes & dt) if pools else None,
        "count": len(rows),
    }


async def _load_level3_family(hub: Hub, family: str | None) -> None:
    """只拉一个申万一级下面的三级成分。全市场那一档不在个股请求里等。"""
    catalog = await _load_catalog(hub)
    nodes = shenwan_level3_nodes(catalog)
    if family:
        nodes = [row for row in nodes if shenwan_family(str(row.get("id") or "")) == family]
        if not nodes:
            raise UpstreamError("申万三级", "这个行业没有申万三级")
    semaphore = asyncio.Semaphore(6)
    loaded = 0

    async def load(node: dict):
        nonlocal loaded
        async with semaphore:
            try:
                stocks, _truncated = await _sina_stocks(hub, node["id"], 2, 100, "symbol")
            except UpstreamError:
                return
            if not stocks:
                return
            loaded += 1
            name = str(node.get("name") or "")
            for stock in stocks:
                code = stock.get("code")
                if code and name and code not in hub.sw3_map:
                    hub.sw3_map[code] = name

    await asyncio.gather(*(load(node) for node in nodes))
    if family:
        if loaded < max(1, len(nodes) // 2):
            raise UpstreamError("申万三级", "三级成分不完整，没有写入细分")
        hub.sw3_family_at[family] = time.monotonic()
        return
    if loaded < 250 or len(hub.sw3_map) < 2500:
        raise UpstreamError("申万三级", "三级成分不完整，没有写入细分")
    hub.sw3_family_at["*"] = time.monotonic()


async def _shenwan_level3_by_code(hub: Hub, family: str | None) -> dict[str, str]:
    """股票代码到申万2021三级名称。同一级的对照缓存 6 小时。"""
    key = family or "*"
    fresh = hub.sw3_family_at.get(key)
    if fresh and time.monotonic() - fresh < 6 * 3600:
        return hub.sw3_map
    task = hub.sw3_tasks.get(key)
    if task is None or task.done():
        task = asyncio.create_task(_load_level3_family(hub, family))
        hub.sw3_tasks[key] = task
    await task
    return hub.sw3_map


async def _attach_level3(hub: Hub, rows: list[dict], node: str | None) -> None:
    family = shenwan_family(node) if node and str(node).startswith("sw") else None
    if family is None:
        names = hub.sw3_map
    else:
        try:
            names = await _shenwan_level3_by_code(hub, family)
        except (UpstreamError, ValueError):
            names = hub.sw3_map
    for row in rows:
        row["industry_name"] = names.get(row["code"]) or ""


async def get_stock_list(hub: Hub, *, node: str | None, codes: list[str] | None, scope: str) -> tuple[dict, bool]:
    info = session_info()
    if scope == "codes":
        key = "codes:" + ",".join(codes or [])
        ttl = ttl_for("stocks", info)
    elif scope == "market":
        node = clean_node(node or "hs_a")
        key = f"market:{node}"
        ttl = ttl_for("stocks", info)
    else:
        node = clean_node(node or "")
        key = f"board:{node}"
        ttl = ttl_for("stocks", info)

    async def factory():
        truncated = False
        early_level3: asyncio.Task | None = None
        if scope == "board" and node and str(node).startswith("sw"):
            family = shenwan_family(node)
            if family:
                early_level3 = asyncio.create_task(_shenwan_level3_by_code(hub, family))
        if scope == "codes":
            wanted = codes or []
            if not wanted:
                raise UpstreamError("参数", "没有自选代码")
            text = await _request(
                hub,
                "https://qt.gtimg.cn/q=" + ",".join(tencent_symbol(code) for code in wanted),
                None,
                8,
                "腾讯行情",
                "gbk",
            )
            quotes = {row["code"]: row for row in parse_tencent_quotes(text)}
            rows = []
            for code in wanted:
                quote = quotes.get(code)
                if not quote:
                    continue
                name = quote.get("name") or ""
                price = quote.get("price")
                prev = quote.get("prev_close")
                high = quote.get("high")
                low = quote.get("low")
                opened = quote.get("open")
                amplitude = quote.get("amplitude")
                if amplitude is None and prev and high is not None and low is not None:
                    amplitude = (high - low) / prev * 100
                vs_open = (price / opened - 1) * 100 if price is not None and opened else None
                rows.append({
                    "code": code,
                    "symbol": quote.get("symbol") or "",
                    "name": name,
                    "price": price,
                    "pct": quote.get("pct"),
                    "change": quote.get("change"),
                    "open": opened,
                    "high": high,
                    "low": low,
                    "prev_close": prev,
                    "amount": quote.get("amount"),
                    "turnover": quote.get("turnover"),
                    "float_mv": quote.get("float_mv"),
                    "total_mv": quote.get("total_mv"),
                    "amplitude": amplitude,
                    "vs_open": vs_open,
                    "volume_ratio": quote.get("volume_ratio"),
                    "time": quote.get("quote_time") or "",
                    "market": market_of(code),
                    "st": is_st_name(name),
                })
            slice_note = "自选不和板块比较，适配度会和成分股表里的分数不同。成交额序在自选里不排名次。"
            industry_pct = None
            industry_note = None
            leader = None
            board_name = "自选"
        else:
            if scope == "board" and node:
                if str(node).startswith("sw2_"):
                    family = shenwan_family(node)
                    if family:
                        await get_boards(hub, "industry", parent=f"sw1_{family}000")
                elif str(node).startswith("sw"):
                    await get_boards(hub, "industry")
                elif str(node).startswith("ths_") and node not in hub.board_meta:
                    await get_boards(hub, "concept")
                elif str(node).startswith(("gn_", "chgn_")) and node not in hub.board_meta:
                    await get_boards(hub, "concept")
            pages = 1 if scope == "market" else (8 if str(node).startswith("sw") else 4)
            num = 100
            sort = "symbol" if str(node).startswith(("sw", "ths_", "gn_", "chgn_")) else "changepercent"
            cached = hub.sw_members.get(node or "")
            if cached and time.monotonic() - cached[0] < 150:
                rows, truncated = cached[1], cached[2]
            elif str(node).startswith("ths_"):
                cid = str(node).split("_", 1)[1]
                rows, truncated = await _ths_concept_members(hub, cid, 8)
            else:
                rows, truncated = await _sina_stocks(hub, node, pages, num, sort)
                if str(node).startswith("sw"):
                    hub.sw_members[node] = (time.monotonic(), rows, truncated)
            try:
                await _enrich_tencent(hub, rows)
            except UpstreamError:
                pass
            meta = hub.board_meta.get(node or "")
            pcts = [row["pct"] for row in rows if row.get("pct") is not None]
            if meta and meta.get("pct") is not None and scope == "board":
                industry_pct = meta["pct"]
                industry_note = meta.get("note") or "板块公布均涨幅"
                leader = meta.get("leader_code") or None
                board_name = meta.get("name") or node
            elif scope == "board" and pcts:
                industry_pct = sum(pcts) / len(pcts)
                industry_note = "成分涨幅简单平均"
                leader_row = max(rows, key=lambda item: item["pct"] if item.get("pct") is not None else -999)
                leader = leader_row["code"] if leader_row.get("pct") is not None else None
                board_name = (meta or {}).get("name") or node
            else:
                industry_pct = None
                industry_note = None
                leader = None
                board_name = (meta or {}).get("name") or ("沪深A股涨幅前排" if node == "hs_a" else node)
            if scope == "market":
                slice_note = "只取该市场涨幅排序的前 100 只，不是全市场逐只打分。相对行业强度不计。"
            elif str(node).startswith("sw2_") and truncated:
                slice_note = "申万二级成分较多，这里最多展示前 800 只。量比来自腾讯行情。"
            elif str(node).startswith("sw2_"):
                slice_note = "成分股按申万二级节点拉取，量比来自腾讯行情。"
            elif str(node).startswith("sw") and truncated:
                slice_note = "申万成分较多，这里最多展示前 800 只。量比来自腾讯行情。"
            elif str(node).startswith("sw"):
                slice_note = "成分股按申万一级节点拉取，量比来自腾讯行情。"
            elif str(node).startswith("ths_") and truncated:
                slice_note = "同花顺概念成分较多，这里最多展示前 80 只。量比来自腾讯行情。"
            elif str(node).startswith("ths_"):
                slice_note = "成分股按同花顺概念节点拉取，量比来自腾讯行情。"
            elif truncated:
                slice_note = "成分较多，这里最多展示前 400 只。"
            else:
                slice_note = "成分股来自公开行情，量比来自腾讯行情。"
        pools = None
        try:
            pools = await get_pools(hub)
        except UpstreamError:
            pools = None
        _score_rows(hub, rows, pools, industry_pct, industry_note, leader, node if scope == "board" else None)
        await _attach_level3(hub, rows, node if scope == "board" else None)
        if early_level3 is not None:
            try:
                await early_level3
            except (UpstreamError, ValueError):
                pass
        summary = _summary(rows, pools)
        summary["vs_open"] = summary["vs_open"] if scope == "board" else None
        return {
            "scope": scope,
            "node": node,
            "name": board_name,
            "industry_pct": industry_pct,
            "industry_note": industry_note,
            "leader_code": leader,
            "truncated": truncated,
            "slice_note": slice_note,
            "summary": summary,
            "items": rows,
            "source": "新浪行情 + 腾讯行情" if scope != "codes" else "腾讯行情",
        }

    return await hub.store.fetch(key, ttl, factory, stale=600)


async def get_stock_detail(hub: Hub, code: str, industry_pct: float | None, leader: bool | None, industry_name: str | None) -> tuple[dict, bool]:
    code = norm_code(code)
    if not CODE_RE.fullmatch(code):
        raise UpstreamError("参数", "股票代码不合法")
    info = session_info()

    async def factory():
        text = await _request(hub, "https://qt.gtimg.cn/q=" + tencent_symbol(code), None, 8, "腾讯行情", "gbk")
        quotes = parse_tencent_quotes(text)
        quote = next((item for item in quotes if item["code"] == code), None)
        if quote is None or quote.get("price") is None:
            raise UpstreamError("腾讯行情", "没有这只股票的报价")
        concepts = None
        concepts_error = None
        secid_market = "1" if tencent_symbol(code).startswith("sh") else "0"
        try:
            payload = await _em_json(
                hub,
                "/api/qt/slist/get",
                {
                    "fltt": 2,
                    "secid": f"{secid_market}.{code}",
                    "spt": 3,
                    "pi": 0,
                    "pz": 12,
                    "fields": "f12,f14,f3",
                    "np": 1,
                    "ut": "bd1d9ddb04089700cf9c27f6f7426281",
                },
                "东方财富板块",
                4,
            )
            concepts = parse_concepts(payload)
        except UpstreamError:
            concepts_error = "相关板块暂时拉不到"
        pools = None
        try:
            pools = await get_pools(hub)
        except UpstreamError:
            pools = None
        row = {
            "code": code,
            "name": quote.get("name") or "",
            "price": quote.get("price"),
            "pct": quote.get("pct"),
            "change": quote.get("change"),
            "open": quote.get("open"),
            "high": quote.get("high"),
            "low": quote.get("low"),
            "prev_close": quote.get("prev_close"),
            "amount": quote.get("amount"),
            "turnover": quote.get("turnover"),
            "float_mv": quote.get("float_mv"),
            "total_mv": quote.get("total_mv"),
            "amplitude": quote.get("amplitude"),
            "volume_ratio": quote.get("volume_ratio"),
            "time": quote.get("quote_time"),
            "market": market_of(code),
            "st": is_st_name(quote.get("name") or ""),
        }
        if leader is True:
            leader_code = code
        elif leader is False:
            leader_code = "__not_leader__"
        else:
            leader_code = None
        _score_rows(
            hub,
            [row],
            pools,
            industry_pct,
            "所选板块均涨幅" if industry_pct is not None else None,
            leader_code,
            None,
        )
        zt_row = None
        if pools:
            zt_row = next((item for item in pools["zt"]["rows"] if item["code"] == code), None)
        derived_industry = ""
        for concept in concepts or []:
            concept_name = concept.get("name") or ""
            if concept_name.endswith(("Ⅱ", "Ⅲ")):
                derived_industry = concept_name
                break
        return {
            "quote": row,
            "concepts": concepts,
            "concepts_error": concepts_error,
            "industry_name": industry_name or (zt_row or {}).get("industry") or derived_industry,
            "limit_text": board_text(zt_row) if zt_row else None,
            "source": "腾讯行情",
        }

    return await hub.store.fetch(f"detail:{code}:{industry_pct}:{leader}", ttl_for("stocks", info), factory, stale=120)


async def get_limits(hub: Hub) -> tuple[dict, bool]:
    info = session_info()

    async def factory():
        pools = await get_pools(hub)
        names: set[str] = set()
        try:
            catalog = await _load_catalog(hub)
            names = {
                str(row.get("name") or "")
                for row in catalog
                if str(row.get("id") or "").startswith("sw2_") and "申万二级" in str(row.get("path") or "")
            }
        except UpstreamError:
            names = set()

        def label_rows(rows: list[dict]) -> list[dict]:
            labeled = []
            for row in rows:
                raw = row.get("industry") or ""
                full = expand_truncated_sw2(raw, names) if names else raw
                labeled.append({**row, "industry": full or "未分类", "industry_raw": raw})
            return labeled

        zt_rows = label_rows(pools["zt"]["rows"])
        return {
            "quote_date": pools["zt"].get("quote_date"),
            "zt": zt_rows,
            "zb": label_rows(pools["zb"]["rows"]),
            "dt": label_rows(pools["dt"]["rows"]),
            "zt_total": pools["zt"].get("total"),
            "zb_total": pools["zb"].get("total"),
            "dt_total": pools["dt"].get("total"),
            "ladder": ladder_groups(zt_rows),
            "source": "东方财富涨停专题",
            "note": "分类是涨停池里的申万二级简称。能唯一对上申万2021二级全称的已补全，对上多家的保留原文。",
        }

    return await hub.store.fetch("limits-view", ttl_for("heavy", info), factory, stale=900)


async def get_board_ladder(hub: Hub, node: str) -> tuple[dict, bool]:
    node = clean_node(node)
    if node_kind(node) is None:
        raise UpstreamError("参数", "板块内梯队只支持申万或概念板块")
    limits, stale = await get_limits(hub)
    if node.startswith("sw"):
        members, truncated = await _sw_members(hub, node)
    elif node.startswith("ths_"):
        members, truncated = await _ths_concept_members(hub, node.split("_", 1)[1], 8)
    else:
        cached = hub.sw_members.get(node)
        if cached and time.monotonic() - cached[0] < 150:
            members, truncated = cached[1], cached[2]
        else:
            members, truncated = await _sina_stocks(hub, node, 6, 100, "symbol")
            hub.sw_members[node] = (time.monotonic(), members, truncated)
    codes = {row["code"] for row in members if row.get("code")}
    picked = ladder_for_members(limits["zt"], codes)
    note = "板块内只统计这个板块成分里今天涨停的股票，连板高度和全市场同一套。"
    if truncated:
        note = "成分股没有取全，板块内梯队可能少计。" + note
    return {
        "node": node,
        "count": sum(group["count"] for group in picked),
        "member_count": len(codes),
        "truncated": truncated,
        "ladder": picked,
        "note": note,
        "source": limits.get("source") or "",
    }, stale


def _ths_jsonp(text: str) -> dict:
    start = text.find("(")
    end = text.rfind(")")
    if start < 0 or end <= start:
        raise UpstreamError("同花顺", "指数返回无法解析")
    try:
        payload = json.loads(text[start + 1:end])
    except json.JSONDecodeError as exc:
        raise UpstreamError("同花顺", "指数返回无法解析") from exc
    if not isinstance(payload, dict):
        raise UpstreamError("同花顺", "指数返回无法解析")
    return payload


def _ths_bars(payload: dict) -> list[dict]:
    rows = []
    for piece in str(payload.get("data") or "").split(";"):
        if not piece:
            continue
        parts = piece.split(",")
        if len(parts) < 5:
            continue
        try:
            high = float(parts[2])
            low = float(parts[3])
            close = float(parts[4])
        except ValueError:
            continue
        if high <= 0 or low <= 0:
            continue
        rows.append({"date": parts[0], "high": high, "low": low, "close": close})
    rows.sort(key=lambda row: row["date"])
    uniq = {row["date"]: row for row in rows}
    return [uniq[key] for key in sorted(uniq)]


async def _ths_realhead(hub: Hub, code: str) -> dict:
    text = await _request(hub, f"https://d.10jqka.com.cn/v6/realhead/48_{code}/last.js", None, 8, "同花顺")
    items = _ths_jsonp(text).get("items") or {}
    try:
        price = float(items["10"])
    except (KeyError, TypeError, ValueError) as exc:
        raise UpstreamError("同花顺", f"{code} 未返回价格") from exc

    def num(key: str) -> float | None:
        try:
            return float(items[key])
        except (KeyError, TypeError, ValueError):
            return None

    return {"price": price, "prev_close": num("6"), "pct": num("199112")}


async def _ths_history(hub: Hub, code: str, first_year: int) -> tuple[list[dict], list[int]]:
    cached = hub.ths_history.get(code)
    now = time.monotonic()
    if cached and cached[1]:
        fresh_for = 6 * 3600 if not cached[2] else 600
        if now - cached[0] < fresh_for:
            return cached[1], cached[2]
    last_year = int(session_info()["now"][:4])

    async def one(year: int) -> tuple[int, list[dict]]:
        last: Exception | None = None
        for _attempt in range(2):
            try:
                text = await _request(
                    hub,
                    f"https://d.10jqka.com.cn/v6/line/48_{code}/01/{year}.js",
                    None,
                    8,
                    "同花顺",
                )
                return year, _ths_bars(_ths_jsonp(text))
            except UpstreamError as exc:
                last = exc
        if last:
            return year, []
        return year, []

    results = await asyncio.gather(*(one(year) for year in range(first_year, last_year + 1)))
    missing = [year for year, bars in results if not bars]
    ordered: dict[str, dict] = {}
    for _year, bars in results:
        for row in bars:
            ordered[row["date"]] = row
    rows = [ordered[key] for key in sorted(ordered)]
    if not rows:
        raise UpstreamError("同花顺", f"{code} 日K没有返回")
    hub.ths_history[code] = (now, rows, missing)
    return rows, missing


def _prior_high(bars: list[dict]) -> tuple[float, str] | None:
    if not bars:
        return None
    top = max(bars, key=lambda row: row["high"])
    return float(top["high"]), str(top["date"])


def _judge_index(bars: list[dict], price: float, missing: list[int], use_last_close: bool) -> dict:
    if use_last_close:
        if len(bars) < 2:
            raise UpstreamError("同花顺", "日K不够，无法判断")
        history = bars[:-1]
        price = float(bars[-1]["close"])
        statuses = close_statuses(bars)
        prev_retreat = statuses[-2] == "撤军" if len(statuses) >= 2 else False
    else:
        history = [row for row in bars if True]
        if len(history) < 1:
            raise UpstreamError("同花顺", "日K不够，无法判断")
        statuses = close_statuses(history)
        prev_retreat = statuses[-1] == "撤军" if statuses else False
    anchor = wider_anchor(history if not use_last_close else bars[:-1])
    if anchor is None:
        raise UpstreamError("同花顺", "没有锚定区间")
    status, blocked = march_status(price, anchor[0], anchor[1], prev_retreat)
    prior = _prior_high(history if not use_last_close else bars[:-1])
    prior_high = prior[0] if prior else None
    prior_date = prior[1] if prior else None
    fresh = is_new_high(price, prior_high)
    if fresh is True and missing:
        fresh = None
    return {
        "price": price,
        "status": status,
        "blocked": blocked,
        "anchor_high": anchor[0],
        "anchor_low": anchor[1],
        "anchor_date": anchor[2],
        "prev_retreat": prev_retreat,
        "prior_high": prior_high,
        "prior_high_date": prior_date,
        "new_high": fresh,
        "missing_years": missing,
    }


async def get_rhythm(hub: Hub) -> tuple[dict, bool]:
    info = session_info()

    async def factory():
        phase = info["phase"]
        use_last_close = phase in {"pre", "weekend"}
        full_bars, full_missing = await _ths_history(hub, "883957", 2018)
        first_bars, first_missing = await _ths_history(hub, "883994", 2022)
        today = info["now"][:10].replace("-", "")
        full_done = [row for row in full_bars if row["date"] < today] or full_bars
        first_done = [row for row in first_bars if row["date"] < today] or first_bars
        if use_last_close:
            full_live = {"price": full_done[-1]["close"], "pct": None}
            first_live = {"price": first_done[-1]["close"], "pct": None}
        else:
            full_live, first_live = await asyncio.gather(
                _ths_realhead(hub, "883957"),
                _ths_realhead(hub, "883994"),
            )
        full = _judge_index(full_done, full_live["price"], full_missing, use_last_close)
        first = _judge_index(first_done, first_live["price"], first_missing, use_last_close)
        action = rhythm_action(full["status"], first["new_high"])

        def change(price: float, prev: float | None, quoted: float | None) -> float | None:
            if quoted is not None:
                return quoted
            if not prev:
                return None
            return (price - prev) / prev * 100

        if use_last_close:
            full_prev = full_done[-2]["close"] if len(full_done) > 1 else None
            first_prev = first_done[-2]["close"] if len(first_done) > 1 else None
        else:
            full_prev = full_done[-1]["close"] if full_done else None
            first_prev = first_done[-1]["close"] if first_done else None
        full_pct = change(full["price"], full_prev, full_live.get("pct"))
        first_pct = change(first["price"], first_prev, first_live.get("pct"))
        note = "全A最新价高于锚高为进军，低于锚低为撤军，落在区间里为震荡。撤军次日即使站上锚高，也先记震荡。首板最新价超过此前全部日K最高价才算新高。"
        if use_last_close:
            note = "还没开盘，这是上一交易日收盘的节奏。" + note
        if full["blocked"]:
            note = "全A最新价已经站上锚高，但前一交易日收盘是撤军，所以先记震荡。" + note
        if first["new_high"] is None:
            note = "首板有年份的日K没取到，最新价又高于已有最高价，这一轮不确认新高。" + note
        elif first["missing_years"] and first["new_high"] is False:
            note = "首板日K有缺，但最新价没有超过已取到的最高价，所以不是新高。" + note
        return {
            "as_of": "上一交易日收盘" if use_last_close else "最新价",
            "phase": phase,
            "march": full["status"],
            "new_high": first["new_high"],
            "action": action,
            "blocked": full["blocked"],
            "full_a": {
                "code": "883957",
                "name": "同花顺全A",
                "price": full["price"],
                "pct": full_pct,
                "anchor_high": full["anchor_high"],
                "anchor_low": full["anchor_low"],
                "anchor_date": full["anchor_date"],
            },
            "first_board": {
                "code": "883994",
                "name": "昨日打首板",
                "price": first["price"],
                "pct": first_pct,
                "prior_high": first["prior_high"],
                "prior_high_date": first["prior_high_date"],
                "new_high": first["new_high"],
                "missing_years": first["missing_years"],
            },
            "source": "同花顺",
            "note": note,
        }

    ttl = 15 if info["active"] else 120
    return await hub.store.fetch("rhythm", ttl, factory, stale=600)


async def get_flow(hub: Hub, kind: str) -> tuple[dict, bool]:
    info = session_info()
    if kind not in {"industry", "concept", "stock"}:
        raise UpstreamError("参数", "资金类型不正确")

    async def factory():
        if kind == "industry":
            boards, _stale = await get_boards(hub, "industry")
            return {
                "kind": kind,
                "source": boards.get("source") or SHENWAN_LEVEL1_SOURCE,
                "items": boards["items"],
                "note": "这是申万2021一级。公开资金净额没有按申万分类，净额留空，排序用成分涨幅。",
            }
        if kind == "stock":
            try:
                payload = await _em_json(
                    hub,
                    "/api/qt/clist/get",
                    {
                        "pn": 1,
                        "pz": 40,
                        "po": 1,
                        "np": 1,
                        "fltt": 2,
                        "invt": 2,
                        "fid": "f62",
                        "fs": "m:0 t:6,m:0 t:80,m:1 t:2,m:1 t:23",
                        "fields": "f12,f14,f2,f3,f6,f62,f184",
                    },
                    "东方财富资金流",
                    4,
                )
                rows = parse_em_diff_flow(payload)
            except (UpstreamError, ValueError) as exc:
                raise UpstreamError("东方财富资金流", "个股资金排行暂时不可用") from exc
            if not rows:
                raise UpstreamError("东方财富资金流", "个股资金排行暂时不可用")
            return {"kind": kind, "source": "东方财富资金流", "items": rows, "note": "按主力净流入排序的前 40 只。"}
        fenlei = "0" if kind == "industry" else "1"
        rows = await _flow_pages(hub, fenlei)
        if kind == "concept":
            rows = [row for row in rows if str(row.get("id") or "").startswith(("ths_", "gn_"))]
        rows.sort(key=lambda item: item["net"] if item.get("net") is not None else -1e30, reverse=True)
        for row in rows:
            _remember_board(hub, {**row, "kind": "industry" if kind == "industry" else "concept", "source": "新浪资金流"})
        return {
            "kind": kind,
            "source": "新浪资金流",
            "items": rows,
            "note": "净额为新浪口径的资金净流入。",
        }

    cooldown = 180 if kind == "stock" else 8
    return await hub.store.fetch(f"flow-{kind}", ttl_for("heavy", info), factory, stale=900, fail_cooldown=cooldown)


async def _quote_date(hub: Hub) -> str:
    try:
        data, _stale = await get_indices(hub)
        if data.get("quote_date"):
            return data["quote_date"]
    except UpstreamError:
        pass
    return session_info()["now"][:10]


async def get_lhb(hub: Hub) -> tuple[dict, bool]:
    info = session_info()

    async def factory():
        trade_date = await _quote_date(hub)
        query = urlencode({
            "reportName": "RPT_DAILYBILLBOARD_DETAILSNEW",
            "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE,EXPLAIN,EXPLANATION,CLOSE_PRICE,CHANGE_RATE,BILLBOARD_NET_AMT,BILLBOARD_BUY_AMT,BILLBOARD_SELL_AMT",
            "pageNumber": 1,
            "pageSize": 40,
            "sortColumns": "BILLBOARD_NET_AMT",
            "sortTypes": -1,
            "source": "WEB",
            "client": "WEB",
            "filter": f"(TRADE_DATE='{trade_date}')",
        })
        payload = await _json(
            hub,
            "https://datacenter-web.eastmoney.com/api/data/v1/get?" + query,
            None,
            8,
            "东方财富龙虎榜",
        )
        try:
            rows = lhb_rows(payload)
        except ValueError as exc:
            raise UpstreamError("东方财富龙虎榜", str(exc)) from exc
        return {
            "date": trade_date,
            "items": rows,
            "source": "东方财富龙虎榜",
            "empty": "这一交易日的龙虎榜还没有记录，或尚未公布。" if not rows else "",
        }

    return await hub.store.fetch("lhb", ttl_for("heavy", info) + 30, factory, stale=1800)


async def get_unusual(hub: Hub) -> tuple[dict, bool]:
    info = session_info()

    async def factory():
        scan = []
        errors = []
        try:
            pools = await get_pools(hub)
        except UpstreamError as exc:
            pools = None
            errors.append(str(exc))
        if pools:
            for row in pools["zt"]["rows"]:
                kind = "回封" if (row.get("broken") or 0) > 0 else "封板涨停"
                scan.append({
                    "code": row["code"],
                    "name": row["name"],
                    "kind": kind,
                    "detail": board_text(row) or kind,
                    "time": row.get("first_time") or "",
                    "live": False,
                    "pct": row.get("pct"),
                })
            for row in pools["zb"]["rows"]:
                scan.append({
                    "code": row["code"],
                    "name": row["name"],
                    "kind": "炸板",
                    "detail": row.get("industry") or "炸板",
                    "time": row.get("first_time") or "",
                    "live": False,
                    "pct": row.get("pct"),
                })
        try:
            hot, _truncated = await _sina_stocks(hub, "hs_a", 1, 30, "turnoverratio")
            try:
                await _enrich_tencent(hub, hot)
            except UpstreamError:
                pass
            for row in hot:
                ratio = row.get("volume_ratio")
                pct = row.get("pct")
                amount = row.get("amount") or 0
                if ratio is not None and ratio >= 3 and pct is not None and pct >= 4 and amount >= 1e8:
                    scan.append({
                        "code": row["code"],
                        "name": row["name"],
                        "kind": "高量比",
                        "detail": f"量比 {ratio:.2f}，换手前排",
                        "time": row.get("time") or "",
                        "live": False,
                        "pct": pct,
                    })
        except UpstreamError as exc:
            errors.append(str(exc))
        broken = [item for item in scan if item["kind"] == "炸板"]
        reseal = [item for item in scan if item["kind"] == "回封"]
        sealed = [item for item in scan if item["kind"] == "封板涨停"]
        hot = [item for item in scan if item["kind"] == "高量比"]
        scan = broken[:24] + reseal[:16] + sealed[:20] + hot[:12]
        return {
            "mode": "live" if info["active"] else "snapshot",
            "live": hub.tape.live_events() if info["active"] else [],
            "live_note": "急拉、下挫、放量和封板进出，只在连续竞价里根据相邻快照与涨停池差分生成。进程重启后清空。收盘后不再追加。",
            "scan": scan[:60],
            "scan_note": "封板、回封、炸板来自东方财富涨停专题的原始时间。高量比是沪深 A 股换手排序前 30 里，量比 ≥ 3、涨幅 ≥ 4%、成交额 ≥ 1 亿的快照，不是全市场逐笔。",
            "errors": errors,
        }

    # 异动里有进程内事件，缓存不宜太长，否则刚产生的事件要等下一轮才出现。
    ttl = 3 if info["active"] else ttl_for("heavy", info)
    return await hub.store.fetch("unusual", ttl, factory, stale=300)


def _sentence(parts: list[str]) -> str:
    body = "".join(part for part in parts if part)
    return body


async def get_recap(hub: Hub) -> tuple[dict, bool]:
    info = session_info()
    if not info["recap_ready"]:
        return {
            "ready": False,
            "message": "北京时间 15:00 后生成盘后复盘。交易时段请直接看上面的涨跌家数和板块。",
        }, False

    async def factory():
        indices, _a = await get_indices(hub)
        breadth, _b = await get_breadth(hub)
        industry, _c = await get_boards(hub, "industry")
        concept, _d = await get_boards(hub, "concept")
        limits, _e = await get_limits(hub)
        quote_date = indices.get("quote_date") or breadth.get("quote_date") or info["now"][:10]
        sh = next((item for item in indices["items"] if item["symbol"] == "sh000001"), None)
        cy = next((item for item in indices["items"] if item["symbol"] == "sz399006"), None)
        lines = []
        index_bits = []
        if sh and sh.get("pct") is not None:
            index_bits.append(f"上证指数 {sh['pct']:+.2f}%")
        if cy and cy.get("pct") is not None:
            index_bits.append(f"创业板指 {cy['pct']:+.2f}%")
        if index_bits:
            lines.append("、".join(index_bits) + "。")
        if breadth.get("up") is not None:
            ratio = breadth.get("up_ratio")
            ratio_text = f"，上涨占比 {ratio:.1f}%" if ratio is not None else ""
            lines.append(f"两市上涨 {breadth['up']} 家、下跌 {breadth['down']} 家、平盘 {breadth['flat']} 家{ratio_text}。")
        if breadth.get("limit_up") is not None:
            rate = breadth.get("broken_rate")
            rate_text = f"，炸板率 {rate:.1f}%" if rate is not None else ""
            lines.append(f"涨停 {breadth['limit_up']} 家，炸板 {breadth['broken']} 家{rate_text}，跌停 {breadth['limit_down']} 家。")
        top_ind = [item for item in industry["items"][:3] if item.get("pct") is not None]
        if top_ind:
            text = "、".join(f"{item['name']} {item['pct']:+.2f}%" for item in top_ind)
            lines.append(f"申万一级涨幅居前：{text}。")
        top_con = [item for item in concept["items"][:3] if item.get("pct") is not None]
        if top_con:
            text = "、".join(f"{item['name']} {item['pct']:+.2f}%" for item in top_con)
            lines.append(f"概念涨幅居前：{text}。")
        ladder = limits["ladder"]
        if ladder:
            highest = ladder[0]
            first = next((group for group in ladder if group["key"] == "1"), None)
            first_text = f"，首板 {first['count']} 家" if first else ""
            lines.append(f"连板高度停在{highest['label']}，这一档 {highest['count']} 家{first_text}。")
        return {
            "ready": True,
            "quote_date": quote_date,
            "title": f"{quote_date} 盘后复盘",
            "text": _sentence(lines) or "今天拿到的行情还不够写复盘。",
            "breadth": {key: breadth.get(key) for key in ("up", "down", "flat", "up_ratio", "limit_up", "broken", "limit_down", "broken_rate")},
            "industries": [{"name": item["name"], "pct": item["pct"], "leader_name": item.get("leader_name")} for item in industry["items"][:5]],
            "concepts": [{"name": item["name"], "pct": item["pct"], "leader_name": item.get("leader_name")} for item in concept["items"][:5]],
            "ladder": [{"label": group["label"], "count": group["count"]} for group in ladder],
            "source": "由本页已经拉取的指数、涨跌分布、板块和涨停池整理，没有另编数字。",
        }

    data, stale = await hub.store.fetch("recap", 120 if info["phase"] == "post" else 300, factory, stale=3600)
    return data, stale


async def _catalog(hub: Hub) -> list[dict]:
    async def factory():
        last: Exception | None = None
        payload = None
        for _attempt in range(2):
            try:
                payload = await _json(
                    hub,
                    "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodes",
                    None,
                    12,
                    "申万板块目录",
                )
                break
            except UpstreamError as exc:
                last = exc
        if payload is None:
            raise last or UpstreamError("申万板块目录", "申万行业目录暂时没有返回")
        try:
            return parse_node_catalog(payload)
        except ValueError as exc:
            raise UpstreamError("申万板块目录", str(exc)) from exc

    data, _stale = await hub.store.fetch("catalog", 3600, factory, stale=86400)
    return data


async def search(hub: Hub, query: str) -> dict:
    text = (query or "").strip()
    if len(text) > 32:
        text = text[:32]
    if not text:
        return {"items": []}
    lowered = text.lower()
    boards = []
    try:
        catalog = await _catalog(hub)
    except UpstreamError:
        catalog = []
    concept_rows = hub.ths_concepts
    if not concept_rows:
        try:
            concept_rows = await _concept_rows(hub)
        except UpstreamError:
            concept_rows = []
    for row in list(catalog) + list(concept_rows):
        hay = [row.get("name") or "", row.get("pinyin") or "", row.get("initials") or "", row.get("id") or ""]
        if any(lowered in item.lower() for item in hay if item):
            boards.append({
                "type": "board",
                "id": row["id"],
                "name": row["name"],
                "kind": row.get("kind") or node_kind(str(row["id"])) or "concept",
                "path": row.get("path") or "",
            })
        if len(boards) >= 6:
            break
    stocks = []
    try:
        payload = await _json(
            hub,
            "https://searchadapter.eastmoney.com/api/suggest/get",
            {"input": text, "type": "14", "token": SUGGEST_TOKEN, "count": 8},
            6,
            "东方财富搜索",
        )
        stocks = parse_suggest(payload)[:6]
    except UpstreamError:
        stocks = []
    if not stocks and CODE_RE.fullmatch(norm_code(text)):
        code = norm_code(text)
        stocks = [{"type": "stock", "code": code, "name": code, "pinyin": "", "market": market_of(code), "quote_id": ""}]
    return {"items": boards + stocks}


def board_public(row: dict) -> dict:
    kept = {
        "id": row.get("id"),
        "name": row.get("name"),
        "kind": row.get("kind"),
        "count": row.get("count"),
        "pct": row.get("pct"),
        "amount": row.get("amount"),
        "leader_code": row.get("leader_code"),
        "leader_name": row.get("leader_name"),
        "leader_pct": row.get("leader_pct"),
        "up": row.get("up"),
        "down": row.get("down"),
        "flat": row.get("flat"),
        "speed": row.get("speed"),
        "vs_open": row.get("vs_open"),
        "limit_up": row.get("limit_up"),
        "broken": row.get("broken"),
        "limit_down": row.get("limit_down"),
        "pinyin": row.get("pinyin"),
        "initials": row.get("initials"),
        "source": row.get("source"),
        "level": row.get("level"),
        "parent_id": row.get("parent_id"),
        "parent_name": row.get("parent_name"),
        "net": row.get("net"),
        "net_ratio": row.get("net_ratio"),
    }
    if kept["pinyin"] is None and kept["name"]:
        full, initials = pinyin_keys(kept["name"])
        kept["pinyin"] = full
        kept["initials"] = initials
    return kept


def stock_public(row: dict) -> dict:
    return {
        "code": row.get("code"),
        "name": row.get("name"),
        "price": row.get("price"),
        "pct": row.get("pct"),
        "change": row.get("change"),
        "speed": row.get("speed"),
        "turnover": row.get("turnover"),
        "volume_ratio": row.get("volume_ratio"),
        "amplitude": row.get("amplitude"),
        "float_mv": row.get("float_mv"),
        "amount": row.get("amount"),
        "amount_rank": row.get("amount_rank"),
        "limit_text": row.get("limit_text"),
        "industry_name": row.get("industry_name") or "",
        "market": row.get("market"),
        "st": row.get("st"),
        "score": row.get("score"),
        "adapt": row.get("adapt"),
        "open": row.get("open"),
        "high": row.get("high"),
        "low": row.get("low"),
        "prev_close": row.get("prev_close"),
        "time": row.get("time"),
        "vs_open": row.get("vs_open"),
    }
