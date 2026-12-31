"""行情聚合。浏览器只访问本服务，由这里去拉腾讯、新浪和东方财富。"""

import asyncio
import gc
import json
import os
import re
import shutil
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from app.cache import Store, UpstreamError
from app.clock import now_sh, session_info, ttl_for
from app.hithink import (
    CATALOG_PATH,
    CATALOG_STALE,
    CATALOG_TTL,
    CONSTITUENTS_PATH,
    FAIL_COOLDOWN,
    HOT_PATH,
    HOT_STALE,
    HOT_TTL,
    LHB_PATH,
    LHB_STALE,
    LHB_TTL,
    LIMIT_UP_MAX_PAGES,
    LIMIT_UP_PAGE_SIZE,
    LIMIT_UP_POOL_PATH,
    LIMIT_UP_STALE,
    LIMIT_UP_TTL,
    MEMBERS_STALE,
    MEMBERS_TTL,
    concept_catalog_params,
    concept_constituent_params,
    concept_member_rows,
    dragon_tiger_rows,
    hithink_api_key,
    hithink_get,
    hot_stock_items,
    hot_stock_params,
    index_catalog_rows,
    lhb_params,
    limit_up_pool_params,
    merge_lhb_reasons,
    official_limit_up_pages,
    official_limit_up_reasons,
    resolve_concept_thscode,
)
from app.parsers import (
    board_text,
    days_boards_text,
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
    parse_ths_limit_up_reasons,
    parse_ths_stock_concepts,
    pick_hot_concepts,
    primary_theme,
    dedupe_moves,
    build_sw2_to_sw1_map,
    cluster_limit_themes,
    limit_review_tables,
    move_strength,
    pinyin_keys,
    SHENWAN_LEVEL1_SOURCE,
    SHENWAN_LEVEL2_SOURCE,
    expand_truncated_sw2,
    shenwan_family,
    shenwan_level1_nodes,
    shenwan_level2_children,
    summarize_moves,
    summarize_shenwan_board,
    tencent_symbol,
)
from app.pulse import (
    CLOSE_HHMM,
    CONCEPT_MARKET,
    DAILY_PERIOD,
    MINUTE_PERIOD,
    MINUTE_TAIL,
    SW1_CODE_BY_NAME,
    SW_MARKET,
    Series,
    amount_ratio,
    blank_pulse,
    close_amount_ratio,
    fallback_amount_ratio,
    has_prior_minute_window,
    line_name,
    merge_daily,
    minutes_cover_asof,
    parse_daily,
    parse_minutes,
    parse_realhead_amount,
    parse_realhead_quote,
    parse_realhead_session_date,
    parse_time_minutes,
    prefer_today_minutes,
    score_boards,
    series_asof,
    session_asof,
)
from app.rhythm import close_statuses, is_new_high, march_status, rhythm_action, wider_anchor
from app.score import AdaptInput, compute_adapt
from app.tape import Tape
from app.turnover import (
    SH_SYMBOL,
    SZ_SYMBOL,
    TURNOVER_SYMBOLS,
    compose_turnover,
    empty_turnover,
    parse_sina_kline,
)

# 测试里关掉，避免单测去拉同花顺日线和分钟线。
PULSE_AUTO = os.environ.get("MUGUREN_PULSE", "1") != "0"
# 测试里关掉全市场快照循环，避免单测启动时去翻全市场名单。
MARKET_SNAP_AUTO = os.environ.get("MUGUREN_MARKET_SNAP", "1") != "0"
# 测试里关掉板块资金分钟采集，避免单测启动时去拉财联社榜单。
PLATE_FUND_AUTO = os.environ.get("MUGUREN_PLATE_FUND", "1") != "0"
# 测试里关掉集合竞价盘前采集，避免单测启动后台协程。
AUCTION_AUTO = os.environ.get("MUGUREN_AUCTION", "1") != "0"
PULSE_CONCURRENCY = 2
PULSE_CONCEPT_LIMIT = 60
PULSE_MISS_TTL = 45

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
CONCEPT_BOARD_STALE = 6 * 3600
CONCEPT_QUOTE_TTL = 180
CONCEPT_SCREEN = 12
THEME_MEMBER_TTL = 6 * 3600
THEME_FAIL_COOLDOWN = 50
THEME_FETCH_CONCURRENCY = 4
SINA_PAGE_SIZE = 100
SINA_PAGE_CONCURRENCY = 6
TENCENT_QUOTE_CONCURRENCY = 12
MARKET_SINA_TTL_ACTIVE = 90
MARKET_SINA_TTL_IDLE = 180
MARKET_NODE_NAMES = {
    "hs_a": "全市场",
    "sh_a": "沪市A股",
    "sz_a": "深市A股",
    "cyb": "创业板",
    "kcb": "科创板",
    "hs_bjs": "北交所",
}
HOT_CONCEPT_TTL = 60
HOT_CONCEPT_FAIL_COOLDOWN = 45
HOT_CONCEPT_FETCH_CONCURRENCY = 6
HOT_CONCEPT_PAGE_SIZE = 50
CACHE_DIR = Path(os.environ.get("MUGUREN_CACHE_DIR", "/tmp/muguren-cache"))
GLOBAL_SNAP_PATH = CACHE_DIR / "global.json"
GLOBAL_SEED_PATH = Path(__file__).resolve().parent / "data" / "global_seed.json"


def _read_global_snap() -> dict | None:
    for path in (GLOBAL_SNAP_PATH, GLOBAL_SEED_PATH):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict) and payload.get("items"):
            return payload
    return None


def _write_global_snap(payload: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = GLOBAL_SNAP_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(GLOBAL_SNAP_PATH)
    except OSError:
        return


# 后台省流阈值：无人看盘或休市后停掉无效空转，有人看盘时立刻唤醒保持秒开体感。
WARM_IDLE_AFTER = 600.0
MARKET_SNAP_ACTIVE_WINDOW = 300.0
MARKET_SNAP_EVICT_AFTER = 900.0


class Hub:
    def __init__(self) -> None:
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(8.0),
            headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
            follow_redirects=True,
            limits=httpx.Limits(max_connections=48, max_keepalive_connections=24),
        )
        self.store = Store()
        self.tape = Tape()
        self.em_host: str | None = None
        self.board_meta: dict[str, dict] = {}
        self.sw_members: dict[str, tuple[float, list, bool]] = {}
        # 全市场新浪底稿。报价刷新走腾讯，名单不必每 5 秒重翻几十页。
        self.market_members: dict[str, tuple[float, list, bool]] = {}
        self.ths_plate_quotes: dict[str, tuple[float, dict]] = {}
        self.ths_leader_pages: dict[str, tuple[float, list]] = {}
        self.ths_member_tasks: dict[str, asyncio.Task] = {}
        self.concept_board_gen = 0
        self.ths_history: dict[str, tuple[float, list, list]] = {}
        self.ths_hexin: tuple[float, str] | None = None
        self.ths_concepts: list[dict] = []
        # ths_{cid} -> "hithink" | "web"。官方成分按代码返回，展示前要按涨幅重排。
        self.member_origin: dict[str, str] = {}
        # code -> (fetched_at monotonic, [{cid, name}])。题材归属变化慢，涨幅另按概念榜现算。
        self.theme_members: dict[str, tuple[float, list]] = {}
        self.theme_tasks: dict[str, asyncio.Task] = {}
        self.theme_fail_until: dict[str, float] = {}
        self.theme_disk_loaded = False
        self.theme_sem: asyncio.Semaphore | None = None
        # 热榜概念：code -> (monotonic, [{code, name, pct}])。和题材归属分开，涨幅要勤刷新。
        self.hot_concepts: dict[str, tuple[float, list]] = {}
        self.hot_concept_tasks: dict[str, asyncio.Task] = {}
        self.hot_concept_fail_until: dict[str, float] = {}
        self.hot_concept_sem: asyncio.Semaphore | None = None
        self.em_industry_names: set[str] = set()
        self.em_industry_task: asyncio.Task | None = None
        # 短线三列：key 是 sw:801010 或 gn:885333。
        self.pulse_series: dict[str, dict] = {}
        self.pulse_disk_checked: set[str] = set()
        self.pulse_last_ratio: dict[str, tuple[str, float, str]] = {}
        self.pulse_miss: dict[str, float] = {}
        self.pulse_tasks: dict[str, asyncio.Task] = {}
        self.pulse_sem: asyncio.Semaphore | None = None
        self.warm_node: str | None = None
        self._warm_task: asyncio.Task | None = None
        self._warm_stop = asyncio.Event()
        self._warm_wake = asyncio.Event()
        self.last_request_at: float = 0.0
        # 全市场成品快照：改为按需激活（有人切到「全市场」才重算，无人看 15 分钟自动释放内存）。
        self.market_snaps: dict[str, dict] = {}
        self.market_snap_nodes: set[str] = set()
        self.market_snap_last_access: dict[str, float] = {}
        self.market_snap_tasks: dict[str, asyncio.Task] = {}
        self._market_snap_task: asyncio.Task | None = None
        # 当天财联社板块主力净流入分钟序列。重启后从磁盘快照接着画。
        self.plate_fund: dict | None = None
        self._plate_fund_task: asyncio.Task | None = None
        # 集合竞价 09:15–09:25 盘前实时轨迹与 09:25 竞价额缓存：date -> {"ticks": ..., "first_min": ...}
        self.auction_snaps: dict[str, dict] = {}
        self._auction_task: asyncio.Task | None = None

    def note_request(self) -> None:
        self.last_request_at = time.monotonic()
        self._warm_wake.set()

    def sweep_memory(self) -> int:
        """清理过期缓存与超时未访问的全市场大快照，避免常驻进程内存缓慢膨胀。"""
        now = time.monotonic()
        removed = self.store.sweep_expired()
        for code in [c for c, until in self.theme_fail_until.items() if until <= now]:
            self.theme_fail_until.pop(code, None)
        for code in [c for c, until in self.hot_concept_fail_until.items() if until <= now]:
            self.hot_concept_fail_until.pop(code, None)
        for code in [c for c, (ts, _rows) in self.theme_members.items() if now - ts >= THEME_MEMBER_TTL]:
            self.theme_members.pop(code, None)
            removed += 1
        evicted_snaps = 0
        for node in list(self.market_snaps):
            last = self.market_snap_last_access.get(node, 0.0)
            if now - last >= MARKET_SNAP_EVICT_AFTER:
                self.market_snaps.pop(node, None)
                self.market_snap_nodes.discard(node)
                evicted_snaps += 1
        if evicted_snaps:
            gc.collect()
        return removed + evicted_snaps

    def start_warmer(self) -> None:
        if self._warm_task is None or self._warm_task.done():
            self._warm_stop = asyncio.Event()
            self._warm_wake = asyncio.Event()
            self._warm_task = asyncio.create_task(warm_loop(self), name="muguren-warmer")
        if MARKET_SNAP_AUTO and (self._market_snap_task is None or self._market_snap_task.done()):
            self._market_snap_task = asyncio.create_task(market_snap_loop(self), name="muguren-market-snap")
        if PLATE_FUND_AUTO and (self._plate_fund_task is None or self._plate_fund_task.done()):
            from app.plate_fund import plate_fund_loop

            self._plate_fund_task = asyncio.create_task(plate_fund_loop(self), name="muguren-plate-fund")
        if AUCTION_AUTO and (self._auction_task is None or self._auction_task.done()):
            from app.auction_service import auction_loop

            self._auction_task = asyncio.create_task(auction_loop(self), name="muguren-auction")

    async def aclose(self) -> None:
        self._warm_stop.set()
        if self._warm_task is not None:
            try:
                await asyncio.wait_for(self._warm_task, timeout=2)
            except (asyncio.TimeoutError, Exception):
                self._warm_task.cancel()
            self._warm_task = None
        if self._market_snap_task is not None:
            try:
                await asyncio.wait_for(self._market_snap_task, timeout=2)
            except (asyncio.TimeoutError, Exception):
                self._market_snap_task.cancel()
            self._market_snap_task = None
        if self._plate_fund_task is not None:
            try:
                await asyncio.wait_for(self._plate_fund_task, timeout=2)
            except (asyncio.TimeoutError, Exception):
                self._plate_fund_task.cancel()
            self._plate_fund_task = None
        if self._auction_task is not None:
            try:
                await asyncio.wait_for(self._auction_task, timeout=2)
            except (asyncio.TimeoutError, Exception):
                self._auction_task.cancel()
            self._auction_task = None
        pending = [task for task in self.hot_concept_tasks.values() if not task.done()]
        pending.extend(task for task in self.pulse_tasks.values() if not task.done())
        pending.extend(task for task in self.market_snap_tasks.values() if not task.done())
        pending.extend(task for task in self.theme_tasks.values() if not task.done())
        if self.em_industry_task is not None and not self.em_industry_task.done():
            pending.append(self.em_industry_task)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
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
    if "emappdata.eastmoney.com" in url:
        return {"Referer": "https://guba.eastmoney.com/", "Content-Type": "application/json"}
    if "eastmoney.com" in url:
        return {"Referer": "https://quote.eastmoney.com/"}
    if "sina.com" in url or "sina.cn" in url:
        return {"Referer": "https://finance.sina.com.cn/"}
    if "gtimg.cn" in url or "qq.com" in url:
        return {"Referer": "https://finance.qq.com/"}
    if "10jqka.com.cn" in url or "thsi.cn" in url:
        return {"Referer": "https://eq.10jqka.com.cn/"}
    if "cls.cn" in url:
        return {"Referer": "https://www.cls.cn/hotplate"}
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


async def _json_post(hub: Hub, url: str, body: dict, timeout: float, source: str):
    try:
        response = await hub.http.post(url, json=body, headers=_headers(url), timeout=timeout)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise UpstreamError(source, "上游暂时没有返回") from exc
    text = _decode(response.content, "utf-8").strip()
    if not text:
        raise UpstreamError(source, "上游返回是空的")
    try:
        return json.loads(text)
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

    data, stale = await hub.store.fetch("indices", ttl_for("indices", info), factory, stale=900, prefer_stale=True)
    return data, stale


SINA_KLINE_URL = "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
TURNOVER_BARS_KEY = "turnover:kline5"
TURNOVER_LIVE_KEY = "turnover:live"


def _turnover_bars_ttl(info: dict) -> int:
    # 上一交易日的 5 分钟柱日内不变。指数条每次刷新只读这份缓存，不重新拉历史。
    if info.get("active") or info.get("phase") == "lunch":
        return 600
    return 1800


async def _fetch_turnover_bars(hub: Hub) -> dict:
    async def one(symbol: str) -> tuple[str, list]:
        payload = await _json(
            hub,
            SINA_KLINE_URL,
            {"symbol": symbol, "scale": "5", "ma": "no", "datalen": "160"},
            6,
            "新浪K线",
        )
        try:
            bars = parse_sina_kline(payload)
        except ValueError as exc:
            raise UpstreamError("新浪K线", "5分钟成交额无法解析") from exc
        if len(bars) < 48:
            raise UpstreamError("新浪K线", "5分钟成交额不够")
        return symbol, bars

    pairs = await asyncio.gather(*(one(symbol) for symbol in TURNOVER_SYMBOLS))
    return {symbol: bars for symbol, bars in pairs}


async def _fetch_turnover_live(hub: Hub) -> dict:
    text = await _request(
        hub,
        "https://qt.gtimg.cn/q=" + ",".join(TURNOVER_SYMBOLS),
        None,
        4,
        "腾讯行情",
        "gbk",
    )
    rows = {row["symbol"]: row for row in parse_tencent_quotes(text)}
    live = {}
    for symbol in TURNOVER_SYMBOLS:
        row = rows.get(symbol) or {}
        amount = row.get("amount")
        if not isinstance(amount, (int, float)) or amount <= 0:
            raise UpstreamError("腾讯行情", "两市成交额是空的")
        live[symbol] = {
            "amount": amount,
            "quote_date": row.get("quote_date"),
            "quote_time": row.get("quote_time"),
        }
    return live


async def _load_cached(hub: Hub, key: str, ttl: float, factory, *, stale: float, fail_cooldown: float):
    try:
        return await hub.store.fetch(
            key,
            ttl,
            factory,
            stale=stale,
            fail_cooldown=fail_cooldown,
            prefer_stale=True,
        )
    except UpstreamError:
        return None, False


async def get_market_turnover(hub: Hub) -> tuple[dict, bool]:
    """两市成交额。失败时返回空值，不抛给指数条。"""
    now = now_sh()
    info = session_info(now)
    bars_result, live_result = await asyncio.gather(
        _load_cached(
            hub,
            TURNOVER_BARS_KEY,
            _turnover_bars_ttl(info),
            lambda: _fetch_turnover_bars(hub),
            stale=12 * 3600,
            fail_cooldown=20,
        ),
        _load_cached(
            hub,
            TURNOVER_LIVE_KEY,
            ttl_for("indices", info),
            lambda: _fetch_turnover_live(hub),
            stale=900,
            fail_cooldown=8,
        ),
    )
    bars, bars_stale = bars_result
    live, live_stale = live_result
    sh_bars = (bars or {}).get(SH_SYMBOL) if isinstance(bars, dict) else None
    sz_bars = (bars or {}).get(SZ_SYMBOL) if isinstance(bars, dict) else None
    try:
        payload = compose_turnover(sh_bars, sz_bars, live if isinstance(live, dict) else None, now)
    except Exception:
        payload = empty_turnover(now)
    return payload, bool(bars_stale or live_stale)


GLOBAL_SECIDS = (
    ("100.NDX", "NDX", "纳指"),
    ("100.DJIA", "DJIA", "道指"),
    ("100.HSI", "HSI", "恒生指数"),
    ("100.N225", "N225", "日经225"),
)


def _label_global_snap(snap: dict) -> dict:
    source = str(snap.get("source") or "东方财富").replace(" · 旧照", "")
    return {**snap, "source": f"{source} · 旧照"}


async def get_global(hub: Hub) -> tuple[dict, bool]:
    info = session_info()
    stale_window = 172800
    disk = _read_global_snap()
    if disk and disk.get("items"):
        # 让 fail_cooldown 也能直接吐磁盘旧照，不必再打上游。
        hub.store.seed_stale("global", _label_global_snap(disk), stale=stale_window)

    async def factory():
        try:
            payload = await _em_json(
                hub,
                "/api/qt/ulist.np/get",
                {
                    "fltt": 2,
                    "fields": "f2,f3,f4,f12,f14",
                    "secids": ",".join(item[0] for item in GLOBAL_SECIDS),
                },
                "东方财富外围指数",
                8,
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
            data = {"items": items, "source": "东方财富"}
            _write_global_snap(data)
            return data
        except UpstreamError:
            snap = _read_global_snap()
            if snap and snap.get("items"):
                return _label_global_snap(snap)
            raise

    # 外围里美股在 A 股盘中休市不动、亚太按低频参考即可，缓存至少 5 分钟，失败时优先吐旧照。
    try:
        return await hub.store.fetch(
            "global",
            max(ttl_for("heavy", info), 300),
            factory,
            stale=stale_window,
            prefer_stale=True,
            fail_cooldown=60,
        )
    except UpstreamError:
        snap = _read_global_snap()
        if snap and snap.get("items"):
            return _label_global_snap(snap), True
        raise


async def _pool_date(hub: Hub) -> str:
    try:
        data, _stale = await get_indices(hub)
        quote = data.get("quote_date") or ""
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", quote):
            return quote.replace("-", "")
    except UpstreamError:
        pass
    return session_info()["now"][:10].replace("-", "")


def _pool_sort(kind: str) -> str:
    """涨停、炸板按首次封板时间。跌停记录没有 fbt。

    2026-12-17 核对：跌停 sort=fbt:asc 时 tc 有数、pool 为空；lbt:asc 和 fund:asc 都能拿全。
    炸板改用 lbt:asc 或 fund:asc 反而变成空列表，所以只改跌停，并按最后跌停时间排。
    """
    if kind == "dt":
        return "lbt:asc"
    return "fbt:asc"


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
                "sort": _pool_sort(kind),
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
    # 不把官方涨停/炸板/跌停池当备用：它把 ST 算进总数，又没有行业，家数和分类会对不上东财。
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
        seal_rate = None
        if limit_up is not None and broken is not None and (limit_up + broken) > 0:
            broken_rate = broken / (limit_up + broken) * 100
            seal_rate = limit_up / (limit_up + broken) * 100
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
            "seal_rate": seal_rate,
            "quote_date": (breadth or {}).get("quote_date") or (pools or {}).get("zt", {}).get("quote_date"),
            "errors": errors,
            "samples": {"zt": len(zt_rows), "zb": len(zb_rows), "dt": len(dt_rows)},
            "note": "上涨、下跌、平盘来自东方财富涨跌分布；涨停、炸板、跌停来自涨停专题。封板率 = 涨停 / (涨停 + 炸板)。",
        }

    return await hub.store.fetch("breadth", ttl_for("heavy", info), factory, stale=900, prefer_stale=True)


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

    semaphore = asyncio.Semaphore(8)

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
    semaphore = asyncio.Semaphore(8)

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
    """同花顺 ajax 需要 hexin-v。优先纯 Python（EdgeOne 无 Node）；本地仍可回退 node。"""
    cached = hub.ths_hexin
    if cached and time.monotonic() - cached[0] < 90 and cached[1]:
        return cached[1]
    try:
        time_js = await _request(hub, "https://s.thsi.cn/js/chameleon/time.1.js", None, 8, "同花顺")
        matched = re.search(r"TOKEN_SERVER_TIME\s*=\s*([\d.]+)", time_js)
        server_time = int(float(matched.group(1))) if matched else int(time.time())
    except UpstreamError:
        server_time = int(time.time())

    from app.ths_hexin import make_hexin_v

    try:
        token = make_hexin_v(server_time=server_time, user_agent=USER_AGENT)
    except Exception as exc:  # noqa: BLE001 — 再尝试 node 回退
        token = ""
        detail = str(exc)
    else:
        if token:
            hub.ths_hexin = (time.monotonic(), token)
            return token
        detail = "纯 Python 未生成 hexin-v"

    if shutil.which("node") is None:
        raise UpstreamError("同花顺", f"没有 Node，且 Python hexin 失败：{detail}")

    opts = json.dumps({"serverTime": server_time, "userAgent": USER_AGENT})
    script = (
        "const { buildFingerprint, encodeHexinV } = require(process.argv[1]);"
        "process.stdout.write(encodeHexinV(buildFingerprint(JSON.parse(process.argv[2]))));"
    )
    try:
        proc = await asyncio.create_subprocess_exec(
            "node",
            "-e",
            script,
            str(THS_HEXIN_JS),
            opts,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise UpstreamError("同花顺", f"Node hexin 不可用：{detail or exc}") from exc
    stdout, stderr = await proc.communicate()
    token = (stdout or b"").decode().strip()
    if proc.returncode != 0 or not token:
        err = (stderr or b"").decode().strip() or detail or "没有算出 hexin-v"
        raise UpstreamError("同花顺", err)
    hub.ths_hexin = (time.monotonic(), token)
    return token


def _is_serverless() -> bool:
    return shutil.which("node") is None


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
    last: Exception | None = None
    for attempt in range(2):
        try:
            response = await hub.http.get(url, headers=headers, timeout=12.0)
            response.raise_for_status()
            return _decode(response.content, "gbk")
        except httpx.HTTPError as exc:
            last = exc
            # 同花顺偶发断连/限流，换一枚 hexin 再试一次。
            hub.ths_hexin = None
            if attempt == 0:
                await asyncio.sleep(0.25)
                token = await _ths_hexin_v(hub)
                headers["hexin-v"] = token
                headers["Cookie"] = f"v={token}"
                continue
            raise UpstreamError("同花顺概念", "概念接口暂时不可用") from exc
    raise UpstreamError("同花顺概念", "概念接口暂时不可用") from last


async def _ths_concept_page(hub: Hub, cid: str, page: int = 1) -> tuple[list[dict], int]:
    html = await _ths_ajax(
        hub,
        f"https://q.10jqka.com.cn/gn/detail/field/199112/order/desc/page/{page}/ajax/1/code/{cid}/",
        f"https://q.10jqka.com.cn/gn/detail/code/{cid}/",
    )
    return parse_ths_concept_stocks(html)


def _concept_members_snap_path(cid: str) -> Path:
    return CACHE_DIR / f"concept-members-{cid}.json"


def _read_concept_members_snap(cid: str) -> tuple[list[dict], bool, str] | None:
    path = _concept_members_snap_path(cid)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    rows = payload.get("rows") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    origin = str(payload.get("origin") or "web")
    if origin not in {"web", "hithink"}:
        origin = "web"
    return rows, bool(payload.get("truncated")), origin


def _write_concept_members_snap(cid: str, rows: list[dict], truncated: bool, origin: str = "web") -> None:
    path = _concept_members_snap_path(cid)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"rows": rows, "truncated": truncated, "origin": origin}, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(path)
    except OSError:
        return


def _remember_concept_members(hub: Hub, node: str, rows: list[dict], truncated: bool, pages: int, origin: str) -> None:
    hub.sw_members[node] = (time.monotonic(), rows, truncated, pages)
    hub.member_origin[node] = origin


async def _concept_ref(hub: Hub, cid: str) -> dict:
    """站内概念的 cid、名称和 platecode。成分接口要用 platecode，不能用 cid。"""
    node = f"ths_{cid}"
    found = {"cid": cid, "name": "", "platecode": ""}
    meta_name = str((hub.board_meta.get(node) or {}).get("name") or "").strip()
    if meta_name and meta_name != node:
        found["name"] = meta_name

    def absorb(rows) -> bool:
        for row in rows or []:
            if str(row.get("cid") or "") != cid and row.get("id") != node:
                continue
            plate = str(row.get("platecode") or "").strip()
            name = str(row.get("name") or "").strip()
            if plate:
                found["platecode"] = plate
            if name and name != node:
                found["name"] = name
            if found["platecode"] and found["name"]:
                return True
        return False

    if absorb(hub.ths_concepts):
        return found
    try:
        absorb(await _concept_search_index(hub))
    except UpstreamError:
        pass
    return found


async def _hithink_concept_catalog(hub: Hub) -> list[dict]:
    async def factory():
        data = await hithink_get(hub.http, CATALOG_PATH, concept_catalog_params())
        rows = index_catalog_rows(data)
        if len(rows) < 40:
            raise UpstreamError("同花顺官方", "概念目录不完整")
        return rows

    data, _stale = await hub.store.fetch(
        "hithink-ths-concept-catalog",
        CATALOG_TTL,
        factory,
        stale=CATALOG_STALE,
        fail_cooldown=FAIL_COOLDOWN,
    )
    return data


async def _hithink_concept_member_rows(hub: Hub, cid: str) -> list[dict]:
    ref = await _concept_ref(hub, cid)
    plate = str(ref.get("platecode") or "")
    catalog = None if plate.isdigit() else await _hithink_concept_catalog(hub)
    thscode = resolve_concept_thscode(plate, ref.get("name"), catalog)
    if not thscode:
        raise UpstreamError("同花顺官方", "对不上概念代码")

    async def factory():
        data = await hithink_get(hub.http, CONSTITUENTS_PATH, concept_constituent_params(thscode))
        rows = concept_member_rows(data)
        if not rows:
            raise UpstreamError("同花顺官方", "概念成分是空的")
        return rows

    data, _stale = await hub.store.fetch(
        f"hithink-concept-members:{thscode}",
        MEMBERS_TTL,
        factory,
        stale=MEMBERS_STALE,
        fail_cooldown=FAIL_COOLDOWN,
    )
    return data


def _concept_member_page_cap() -> int:
    return 3 if _is_serverless() else 8


def _concept_members_snap_age(cid: str) -> float | None:
    path = _concept_members_snap_path(cid)
    try:
        return max(0.0, time.time() - path.stat().st_mtime)
    except OSError:
        return None


def _members_cache_hit(hub: Hub, node: str, cached: tuple, max_pages: int) -> tuple[list[dict], bool] | None:
    if time.monotonic() - cached[0] >= 150:
        return None
    # 网页缓存往往被页数截断。有官方密钥时不能把它当成已经拉全。
    if hithink_api_key() and hub.member_origin.get(node) != "hithink":
        return None
    rows, truncated = cached[1], cached[2]
    fetched_pages = cached[3] if len(cached) > 3 else 1
    if not truncated or fetched_pages >= max_pages:
        return rows, truncated
    return None


async def _load_concept_member_pages(hub: Hub, cid: str, max_pages: int) -> tuple[list[dict], bool, int]:
    """同一概念的成分页一起拉。先等第 1 页再翻页会多一轮往返。"""
    semaphore = asyncio.Semaphore(3 if _is_serverless() else 4)

    async def load(page: int):
        async with semaphore:
            try:
                return await _ths_concept_page(hub, cid, page)
            except UpstreamError:
                return None

    loaded = await asyncio.gather(*(load(page) for page in range(1, max_pages + 1)))
    if not loaded or loaded[0] is None:
        raise UpstreamError("同花顺概念", "概念成分暂时没有返回")
    total_pages = 1
    parsed: list[list[dict] | None] = []
    for item in loaded:
        if item is None:
            parsed.append(None)
            continue
        page_rows, total = item
        total_pages = max(total_pages, total)
        parsed.append(page_rows)
    rows: list[dict] = []
    seen: set[str] = set()
    fetched = 0
    for page, batch in enumerate(parsed, start=1):
        if page > total_pages:
            break
        if not batch:
            continue
        fetched = page
        for row in batch:
            code = row.get("code")
            if not code or code in seen:
                continue
            seen.add(code)
            rows.append(row)
    if not rows:
        raise UpstreamError("同花顺概念", "概念成分是空的")
    truncated = total_pages > max_pages
    return rows, truncated, fetched or 1


async def _refresh_concept_members(
    hub: Hub,
    cid: str,
    max_pages: int,
    fresh_web: tuple[list[dict], bool] | None = None,
) -> tuple[list[dict], bool]:
    node = f"ths_{cid}"
    if hithink_api_key():
        try:
            rows = await _hithink_concept_member_rows(hub, cid)
            _remember_concept_members(hub, node, rows, False, 1, "hithink")
            _write_concept_members_snap(cid, rows, False, "hithink")
            return rows, False
        except UpstreamError:
            if fresh_web:
                hub.member_origin.setdefault(node, "web")
                return fresh_web
    try:
        rows, truncated, fetched = await _load_concept_member_pages(hub, cid, max_pages)
    except UpstreamError:
        snap = _read_concept_members_snap(cid)
        if not snap:
            raise
        rows, truncated, origin = snap
        _remember_concept_members(hub, node, rows, truncated, max_pages, origin)
        return rows, truncated
    _remember_concept_members(hub, node, rows, truncated, fetched, "web")
    _write_concept_members_snap(cid, rows, truncated, "web")
    return rows, truncated


def _consume_task_error(task: asyncio.Task) -> None:
    if task.cancelled():
        return
    try:
        task.exception()
    except (asyncio.CancelledError, asyncio.InvalidStateError):
        return


def _kick_concept_members(
    hub: Hub,
    cid: str,
    max_pages: int | None = None,
    fresh_web: tuple[list[dict], bool] | None = None,
) -> None:
    """成分没在有效期内就后台补，不挡住概念榜。"""
    if max_pages is None:
        max_pages = _concept_member_page_cap()
    node = f"ths_{cid}"
    cached = hub.sw_members.get(node)
    if cached and _members_cache_hit(hub, node, cached, max_pages):
        return
    task = hub.ths_member_tasks.get(node)
    if task is not None and not task.done():
        return
    task = asyncio.create_task(_refresh_concept_members(hub, cid, max_pages, fresh_web))
    task.add_done_callback(_consume_task_error)
    hub.ths_member_tasks[node] = task


def _snap_serves_now(snap: tuple[list[dict], bool, str]) -> bool:
    """快照只能代替同一种来源：有密钥用官方成分，没密钥用网页成分。"""
    _rows, _truncated, origin = snap
    if hithink_api_key():
        return origin == "hithink"
    return origin == "web"


async def _ths_concept_members(hub: Hub, cid: str, max_pages: int | None = None) -> tuple[list[dict], bool]:
    """同花顺概念成分。有官方密钥时用完整成分；否则并行翻网页，有快照就先返回。"""
    if max_pages is None:
        max_pages = _concept_member_page_cap()
    node = f"ths_{cid}"
    cached = hub.sw_members.get(node)
    fresh_web = None
    if cached and time.monotonic() - cached[0] < 150:
        hit = _members_cache_hit(hub, node, cached, max_pages)
        if hit:
            hub.member_origin.setdefault(node, "web")
            return hit
        rows, truncated = cached[1], cached[2]
        fetched_pages = cached[3] if len(cached) > 3 else 1
        if (not truncated or fetched_pages >= max_pages) and hub.member_origin.get(node) != "hithink":
            fresh_web = (rows, truncated)
    snap = _read_concept_members_snap(cid)
    age = _concept_members_snap_age(cid)
    if snap and _snap_serves_now(snap) and fresh_web is None:
        rows, truncated, origin = snap
        if age is not None and age < 150:
            _remember_concept_members(hub, node, rows, truncated, max_pages, origin)
            return rows, truncated
        _kick_concept_members(hub, cid, max_pages)
        return rows, truncated
    task = hub.ths_member_tasks.get(node)
    if task is not None and not task.done() and fresh_web is None:
        return await task
    task = asyncio.create_task(_refresh_concept_members(hub, cid, max_pages, fresh_web))
    task.add_done_callback(_consume_task_error)
    hub.ths_member_tasks[node] = task
    return await task


async def _ensure_concept_meta(hub: Hub, node: str) -> None:
    """成分股请求只要名字/涨幅，不要为了 meta 重拉整份概念榜。"""
    if node in hub.board_meta:
        return
    name = None
    pct = None
    leader = None
    for row in hub.ths_concepts or []:
        if row.get("id") == node:
            name = row.get("name")
            pct = row.get("pct")
            leader = row.get("leader_code")
            break
    if name is None:
        try:
            for row in await _concept_search_index(hub):
                if row.get("id") == node:
                    name = row.get("name")
                    break
        except UpstreamError:
            pass
    hub.board_meta[node] = {
        "id": node,
        "name": name or node,
        "kind": "concept",
        "pct": pct,
        "note": "同花顺概念",
        "leader_code": leader,
    }


def _concept_quote_from_realhead(text: str) -> dict:
    """同花顺概念指数：涨跌家数在 38/39，总数在 37，当日累计成交额在 19。v2/v6 realhead 字段相同。"""
    items = _ths_jsonp(text).get("items") or {}

    def num(key: str) -> float | None:
        try:
            return float(items[key])
        except (KeyError, TypeError, ValueError):
            return None

    total = num("37")
    up = num("38")
    down = num("39")
    flat = None
    if total is not None and up is not None and down is not None:
        flat = max(0, int(round(total)) - int(round(up)) - int(round(down)))
    out: dict = {
        "count": None if total is None else int(round(total)),
        "up": None if up is None else int(round(up)),
        "down": None if down is None else int(round(down)),
        "flat": flat,
        "pct": num("199112"),
    }
    amount = num("19")
    if amount is not None and amount > 0:
        out["amount"] = amount
    stamp = str(items.get("updateTime") or "")
    digits = "".join(ch for ch in stamp if ch.isdigit())
    if len(digits) >= 8:
        out["session_date"] = digits[:8]
    if len(digits) >= 12:
        out["session_hhmm"] = digits[8:12]
    return out


def _apply_ths_concept_quote(row: dict, quote: dict) -> None:
    if quote.get("pct") is not None:
        row["pct"] = quote["pct"]
    for key in ("count", "up", "down", "flat", "amount"):
        if quote.get(key) is not None:
            row[key] = quote[key]


async def _ths_concept_quote(hub: Hub, platecode: str) -> dict:
    """v2 realhead 与 v6 字段相同，往返更短。v2 失败再退回 v6。"""
    last: Exception | None = None
    for url in (
        f"https://d.10jqka.com.cn/v2/realhead/48_{platecode}/last.js",
        f"https://d.10jqka.com.cn/v6/realhead/48_{platecode}/last.js",
    ):
        try:
            text = await _request(hub, url, None, 6, "同花顺概念")
            quote = _concept_quote_from_realhead(text)
        except UpstreamError as exc:
            last = exc
            continue
        if quote.get("pct") is None and quote.get("up") is None:
            continue
        return quote
    raise last or UpstreamError("同花顺概念", "概念指数没有返回")


def _concept_board_snap_path() -> Path:
    return CACHE_DIR / "concept-boards.json"


def _read_concept_board_snap() -> dict | None:
    try:
        payload = json.loads(_concept_board_snap_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list) or len(items) < 40:
        return None
    return payload


def _write_concept_board_snap(payload: dict) -> None:
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list) or len(items) < 40:
        return
    cleaned = []
    for row in items:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        cleaned.append({key: value for key, value in row.items() if key != "_sample_codes"})
    body = {"kind": "concept", "source": payload.get("source") or THS_CONCEPT_SOURCE, "items": cleaned}
    path = _concept_board_snap_path()
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        return


def _seed_concept_board(hub: Hub) -> None:
    snap = _read_concept_board_snap()
    if snap:
        hub.store.seed_stale("boards-concept", snap, stale=CONCEPT_BOARD_STALE)


def _concept_board_prior(hub: Hub) -> bool:
    item = hub.store._data.get("boards-concept")
    if item and item[2] > time.monotonic():
        return True
    return _read_concept_board_snap() is not None


def _concept_cid(row: dict) -> str:
    cid = str(row.get("cid") or "")
    if cid:
        return cid
    node = str(row.get("id") or "")
    if node.startswith("ths_"):
        return node.split("_", 1)[1]
    return ""


def _apply_concept_leader(row: dict, stocks: list[dict]) -> None:
    if not stocks:
        return
    leader = max(
        (item for item in stocks if item.get("pct") is not None),
        key=lambda item: item["pct"],
        default=stocks[0],
    )
    row["leader_code"] = leader.get("code")
    row["leader_name"] = leader.get("name")
    row["leader_pct"] = leader.get("pct")
    row["_sample_codes"] = [item["code"] for item in stocks if item.get("code")]


def _apply_concept_limits(rows: list[dict], pools: dict | None) -> None:
    if not pools:
        for row in rows:
            row.pop("_sample_codes", None)
        return
    zt = {item["code"] for item in pools["zt"]["rows"]}
    zb = {item["code"] for item in pools["zb"]["rows"]}
    dt = {item["code"] for item in pools["dt"]["rows"]}
    for row in rows:
        raw = row.pop("_sample_codes", None)
        if not raw:
            row.setdefault("limit_up", None)
            row.setdefault("broken", None)
            row.setdefault("limit_down", None)
            continue
        codes = set(raw)
        row["limit_up"] = len(codes & zt)
        row["broken"] = len(codes & zb)
        row["limit_down"] = len(codes & dt)


def _sort_concept_items(items: list[dict]) -> None:
    items.sort(key=lambda item: item["pct"] if item.get("pct") is not None else -999, reverse=True)


async def _load_concept_index(hub: Hub) -> list[dict]:
    html = await _ths_ajax(
        hub,
        "https://q.10jqka.com.cn/gn/index/field/199112/sort/desc/page/1/ajax/1/",
        "https://q.10jqka.com.cn/gn/",
    )
    try:
        rows = parse_ths_gn_section(html)
    except ValueError as exc:
        raise UpstreamError("同花顺概念", str(exc)) from exc
    return rows


def _pack_boards(hub: Hub, kind: str, source: str, rows: list[dict], active: bool) -> dict:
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


async def _concept_pools(hub: Hub) -> dict | None:
    try:
        return await get_pools(hub)
    except Exception:
        return None


def _stamp_concept_limits(items: list[dict], pools: dict | None, hub: Hub) -> None:
    _apply_concept_limits(items, pools)
    for row in items:
        _remember_board(hub, row)


async def _write_concept_snap_after(hub: Hub, tail: asyncio.Task, payload: dict, gen: int) -> None:
    try:
        await tail
    except Exception:
        return
    if hub.concept_board_gen != gen:
        return
    _write_concept_board_snap(payload)


async def _enrich_concept_items(hub: Hub, items: list[dict], *, full: bool) -> asyncio.Task | None:
    """补涨跌家数和领涨。冷启动只等一屏，其余在同一份榜单上补完。"""
    serverless = _is_serverless()
    leader_n = 20 if serverless else 40
    quote_sem = asyncio.Semaphore(12 if serverless else 16)
    leader_sem = asyncio.Semaphore(6)
    note = (
        THS_CONCEPT_NOTE
        + f"；涨跌家数来自概念指数；领涨与抽样涨停只补涨幅靠前约 {leader_n} 个概念"
    )
    for row in items:
        row["source"] = THS_CONCEPT_SOURCE
        row["standard"] = THS_CONCEPT_SOURCE
        row["stat_note"] = note
    _sort_concept_items(items)
    hub.ths_concepts = items
    if items:
        top_cid = _concept_cid(items[0])
        if top_cid:
            _kick_concept_members(hub, top_cid)
    pools_task = asyncio.create_task(_concept_pools(hub))

    async def apply_pools() -> None:
        _stamp_concept_limits(items, await pools_task, hub)
        _sort_concept_items(items)

    async def quote_one(row: dict) -> None:
        plate = str(row.get("platecode") or "")
        if not plate:
            return
        hit = hub.ths_plate_quotes.get(plate)
        if hit and time.monotonic() - hit[0] < CONCEPT_QUOTE_TTL:
            _apply_ths_concept_quote(row, hit[1])
            return
        async with quote_sem:
            hit = hub.ths_plate_quotes.get(plate)
            if hit and time.monotonic() - hit[0] < CONCEPT_QUOTE_TTL:
                _apply_ths_concept_quote(row, hit[1])
                return
            try:
                quote = await _ths_concept_quote(hub, plate)
            except Exception:
                return
            hub.ths_plate_quotes[plate] = (time.monotonic(), quote)
            _apply_ths_concept_quote(row, quote)

    async def leader_one(row: dict) -> None:
        cid = _concept_cid(row)
        if not cid:
            return
        hit = hub.ths_leader_pages.get(cid)
        if hit and time.monotonic() - hit[0] < 150:
            _apply_concept_leader(row, hit[1])
            return
        async with leader_sem:
            hit = hub.ths_leader_pages.get(cid)
            if hit and time.monotonic() - hit[0] < 150:
                _apply_concept_leader(row, hit[1])
                return
            stocks: list[dict] = []
            for attempt in range(2):
                try:
                    stocks, _total = await _ths_concept_page(hub, cid, 1)
                    break
                except Exception:
                    if attempt == 0:
                        await asyncio.sleep(0.2)
                        continue
                    return
            if not stocks:
                return
            hub.ths_leader_pages[cid] = (time.monotonic(), stocks)
            _apply_concept_leader(row, stocks)

    pending_quotes: list[dict] = []
    for row in items:
        plate = str(row.get("platecode") or "")
        hit = hub.ths_plate_quotes.get(plate) if plate else None
        if hit and time.monotonic() - hit[0] < CONCEPT_QUOTE_TTL:
            _apply_ths_concept_quote(row, hit[1])
        elif plate:
            pending_quotes.append(row)
    leader_rows = items[:leader_n]
    pending_leaders: list[dict] = []
    for row in leader_rows:
        cid = _concept_cid(row)
        hit = hub.ths_leader_pages.get(cid) if cid else None
        if hit and time.monotonic() - hit[0] < 150:
            _apply_concept_leader(row, hit[1])
        elif cid:
            pending_leaders.append(row)

    if full or len(pending_quotes) <= CONCEPT_SCREEN:
        await asyncio.gather(
            *(quote_one(row) for row in pending_quotes),
            *(leader_one(row) for row in pending_leaders),
        )
        await apply_pools()
        return None

    # 冷启动只等涨幅靠前一屏的涨跌家数。领涨页经常被同花顺拖住，没赶上的留在后台补。
    screen_ids = {id(row) for row in items[:CONCEPT_SCREEN]}
    screen_quotes = [asyncio.create_task(quote_one(row)) for row in pending_quotes if id(row) in screen_ids]
    screen_leaders = [asyncio.create_task(leader_one(row)) for row in pending_leaders if id(row) in screen_ids]
    if screen_quotes:
        await asyncio.wait(screen_quotes, timeout=3)
    if screen_leaders:
        await asyncio.wait(screen_leaders, timeout=0.8)
    if pools_task.done():
        await apply_pools()
    rest = [asyncio.create_task(quote_one(row)) for row in pending_quotes if id(row) not in screen_ids]
    rest += [asyncio.create_task(leader_one(row)) for row in pending_leaders if id(row) not in screen_ids]
    rest += [task for task in screen_quotes + screen_leaders if not task.done()]
    if not rest and pools_task.done():
        return None

    async def finish() -> None:
        if rest:
            await asyncio.gather(*rest, return_exceptions=True)
        await apply_pools()

    return asyncio.create_task(finish())


async def _concept_board_payload(hub: Hub, info: dict) -> dict:
    """概念榜。已有快照时等完整刷新再替换；没有快照时先返回一屏。"""
    hub.concept_board_gen += 1
    gen = hub.concept_board_gen
    rows = await _load_concept_index(hub)
    payload = _pack_boards(hub, "concept", THS_CONCEPT_SOURCE, rows, info["active"])
    items = payload["items"]
    tail = await _enrich_concept_items(hub, items, full=_concept_board_prior(hub))
    if hub.concept_board_gen != gen:
        return payload
    # 先落一份能打开的榜。后台把涨跌家数补齐后再覆盖。
    _write_concept_board_snap(payload)
    if tail is not None:
        asyncio.create_task(_write_concept_snap_after(hub, tail, payload, gen))
    return payload


async def _concept_search_index(hub: Hub) -> list[dict]:
    """搜索用轻量概念目录：只拉 gnSection 名字，不补领涨/涨停。"""

    async def factory():
        html = await _ths_ajax(
            hub,
            "https://q.10jqka.com.cn/gn/index/field/199112/sort/desc/page/1/ajax/1/",
            "https://q.10jqka.com.cn/gn/",
        )
        try:
            rows = parse_ths_gn_section(html)
        except ValueError as exc:
            raise UpstreamError("同花顺概念", str(exc)) from exc
        for row in rows:
            row["kind"] = "concept"
            row["source"] = THS_CONCEPT_SOURCE
        return rows

    data, _stale = await hub.store.fetch("concept-search-index", 600, factory, stale=3600)
    return data


def _theme_disk_path() -> Path:
    return CACHE_DIR / "ths-stock-concepts.json"


def _load_theme_disk(hub: Hub) -> None:
    if hub.theme_disk_loaded:
        return
    hub.theme_disk_loaded = True
    try:
        payload = json.loads(_theme_disk_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    codes = payload.get("codes") if isinstance(payload, dict) else None
    if not isinstance(codes, dict):
        return
    now_wall = time.time()
    now_mono = time.monotonic()
    for code, item in codes.items():
        if not (isinstance(code, str) and CODE_RE.fullmatch(code) and isinstance(item, dict)):
            continue
        saved = item.get("at")
        concepts = item.get("concepts")
        if not isinstance(saved, (int, float)) or not isinstance(concepts, list):
            continue
        age = now_wall - float(saved)
        if age < 0 or age > THEME_MEMBER_TTL or code in hub.theme_members:
            continue
        hub.theme_members[code] = (now_mono - age, concepts)


def _write_theme_disk(hub: Hub) -> None:
    now_mono = time.monotonic()
    now_wall = time.time()
    codes: dict[str, dict] = {}
    for code, (stamp, concepts) in hub.theme_members.items():
        age = now_mono - stamp
        if age > THEME_MEMBER_TTL or not isinstance(concepts, list):
            continue
        codes[code] = {"at": now_wall - age, "concepts": concepts}
    path = _theme_disk_path()
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"codes": codes}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        return


def _theme_semaphore(hub: Hub) -> asyncio.Semaphore:
    if hub.theme_sem is None:
        hub.theme_sem = asyncio.Semaphore(THEME_FETCH_CONCURRENCY)
    return hub.theme_sem


async def _fetch_stock_concepts(hub: Hub, code: str) -> list[dict]:
    html = await _request(
        hub,
        f"https://basic.10jqka.com.cn/{code}/concept.html",
        None,
        12,
        "同花顺概念",
        "gbk",
    )
    try:
        return parse_ths_stock_concepts(html)
    except ValueError as exc:
        raise UpstreamError("同花顺概念", str(exc)) from exc


async def _load_one_theme(hub: Hub, code: str) -> None:
    try:
        async with _theme_semaphore(hub):
            for attempt in range(2):
                try:
                    concepts = await _fetch_stock_concepts(hub, code)
                    break
                except UpstreamError:
                    if attempt == 0:
                        await asyncio.sleep(0.35)
                        continue
                    hub.theme_fail_until[code] = time.monotonic() + THEME_FAIL_COOLDOWN
                    return
            else:
                return
            hub.theme_members[code] = (time.monotonic(), concepts)
            hub.theme_fail_until.pop(code, None)
    finally:
        current = hub.theme_tasks.get(code)
        if current is asyncio.current_task():
            hub.theme_tasks.pop(code, None)


async def _save_themes_later(hub: Hub, tasks: set[asyncio.Task]) -> None:
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _write_theme_disk(hub)


THEME_PRIORITY_HEAD = 40


async def _ensure_theme_membership(hub: Hub, codes: list[str], budget: float) -> bool:
    """补齐股票到同花顺概念的归属。优先等待前排（第一屏）股票，其余在后台补齐。"""
    _load_theme_disk(hub)
    now = time.monotonic()
    unique = list(dict.fromkeys(codes))
    head_pending: list[asyncio.Task] = []
    tail_pending: list[asyncio.Task] = []
    for idx, code in enumerate(unique):
        cached = hub.theme_members.get(code)
        if cached and now - cached[0] < THEME_MEMBER_TTL:
            continue
        if hub.theme_fail_until.get(code, 0) > now:
            continue
        task = hub.theme_tasks.get(code)
        if task is None or task.done():
            task = asyncio.create_task(_load_one_theme(hub, code), name=f"theme-{code}")
            hub.theme_tasks[code] = task
        if idx < THEME_PRIORITY_HEAD:
            head_pending.append(task)
        else:
            tail_pending.append(task)
    if not head_pending and not tail_pending:
        return False
    if budget > 0 and head_pending:
        done, not_done = await asyncio.wait(head_pending, timeout=budget)
    else:
        done, not_done = set(), set(head_pending)
    if done:
        _write_theme_disk(hub)
    remaining = set(not_done) | set(tail_pending)
    if remaining:
        asyncio.create_task(_save_themes_later(hub, remaining))
    return bool(not_done)


def _theme_fetch_budget(hub: Hub, codes: list[str]) -> float:
    """前排缺失多时给足等待预算让第一屏尽量填满；已齐则 0 等待。"""
    _load_theme_disk(hub)
    now = time.monotonic()
    head = list(dict.fromkeys(codes))[:THEME_PRIORITY_HEAD]
    if not head:
        return 0.0
    missing = 0
    for code in head:
        cached = hub.theme_members.get(code)
        if cached and now - cached[0] < THEME_MEMBER_TTL:
            continue
        if hub.theme_fail_until.get(code, 0) > now:
            continue
        missing += 1
    if missing == 0:
        return 0.0
    if missing >= max(6, len(head) // 3):
        return 3.5
    return 0.8


async def _concept_catalog(hub: Hub) -> list[dict]:
    try:
        return await _concept_search_index(hub)
    except UpstreamError:
        return [row for row in (hub.ths_concepts or []) if row.get("id") and row.get("name")]


def theme_board_context(scope: str, node: str | None, listed_name: str | None, catalog: list[dict], meta: dict | None = None) -> dict | None:
    """当前左侧申万或概念板块。全市场、进军半路、没选板块的自选没有这个上下文。"""
    if scope not in {"board", "codes"}:
        return None
    node = str(node or "")
    if not node.startswith(("sw1_", "sw2_", "ths_", "gn_", "chgn_", "cls")):
        return None
    name = ""
    if scope == "board":
        name = str(listed_name or "").strip()
        if name == node:
            name = ""
    if not name and meta:
        meta_name = str(meta.get("name") or "").strip()
        if meta_name and meta_name != node:
            name = meta_name
    if not name:
        for row in catalog:
            if str(row.get("id") or "") == node:
                name = str(row.get("name") or "").strip()
                break
    if not name and not node.startswith(("ths_", "gn_", "chgn_")):
        return None
    return {"id": node, "name": name}


async def attach_stock_themes(
    hub: Hub,
    rows: list[dict],
    *,
    scope: str = "",
    node: str | None = None,
    board_name: str | None = None,
    fetch_budget: float | None = None,
    fetch_missing: bool = True,
) -> bool:
    """给成分股挂上同花顺题材：优先非水标签及相关/最热，不足用 F10 核心顺序兜底。返回前排是否仍在补齐。"""
    if not rows:
        return False
    pending = False
    try:
        codes = [str(row.get("code") or "") for row in rows if CODE_RE.fullmatch(str(row.get("code") or ""))]
        catalog_task = asyncio.create_task(_concept_catalog(hub))
        if fetch_missing:
            budget = _theme_fetch_budget(hub, codes) if fetch_budget is None else fetch_budget
            pending = await _ensure_theme_membership(hub, codes, budget)
        else:
            _load_theme_disk(hub)
        try:
            catalog = await catalog_task
        except Exception:
            catalog = []
        board = theme_board_context(scope, node, board_name, catalog, hub.board_meta.get(str(node or "")))
        now = time.monotonic()
        for row in rows:
            code = str(row.get("code") or "")
            cached = hub.theme_members.get(code)
            if cached is None or now - cached[0] >= THEME_MEMBER_TTL:
                continue
            theme = primary_theme(cached[1], catalog, board)
            if not theme:
                row["theme_tags"] = []
                row["theme_others"] = []
                continue
            row["theme_tags"] = theme["tags"]
            row["theme_others"] = theme["others"]
    except Exception:
        return False
    return pending


def _pulse_ttls(info: dict) -> tuple[float, float]:
    """分钟线、日线的缓存秒数。盘中只勤刷新轻量分时，日线一天拉一次即可。"""
    if info.get("phase") in {"morning", "afternoon"}:
        return 120, 6 * 3600
    if info.get("phase") == "lunch":
        return 3600, 6 * 3600
    return 6 * 3600, 6 * 3600


def _pulse_quote_ttl(info: dict) -> float:
    """realhead 缓存秒数。仅在收盘后缺当日成交额或核对节假日时按需拉取。"""
    if info.get("phase") in {"morning", "afternoon"}:
        return 120
    if info.get("phase") == "lunch":
        return 3600
    return 6 * 3600


def _pulse_specs(kind: str, items: list[dict]) -> list[dict]:
    specs = []
    seen: set[str] = set()
    for row in items:
        row_id = str(row.get("id") or "")
        if not row_id or row_id in seen:
            continue
        if kind == "industry":
            if row.get("level") == 2 or row_id.startswith("sw2_"):
                continue
            code = SW1_CODE_BY_NAME.get(str(row.get("name") or "").strip())
            if not code:
                continue
            seen.add(row_id)
            specs.append({
                "row_id": row_id,
                "key": f"sw:{code}",
                "market": SW_MARKET,
                "code": code,
                "name": str(row.get("name") or ""),
            })
        elif kind == "concept":
            code = str(row.get("platecode") or "").strip()
            if not code.isdigit():
                continue
            seen.add(row_id)
            specs.append({
                "row_id": row_id,
                "key": f"gn:{code}",
                "market": CONCEPT_MARKET,
                "code": code,
                "name": str(row.get("name") or ""),
            })
    return specs


def _pulse_fetch_specs(kind: str, specs: list[dict]) -> list[dict]:
    """行业全量 31 个；概念只优先拉排在前面的可见主线批次，避免 300 个概念把上游打限流。"""
    if kind == "concept":
        return specs[:PULSE_CONCEPT_LIMIT]
    return specs


def _pulse_path(key: str) -> Path:
    safe = key.replace(":", "_")
    return CACHE_DIR / "pulse" / f"{safe}.json"


def _series_from_disk(payload: dict) -> Series | None:
    daily_raw = payload.get("daily")
    minute_raw = payload.get("minutes")
    if not isinstance(daily_raw, list) or not isinstance(minute_raw, list):
        return None
    daily = []
    for item in daily_raw:
        if not isinstance(item, list) or len(item) < 3:
            continue
        try:
            daily.append((str(item[0]), float(item[1]), float(item[2])))
        except (TypeError, ValueError):
            continue
    minutes = []
    for item in minute_raw:
        if not isinstance(item, list) or len(item) < 3:
            continue
        stamp = str(item[0])
        if len(stamp) != 12:
            continue
        try:
            minutes.append((stamp, float(item[1]), float(item[2])))
        except (TypeError, ValueError):
            continue
    from app.pulse import DailyBar, MinuteBar

    quote_close = payload.get("quote_close")
    quote_pct = payload.get("quote_pct")
    quote_amount = payload.get("quote_amount")
    try:
        quote_close = None if quote_close is None else float(quote_close)
    except (TypeError, ValueError):
        quote_close = None
    try:
        quote_pct = None if quote_pct is None else float(quote_pct)
    except (TypeError, ValueError):
        quote_pct = None
    try:
        quote_amount = None if quote_amount is None else float(quote_amount)
    except (TypeError, ValueError):
        quote_amount = None
    if quote_amount is not None and quote_amount <= 0:
        quote_amount = None
    return Series(
        code=str(payload.get("code") or ""),
        name=str(payload.get("name") or ""),
        daily=[DailyBar(date, close, amount) for date, close, amount in daily],
        minutes=[MinuteBar(stamp[:8], stamp[8:], close, amount) for stamp, close, amount in minutes],
        quote_date=str(payload.get("quote_date") or ""),
        quote_close=quote_close,
        quote_pct=quote_pct,
        quote_amount=quote_amount,
        session_date=str(payload.get("session_date") or ""),
    )


def _read_pulse_disk(key: str) -> dict | None:
    try:
        payload = json.loads(_pulse_path(key).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    series = _series_from_disk(payload)
    if series is None or (not series.daily and not series.minutes):
        return None
    try:
        daily_at = float(payload.get("daily_at") or 0)
        minute_at = float(payload.get("minute_at") or 0)
        quote_at = float(payload.get("quote_at") or 0)
    except (TypeError, ValueError):
        return None
    return {"series": series, "daily_at": daily_at, "minute_at": minute_at, "quote_at": quote_at}


def _write_pulse_disk(key: str, record: dict) -> None:
    series: Series = record["series"]
    body = {
        "code": series.code,
        "name": series.name,
        "daily_at": record["daily_at"],
        "minute_at": record["minute_at"],
        "quote_at": record.get("quote_at") or 0,
        "quote_date": series.quote_date,
        "quote_close": series.quote_close,
        "quote_pct": series.quote_pct,
        "quote_amount": series.quote_amount,
        "session_date": series.session_date,
        "daily": [[bar.date, bar.close, bar.amount] for bar in series.daily],
        "minutes": [[bar.date + bar.hhmm, bar.close, bar.amount] for bar in series.minutes],
    }
    path = _pulse_path(key)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        return


def _series_amt_ready(series: Series) -> bool:
    """该板块此刻是否能直接算出 5 日额比。"""
    trade_date, cutoff, phase = series_asof(series)
    if amount_ratio(series, trade_date=trade_date, cutoff=cutoff, phase=phase) is not None:
        return True
    if cutoff == CLOSE_HHMM and close_amount_ratio(series, trade_date=trade_date) is not None:
        return True
    return False


def _pulse_record_fresh(record: dict | None, info: dict, now: float) -> bool:
    if record is None:
        return False
    series = record["series"]
    if not _series_amt_ready(series):
        return False
    minute_ttl, daily_ttl = _pulse_ttls(info)
    _trade_date, cutoff, phase = series_asof(series)
    if phase in {"morning", "afternoon"}:
        return now - float(record.get("minute_at") or 0) < minute_ttl
    if phase == "lunch":
        return now - float(record.get("minute_at") or 0) < minute_ttl
    if cutoff == CLOSE_HHMM:
        stamp = max(
            float(record.get("daily_at") or 0),
            float(record.get("minute_at") or 0),
            float(record.get("quote_at") or 0),
        )
        return now - stamp < daily_ttl
    return now - float(record.get("minute_at") or 0) < minute_ttl


def _pulse_ready(hub: Hub, specs: list[dict]) -> bool:
    now = time.monotonic()
    for spec in specs:
        key = spec["key"]
        record = hub.pulse_series.get(key)
        if record is not None and _series_amt_ready(record["series"]):
            continue
        miss_at = hub.pulse_miss.get(key)
        if miss_at is not None and now - miss_at < PULSE_MISS_TTL:
            continue
        return False
    return True


def _pulse_stale(hub: Hub, specs: list[dict], info: dict) -> bool:
    now = time.time()
    mono = time.monotonic()
    for spec in specs:
        key = spec["key"]
        record = hub.pulse_series.get(key)
        if _pulse_record_fresh(record, info, now):
            continue
        miss_at = hub.pulse_miss.get(key)
        if miss_at is not None and mono - miss_at < PULSE_MISS_TTL:
            continue
        return True
    return False


def _blank_pulse_rows(items: list[dict]) -> None:
    for row in items:
        row.update(blank_pulse())


def _apply_pulse(kind: str, items: list[dict], specs: list[dict], hub: Hub, *, now=None) -> None:
    series_by_id: dict[str, Series] = {}
    for spec in specs:
        key = spec["key"]
        record = hub.pulse_series.get(key)
        if record is None and key not in hub.pulse_disk_checked:
            hub.pulse_disk_checked.add(key)
            disk = _read_pulse_disk(key)
            if disk is not None:
                hub.pulse_series[key] = disk
                record = disk
        if record is not None:
            series_by_id[spec["row_id"]] = record["series"]
    if now is None:
        score_boards(items, series_by_id, kind=kind)
    else:
        trade_date, cutoff, phase = session_asof(now=now)
        score_boards(items, series_by_id, kind=kind, trade_date=trade_date, cutoff=cutoff, phase=phase)

    by_id = {str(row.get("id") or ""): row for row in items}
    for spec in specs:
        row = by_id.get(spec["row_id"])
        if row is None:
            continue
        key = spec["key"]
        series = series_by_id.get(spec["row_id"])
        if series is not None:
            row_date, row_cutoff, row_phase = series_asof(series, now)
        else:
            row_date, row_cutoff, row_phase = session_asof(now=now)

        if row.get("amt_ratio") is not None:
            hub.pulse_last_ratio[key] = (row_date, float(row["amt_ratio"]), str(row.get("amt_ratio_at") or ""))
            continue

        # 兜底 1：实时成交额（申万一级新浪全量 / 概念 realhead）对齐前 5 日同分钟或日内进度占比，或收盘切档实时全天。
        fb_ratio, fb_clock = fallback_amount_ratio(
            series,
            live_amount=row.get("amount"),
            trade_date=row_date,
            cutoff=row_cutoff,
            phase=row_phase,
        )
        is_prev_close = bool(fb_clock and fb_clock.startswith("前收"))
        if fb_ratio is not None and not is_prev_close:
            row["amt_ratio"] = fb_ratio
            row["amt_ratio_at"] = fb_clock
            saved = hub.pulse_last_ratio.get(key)
            if saved is None or saved[0] != row_date:
                hub.pulse_last_ratio[key] = (row_date, float(fb_ratio), str(fb_clock or ""))
            continue

        # 兜底 2：同交易日粘性保持（如 14:55 已有精确值，15:00 切收盘拉日线期间不闪回空白）。
        saved = hub.pulse_last_ratio.get(key)
        if saved is not None and saved[0] == row_date:
            row["amt_ratio"] = saved[1]
            prev_clock = saved[2]
            row["amt_ratio_at"] = prev_clock if prev_clock.startswith("沿用 ") else (f"沿用 {prev_clock}" if prev_clock else "沿用")
            continue

        # 兜底 3：极早盘或上游分钟线暂缺且无当日实时额时，展示最近已完成交易日收盘 5 日额比（标注「前收 MM-DD」）。
        if fb_ratio is not None:
            row["amt_ratio"] = fb_ratio
            row["amt_ratio_at"] = fb_clock
        elif saved is not None:
            row["amt_ratio"] = saved[1]
            prev_clock = saved[2]
            row["amt_ratio_at"] = prev_clock if prev_clock.startswith("沿用 ") else (f"沿用 {prev_clock}" if prev_clock else "沿用")


def _attach_board_pulse(hub: Hub, data: dict, kind: str, parent: str | None) -> None:
    """把已缓存的 5 日额比算进板块行。单行有数就立刻展示，不再等整批齐了才放行。"""
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return
    if parent or kind not in {"industry", "concept"} or not PULSE_AUTO:
        _blank_pulse_rows(items)
        data["pulse_ready"] = True
        return
    specs = _pulse_specs(kind, items)
    if not specs:
        _blank_pulse_rows(items)
        data["pulse_ready"] = True
        return
    fetch_specs = _pulse_fetch_specs(kind, specs)
    info = session_info()
    task = hub.pulse_tasks.get(kind)
    running = task is not None and not task.done()
    # 5 日额比按单板块独立计算：已缓存的板块立刻显示，不因其他板块未齐而整表留空。
    _apply_pulse(kind, items, specs, hub)
    data["pulse_ready"] = not running and _pulse_ready(hub, fetch_specs)
    if not running and (not data["pulse_ready"] or _pulse_stale(hub, fetch_specs, info)):
        _kick_pulse(hub, kind, fetch_specs)


def _kick_pulse(hub: Hub, kind: str, specs: list[dict]) -> None:
    task = hub.pulse_tasks.get(kind)
    if task is not None and not task.done():
        return
    task = asyncio.create_task(_refresh_pulse(hub, kind, specs), name=f"pulse-{kind}")
    task.add_done_callback(_consume_task_error)
    hub.pulse_tasks[kind] = task


def _line_has_bars(text: str) -> bool:
    if "quotebridge" not in text or "{" not in text:
        return False
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return False
    try:
        payload = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return False
    data = payload.get("data") if isinstance(payload, dict) else None
    return isinstance(data, str) and bool(data.strip())


async def _ths_line(hub: Hub, market: str, code: str, period: str, tail: str) -> str:
    url = f"https://d.10jqka.com.cn/v6/line/{market}_{code}/{period}/{tail}.js"
    last: Exception | None = None
    for attempt in range(3):
        try:
            text = await _request(hub, url, None, 10, "同花顺")
        except UpstreamError as exc:
            last = exc
            await asyncio.sleep(0.5 * (attempt + 1))
            continue
        # 同花顺偶发返回空 data。空结果不能当成没有历史。
        if _line_has_bars(text):
            return text
        last = UpstreamError("同花顺", "指数线没有返回")
        await asyncio.sleep(0.5 * (attempt + 1))
    raise last or UpstreamError("同花顺", "指数线没有返回")


def _time_has_bars(text: str) -> bool:
    if "quotebridge" not in text or "{" not in text:
        return False
    date, bars = parse_time_minutes(text)
    return bool(date and bars)


async def _ths_time(
    hub: Hub,
    market: str,
    code: str,
    min_hhmm: str = "",
    *,
    expected_date: str = "",
) -> str:
    url = f"https://d.10jqka.com.cn/v6/time/{market}_{code}/last.js"
    last: Exception | None = None
    best = ""
    best_stamp = ("", "")
    for attempt in range(3):
        try:
            text = await _request(hub, url, None, 10, "同花顺")
        except UpstreamError as exc:
            last = exc
            await asyncio.sleep(0.5 * (attempt + 1))
            continue
        # 分时也会偶发空包、502 或命中旧 CDN 节点（返回昨天的 15:00）。按 (date, hhmm) 择优，绝不让昨天覆盖今天。
        if _time_has_bars(text):
            got_date, bars = parse_time_minutes(text)
            last_hhmm = bars[-1].hhmm if bars else ""
            stamp = (got_date, last_hhmm)
            if stamp >= best_stamp:
                best = text
                best_stamp = stamp
            date_ok = not expected_date or got_date >= expected_date
            hhmm_ok = not min_hhmm or last_hhmm >= min_hhmm
            if date_ok and hhmm_ok:
                return text
            last = UpstreamError("同花顺", "分时停在旧日期或未到截止时刻")
        else:
            last = UpstreamError("同花顺", "分时没有返回")
        await asyncio.sleep(0.5 * (attempt + 1))
    if best:
        return best
    raise last or UpstreamError("同花顺", "分时没有返回")


async def _fetch_pulse_series(hub: Hub, spec: dict, record: dict | None, minute_ttl: float, daily_ttl: float, quote_ttl: float) -> dict:
    now = time.time()
    daily = record["series"].daily if record else []
    minutes = record["series"].minutes if record else []
    daily_at = float(record["daily_at"]) if record else 0.0
    minute_at = float(record["minute_at"]) if record else 0.0
    quote_at = float(record.get("quote_at") or 0) if record else 0.0
    quote_date = record["series"].quote_date if record else ""
    quote_close = record["series"].quote_close if record else None
    quote_pct = record["series"].quote_pct if record else None
    quote_amount = record["series"].quote_amount if record else None
    session_date = record["series"].session_date if record else ""
    name = record["series"].name if record else ""
    last_daily = daily[-1].date if daily else ""
    trade_date, cutoff, phase = session_asof(quote_date, session_date=session_date, last_daily_date=last_daily)

    # 1. 日线：缺失前 5 日历史时盘中也一次性补齐（12KB 落盘缓存 6 小时），既支撑盘中 502 兜底，也消除 15:00 切收盘断档。
    daily_error: Exception | None = None
    need_daily = (
        len(daily) < 6
        or (
            cutoff == CLOSE_HHMM
            and (now - daily_at >= daily_ttl or last_daily < trade_date)
        )
    )
    if need_daily:
        try:
            fetched = []
            got = ""
            try:
                text = await _ths_line(hub, spec["market"], spec["code"], DAILY_PERIOD, "last")
                got = line_name(text)
                if got and spec["name"] and got != spec["name"]:
                    raise UpstreamError("同花顺", f"{spec['code']} 指数名对不上")
                fetched = parse_daily(text)
            except Exception:
                fetched = []
            if len(fetched) < 6:
                year = int(session_info()["now"][:4])
                try:
                    text = await _ths_line(hub, spec["market"], spec["code"], DAILY_PERIOD, str(year))
                    got = line_name(text) or got
                    if got and spec["name"] and got != spec["name"]:
                        raise UpstreamError("同花顺", f"{spec['code']} 指数名对不上")
                    fetched = merge_daily(fetched, parse_daily(text))
                except Exception:
                    pass
                if len(fetched) < 6:
                    try:
                        prev = await _ths_line(hub, spec["market"], spec["code"], DAILY_PERIOD, str(year - 1))
                        fetched = merge_daily(parse_daily(prev), fetched)
                    except Exception:
                        pass
            if len(fetched) < 6:
                raise UpstreamError("同花顺", f"{spec['code']} 日线不够")
            daily = fetched
            daily_at = now
            last_daily = daily[-1].date
            if got:
                name = got
            trade_date, cutoff, phase = session_asof(quote_date, session_date=session_date, last_daily_date=last_daily)
        except Exception as exc:
            daily_error = exc

    # 概念榜刷新已顺带拉过 v2/realhead；收盘后若已拿到 15:00 全天成交额，直接复用，避开 02/last.js 当日半截日线。
    if cutoff == CLOSE_HHMM and spec["market"] == CONCEPT_MARKET:
        hit = hub.ths_plate_quotes.get(spec["code"])
        if hit:
            hit_q = hit[1]
            hit_amt = hit_q.get("amount")
            hit_date = str(hit_q.get("session_date") or "")
            hit_hhmm = str(hit_q.get("session_hhmm") or "")
            if hit_amt and hit_amt > 0 and hit_date == trade_date and hit_hhmm >= CLOSE_HHMM:
                quote_amount = float(hit_amt)
                quote_date = hit_date
                if hit_date >= session_date:
                    session_date = hit_date
                quote_at = now

    def _build() -> Series:
        return Series(
            code=spec["code"],
            name=name or spec["name"],
            daily=daily,
            minutes=minutes,
            quote_date=quote_date,
            quote_close=quote_close,
            quote_pct=quote_pct,
            quote_amount=quote_amount,
            session_date=session_date,
        )

    # 2. 收盘/盘前/休市口径：02/last.js 已覆盖最新交易日时直接算收盘 5 日额比，无需再拉分钟线和 realhead。
    if cutoff == CLOSE_HHMM:
        candidate = _build()
        if close_amount_ratio(candidate, trade_date=trade_date) is None and (not quote_date or now - quote_at >= quote_ttl or quote_amount is None):
            try:
                text = await _request(
                    hub,
                    f"https://d.10jqka.com.cn/v6/realhead/{spec['market']}_{spec['code']}/last.js",
                    None,
                    8,
                    "同花顺",
                )
                got_date, got_close, got_pct = parse_realhead_quote(text)
                got_amount = parse_realhead_amount(text)
                got_session = parse_realhead_session_date(text)
                if got_date:
                    quote_date = got_date
                    quote_close = got_close
                    quote_pct = got_pct
                    if got_amount is not None:
                        quote_amount = got_amount
                    if got_session and got_session >= session_date:
                        session_date = got_session
                    quote_at = now
            except Exception:
                pass
        series = _build()
        if len(daily) < 6 and len(minutes) < 240:
            raise daily_error or UpstreamError("同花顺", f"{spec['code']} 日线不够")
        return {"series": series, "daily_at": daily_at, "minute_at": minute_at, "quote_at": quote_at}

    # 3. 盘中/午休口径：前 5 日历史分钟线只需拉一次 last1600，后续只刷新轻量 5KB 当日分时 time/last.js。
    minute_error: Exception | None = None
    cached_minutes = list(minutes)
    candidate = _build()
    need_history = not has_prior_minute_window(candidate, trade_date)
    fetched_minutes = []
    if need_history:
        try:
            text = await _ths_line(hub, spec["market"], spec["code"], MINUTE_PERIOD, MINUTE_TAIL)
            got = line_name(text)
            if got and spec["name"] and got != spec["name"]:
                raise UpstreamError("同花顺", f"{spec['code']} 指数名对不上")
            fetched_minutes = parse_minutes(text)
            if len(fetched_minutes) < 240:
                raise UpstreamError("同花顺", f"{spec['code']} 分钟线不够")
            if got:
                name = got
        except Exception as exc:
            minute_error = exc
            fetched_minutes = []

    base_minutes = prefer_today_minutes(fetched_minutes or cached_minutes, cached_minutes, trade_date)
    if base_minutes:
        minutes = base_minutes

    candidate = _build()
    need_today = (
        not minutes
        or now - minute_at >= minute_ttl
        or (cutoff and not minutes_cover_asof(candidate, trade_date, cutoff, phase))
    )
    if need_today:
        today_bars = []
        time_date = ""
        try:
            need_hhmm = CLOSE_HHMM if cutoff == CLOSE_HHMM else ""
            time_text = await _ths_time(hub, spec["market"], spec["code"], need_hhmm, expected_date=trade_date)
            time_date, today_bars = parse_time_minutes(time_text)
            if time_date and time_date >= session_date:
                session_date = time_date
                trade_date, cutoff, phase = session_asof(quote_date, session_date=session_date, last_daily_date=last_daily)
        except Exception as exc:
            if minute_error is None:
                minute_error = exc
        merge_date = today_bars[0].date if (today_bars and today_bars[0].date) else trade_date
        merged = prefer_today_minutes(minutes, today_bars, merge_date)
        # 一次空响应不丢掉已经对齐当前时刻的分钟线。
        if cached_minutes:
            cached_series = Series(spec["code"], name or spec["name"], daily, cached_minutes, quote_date, quote_close, quote_pct, quote_amount, session_date)
            merged_series = Series(spec["code"], name or spec["name"], daily, merged, quote_date, quote_close, quote_pct, quote_amount, session_date)
            if cutoff and minutes_cover_asof(cached_series, trade_date, cutoff, phase) and not minutes_cover_asof(merged_series, trade_date, cutoff, phase):
                merged = cached_minutes
        if merged:
            minutes = merged
        # 工作日休市探测：若开盘后分时仍停在前一交易日，补一次 realhead 核对是否休市，以便切回收盘口径。
        clock_date = session_info()["now"][:10].replace("-", "")
        if time_date and time_date < clock_date and cutoff >= "0940" and quote_date != clock_date:
            try:
                text = await _request(
                    hub,
                    f"https://d.10jqka.com.cn/v6/realhead/{spec['market']}_{spec['code']}/last.js",
                    None,
                    8,
                    "同花顺",
                )
                got_date, got_close, got_pct = parse_realhead_quote(text)
                got_amount = parse_realhead_amount(text)
                got_session = parse_realhead_session_date(text)
                if got_date:
                    quote_date = got_date
                    quote_close = got_close
                    quote_pct = got_pct
                    if got_amount is not None:
                        quote_amount = got_amount
                    if got_session and got_session >= session_date:
                        session_date = got_session
                    quote_at = now
            except Exception:
                pass

    if len(daily) < 6 and len(minutes) < 240:
        raise minute_error or daily_error or UpstreamError("同花顺", f"{spec['code']} 日线和分钟线都没有")

    series = _build()
    trade_date, cutoff, phase = series_asof(series)
    if len(daily) < 6:
        daily_at = 0.0
    if cutoff and minutes_cover_asof(series, trade_date, cutoff, phase):
        minute_at = now
    else:
        minute_at = 0.0
    if not quote_date:
        quote_at = 0.0
    return {"series": series, "daily_at": daily_at, "minute_at": minute_at, "quote_at": quote_at}


async def _refresh_pulse(hub: Hub, kind: str, specs: list[dict]) -> None:
    info = session_info()
    minute_ttl, daily_ttl = _pulse_ttls(info)
    quote_ttl = _pulse_quote_ttl(info)
    # 行业(31个)与概念(60个)各自限流 2 并发，总并发 ≤ 4 既防 502 又避免默认申万一级被概念队列饿死
    semaphore = asyncio.Semaphore(PULSE_CONCURRENCY)

    async def one(spec: dict) -> None:
        key = spec["key"]
        async with semaphore:
            record = hub.pulse_series.get(key)
            if record is None:
                disk = _read_pulse_disk(key)
                if disk is not None:
                    hub.pulse_series[key] = disk
                    record = disk
            now = time.time()
            if _pulse_record_fresh(record, info, now):
                hub.pulse_miss.pop(key, None)
                return
            try:
                updated = await _fetch_pulse_series(hub, spec, record, minute_ttl, daily_ttl, quote_ttl)
            except Exception:
                hub.pulse_miss[key] = time.monotonic()
                return
            hub.pulse_series[key] = updated
            if _series_amt_ready(updated["series"]):
                hub.pulse_miss.pop(key, None)
            else:
                hub.pulse_miss[key] = time.monotonic()
            _write_pulse_disk(key, updated)

    pending = list(specs)
    for attempt in range(2):
        await asyncio.gather(*(one(spec) for spec in pending), return_exceptions=True)
        pending = [
            spec for spec in pending
            if spec["key"] not in hub.pulse_series
            or not _series_amt_ready(hub.pulse_series[spec["key"]]["series"])
        ]
        if not pending or attempt == 1:
            break
        await asyncio.sleep(3)
    current = hub.pulse_tasks.get(kind)
    if current is asyncio.current_task():
        hub.pulse_tasks.pop(kind, None)


async def get_boards(hub: Hub, kind: str, parent: str | None = None) -> tuple[dict, bool]:
    info = session_info()
    if kind not in {"industry", "concept"}:
        raise UpstreamError("参数", "板块类型只能是行业或概念")
    if parent and kind != "industry":
        raise UpstreamError("参数", "只有申万一级可以展开二级")
    if parent and not re.fullmatch(r"sw1_\d{6}", parent):
        raise UpstreamError("参数", "申万一级编号不正确")

    async def factory():
        if kind == "concept":
            return await _concept_board_payload(hub, info)
        if parent:
            rows = await _shenwan_level2_rows(hub, parent)
            source = SHENWAN_LEVEL2_SOURCE
        else:
            rows = await _shenwan_industry_rows(hub)
            source = SHENWAN_LEVEL1_SOURCE
        return _pack_boards(hub, kind, source, rows, info["active"])

    if kind == "industry":
        ttl = 90 if info["active"] else 300
        stale = 1800
    else:
        ttl = 90 if info["active"] else 300
        # 概念榜刷新要打两百多次上游。过期后先回上次的榜，不要让打开概念的请求卡住。
        stale = CONCEPT_BOARD_STALE
        _seed_concept_board(hub)
    cache_key = f"boards-sw2-{parent}" if parent else f"boards-{kind}"
    data, stale_flag = await hub.store.fetch(cache_key, ttl, factory, stale=stale, fail_cooldown=20, prefer_stale=True)
    _attach_board_pulse(hub, data, kind, parent)
    return data, stale_flag


async def _sina_page(hub: Hub, node: str, page: int, num: int, sort: str):
    payload = await _json(
        hub,
        "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData",
        {"page": page, "num": num, "sort": sort, "asc": 0, "node": node, "symbol": ""},
        8,
        "新浪行情",
    )
    if payload is None:
        return []
    if isinstance(payload, dict) and payload.get("__ERROR"):
        raise UpstreamError("新浪行情", payload.get("__ERRORMSG") or "板块成分查询失败")
    if not isinstance(payload, list):
        raise UpstreamError("新浪行情", "成分股格式异常")
    return payload


async def _sina_node_count(hub: Hub, node: str) -> int | None:
    try:
        payload = await _json(
            hub,
            "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeStockCount",
            {"node": node},
            8,
            "新浪行情",
        )
    except (UpstreamError, ValueError, TypeError):
        return None
    if isinstance(payload, bool):
        return None
    if isinstance(payload, int):
        return payload if payload >= 0 else None
    if isinstance(payload, float) and payload.is_integer():
        return int(payload)
    if isinstance(payload, str) and payload.strip().isdigit():
        return int(payload.strip())
    return None


async def _sina_stocks(hub: Hub, node: str, pages: int, num: int, sort: str) -> tuple[list[dict], bool]:
    """先拉第 1 页，若还有下一页则并行拉剩余页，缩短串行等待。"""
    first = await _sina_page(hub, node, 1, num, sort)
    payloads: list[list] = [first]
    if len(first) >= num and pages > 1:
        rest = await asyncio.gather(
            *[_sina_page(hub, node, page, num, sort) for page in range(2, pages + 1)],
            return_exceptions=True,
        )
        for item in rest:
            if isinstance(item, UpstreamError):
                raise item
            if isinstance(item, Exception):
                raise UpstreamError("新浪行情", "板块成分查询失败") from item
            if not isinstance(item, list):
                raise UpstreamError("新浪行情", "成分股格式异常")
            payloads.append(item)

    rows: list[dict] = []
    seen: set[str] = set()
    truncated = False
    for page_index, payload in enumerate(payloads, start=1):
        if not payload:
            break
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
        if page_index == pages and len(payload) >= num:
            truncated = True
    return rows, truncated


def _parse_sina_page_rows(payload: list, seen: set[str], rows: list[dict]) -> int:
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
    return fresh


async def _sina_market_stocks(hub: Hub, node: str) -> tuple[list[dict], bool]:
    """按代码翻完该市场节点的全部页。新浪单页最多 100 条，不能再按涨幅截前 100。"""
    num = SINA_PAGE_SIZE
    sort = "symbol"
    count = await _sina_node_count(hub, node)
    semaphore = asyncio.Semaphore(SINA_PAGE_CONCURRENCY)

    async def fetch_page(page: int) -> list:
        async with semaphore:
            last_error: Exception | None = None
            for _attempt in range(2):
                try:
                    payload = await _sina_page(hub, node, page, num, sort)
                    if not isinstance(payload, list):
                        raise UpstreamError("新浪行情", "成分股格式异常")
                    return payload
                except UpstreamError as exc:
                    last_error = exc
            raise last_error or UpstreamError("新浪行情", "全市场行情查询失败")

    rows: list[dict] = []
    seen: set[str] = set()
    truncated = False
    if count and count > 0:
        pages = max(1, (count + num - 1) // num)
        payloads = await asyncio.gather(*[fetch_page(page) for page in range(1, pages + 1)])
        for payload in payloads:
            if payload:
                _parse_sina_page_rows(payload, seen, rows)
        last = payloads[-1] if payloads else []
        next_page = pages + 1
        while last and len(last) >= num and next_page <= 80:
            last = await fetch_page(next_page)
            if last:
                _parse_sina_page_rows(last, seen, rows)
            next_page += 1
        if len(rows) < count or (last and len(last) >= num):
            truncated = True
        return rows, truncated

    page = 1
    while page <= 80:
        batch = list(range(page, min(page + SINA_PAGE_CONCURRENCY, 81)))
        payloads = await asyncio.gather(*[fetch_page(item) for item in batch])
        stop = False
        for payload in payloads:
            if not payload:
                stop = True
                break
            fresh = _parse_sina_page_rows(payload, seen, rows)
            if fresh == 0 or len(payload) < num:
                stop = True
                break
        if stop:
            break
        page += len(batch)
    else:
        truncated = True
    return rows, truncated


async def _market_base_rows(hub: Hub, node: str) -> tuple[list[dict], bool]:
    info = session_info()
    ttl = MARKET_SINA_TTL_ACTIVE if info["active"] else MARKET_SINA_TTL_IDLE
    cached = hub.market_members.get(node)
    if cached and time.monotonic() - cached[0] < ttl:
        return [dict(row) for row in cached[1]], cached[2]
    rows, truncated = await _sina_market_stocks(hub, node)
    if not rows:
        raise UpstreamError("新浪行情", "全市场名单是空的")
    hub.market_members[node] = (time.monotonic(), rows, truncated)
    return [dict(row) for row in rows], truncated


async def _enrich_tencent(hub: Hub, rows: list[dict]) -> None:
    symbols = [tencent_symbol(row["code"]) for row in rows]
    if not symbols:
        return
    chunks = [symbols[offset:offset + 40] for offset in range(0, len(symbols), 40)]
    semaphore = asyncio.Semaphore(TENCENT_QUOTE_CONCURRENCY)

    async def one(chunk: list[str]) -> list[dict]:
        async with semaphore:
            text = await _request(hub, "https://qt.gtimg.cn/q=" + ",".join(chunk), None, 8, "腾讯行情", "gbk")
            return parse_tencent_quotes(text)

    results = await asyncio.gather(*[one(chunk) for chunk in chunks], return_exceptions=True)
    found: dict[str, dict] = {}
    for result in results:
        if isinstance(result, Exception):
            continue
        for quote in result:
            found[quote["code"]] = quote
    for row in rows:
        quote = found.get(row["code"])
        if not quote:
            continue
        # 成分缓存会把第一次补上的价格留住。每次都用腾讯现价覆盖，涨速才不会冻成 0。
        if quote.get("price") is not None:
            row["price"] = quote["price"]
            if quote.get("pct") is not None:
                row["pct"] = quote["pct"]
            if quote.get("change") is not None:
                row["change"] = quote["change"]
        for key in (
            "open",
            "high",
            "low",
            "prev_close",
            "amount",
            "turnover",
            "float_mv",
            "total_mv",
            "amplitude",
            "volume_ratio",
        ):
            if row.get(key) is None and quote.get(key) is not None:
                row[key] = quote[key]
        price = row.get("price")
        opened = row.get("open")
        if price is not None and opened:
            row["vs_open"] = (price / opened - 1) * 100


def _sort_rows_by_pct(rows: list[dict]) -> None:
    rows.sort(key=lambda item: (item.get("pct") is None, -(item["pct"] if isinstance(item.get("pct"), (int, float)) else 0)))


def _code_to_sw1(hub: Hub) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for node_id, cached in hub.sw_members.items():
        if not str(node_id).startswith("sw1_"):
            continue
        for stock in cached[1]:
            code = stock.get("code")
            if code and code not in mapping:
                mapping[code] = str(node_id)
    return mapping


async def _watch_adapt_contexts(hub: Hub, codes: list[str], preferred_node: str | None) -> dict[str, dict]:
    """自选逐只对齐板块成分：优先用当前选中板块，其余回退申万一级。"""
    contexts: dict[str, dict] = {}
    preferred_members: set[str] | None = None
    preferred_meta: dict = {}
    if preferred_node:
        try:
            preferred_node = clean_node(preferred_node)
            kind = node_kind(preferred_node)
            if kind == "industry" and preferred_node.startswith("sw2_"):
                family = shenwan_family(preferred_node)
                if family:
                    await get_boards(hub, "industry", parent=f"sw1_{family}000")
            elif kind == "industry":
                await get_boards(hub, "industry")
            elif kind == "concept":
                await get_boards(hub, "concept")
            preferred_members = await _board_member_codes(hub, preferred_node)
            preferred_meta = dict(hub.board_meta.get(preferred_node) or {})
            if preferred_meta.get("pct") is None and preferred_members:
                cached = hub.sw_members.get(preferred_node)
                members = cached[1] if cached else []
                pcts = [row["pct"] for row in members if row.get("pct") is not None]
                if pcts:
                    preferred_meta["pct"] = sum(pcts) / len(pcts)
                    preferred_meta.setdefault("note", "成分涨幅简单平均")
                if not preferred_meta.get("leader_code") and members:
                    leader_row = max(
                        members,
                        key=lambda item: item["pct"] if item.get("pct") is not None else -999,
                    )
                    if leader_row.get("pct") is not None:
                        preferred_meta["leader_code"] = leader_row.get("code")
            preferred_meta.setdefault("name", preferred_node)
            preferred_meta.setdefault("note", "当前所选板块")
        except (UpstreamError, ValueError):
            preferred_node = None
            preferred_members = None
            preferred_meta = {}

    try:
        await get_boards(hub, "industry")
    except UpstreamError:
        pass
    sw1_map = _code_to_sw1(hub)

    for code in codes:
        if preferred_node and preferred_members is not None and code in preferred_members:
            contexts[code] = {
                "industry_pct": preferred_meta.get("pct"),
                "industry_note": preferred_meta.get("note") or preferred_meta.get("name") or "当前所选板块",
                "leader_code": preferred_meta.get("leader_code") or None,
                "board_id": preferred_node,
                "board_name": preferred_meta.get("name") or preferred_node,
            }
            continue
        sw1 = sw1_map.get(code)
        if not sw1:
            continue
        meta = hub.board_meta.get(sw1) or {}
        contexts[code] = {
            "industry_pct": meta.get("pct"),
            "industry_note": meta.get("note") or meta.get("name") or "申万一级",
            "leader_code": meta.get("leader_code") or None,
            "board_id": sw1,
            "board_name": meta.get("name") or sw1,
        }
    return contexts


def _score_rows(
    hub: Hub,
    rows: list[dict],
    pools: dict | None,
    industry_pct,
    industry_note: str | None,
    leader_code: str | None,
    board_id: str | None,
    contexts: dict[str, dict] | None = None,
) -> None:
    info = session_info()
    active = info["active"]
    zt = {row["code"]: row for row in (pools or {}).get("zt", {}).get("rows", [])}
    zb = {row["code"]: row for row in (pools or {}).get("zb", {}).get("rows", [])}
    dt = {row["code"] for row in (pools or {}).get("dt", {}).get("rows", [])}
    pools_ok = pools is not None
    if board_id and industry_pct is not None and not contexts:
        hub.tape.record_board(board_id, industry_pct, active)
    default_speed = hub.tape.board_speed(board_id, active) if board_id and not contexts else None
    for row in rows:
        hub.tape.record_stock(row["code"], row["name"], row.get("price"), row.get("pct"), row.get("amount"), row.get("volume_ratio"), active)
        speed = hub.tape.stock_speed(row["code"], active)
        row["speed"] = speed
        ctx = (contexts or {}).get(row["code"]) if contexts else None
        row_pct = ctx.get("industry_pct") if ctx else industry_pct
        row_note = ctx.get("industry_note") if ctx else industry_note
        row_leader = ctx.get("leader_code") if ctx else leader_code
        row_board = ctx.get("board_id") if ctx else board_id
        if ctx and row_board and row_pct is not None:
            hub.tape.record_board(row_board, row_pct, active)
        row_speed = hub.tape.board_speed(row_board, active) if row_board else default_speed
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
        if pools_ok:
            if zt_row is not None and (zt_row.get("broken") or 0) > 0:
                row["limit_tag"] = "回封"
            elif zt_row is not None:
                row["limit_tag"] = "涨停"
            elif zb_row is not None:
                row["limit_tag"] = "炸板"
            else:
                row["limit_tag"] = None
        else:
            row["limit_tag"] = None
        is_leader = (row["code"] == row_leader) if row_leader else None
        row["adapt"] = compute_adapt(AdaptInput(
            name=row.get("name"),
            code=row.get("code"),
            pct=row.get("pct"),
            industry_pct=row_pct,
            speed=speed,
            industry_speed=row_speed,
            turnover=row.get("turnover"),
            volume_ratio=row.get("volume_ratio"),
            amount=row.get("amount"),
            amplitude=row.get("amplitude"),
            high=row.get("high"),
            low=row.get("low"),
            price=row.get("price"),
            prev_close=row.get("prev_close"),
            consecutive_boards=consecutive,
            is_leader=is_leader,
            seal_amount=seal if at_limit else None,
            float_mv=row.get("float_mv"),
            at_limit_up=at_limit,
            broken_times=broken,
            industry_note=row_note,
        ))
        row["score"] = row["adapt"]["score"]
        row["in_limit_down"] = row["code"] in dt if pools_ok else False
        row["compare_pct"] = row_pct
        row["compare_board"] = (ctx or {}).get("board_name") if ctx else None
        row["compare_leader"] = is_leader
    if len(rows) > 1:
        ranked = sorted((item for item in rows if item.get("amount") is not None), key=lambda item: item["amount"], reverse=True)
        for index, item in enumerate(ranked, start=1):
            item["amount_rank"] = index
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


async def get_stock_list(
    hub: Hub,
    *,
    node: str | None,
    codes: list[str] | None,
    scope: str,
    rebuild: bool = False,
) -> tuple[dict, bool]:
    info = session_info()
    if scope == "codes":
        preferred = clean_node(node) if node else ""
        node = preferred or None
        key = f"codes:{preferred}:" + ",".join(codes or [])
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
            board_name = "自选"
            industry_pct = None
            industry_note = None
            leader = None
            contexts = await _watch_adapt_contexts(hub, [row["code"] for row in rows], node)
            compared = sum(1 for code in contexts if contexts[code].get("industry_pct") is not None)
            if node and compared:
                slice_note = (
                    f"自选适配度已按当前板块「{(hub.board_meta.get(node) or {}).get('name') or node}」对齐成分股算法；"
                    f"不在该板块里的股票回退申万一级。成交额序只在自选内排名。"
                )
            elif compared:
                slice_note = "自选适配度按各股所属申万一级对齐成分股算法。成交额序只在自选内排名。"
            else:
                slice_note = "暂时对不上板块均涨幅，自选适配度只按个股可得字段计算。成交额序只在自选内排名。"
        else:
            contexts = None
            if scope == "board" and node:
                if str(node).startswith("sw2_"):
                    family = shenwan_family(node)
                    if family:
                        await get_boards(hub, "industry", parent=f"sw1_{family}000")
                elif str(node).startswith("sw"):
                    await get_boards(hub, "industry")
                elif str(node).startswith("ths_"):
                    await _ensure_concept_meta(hub, node)
                elif str(node).startswith("cls"):
                    from app.plate_fund import ensure_cls_board_meta

                    await ensure_cls_board_meta(hub, str(node))
            if scope == "market":
                rows, truncated = await _market_base_rows(hub, str(node))
            else:
                if str(node).startswith("sw"):
                    pages = 8
                else:
                    pages = 4
                num = 100
                sort = "symbol" if str(node).startswith(("sw", "ths_", "gn_", "chgn_")) else "changepercent"
                cached = hub.sw_members.get(node or "")
                if cached and time.monotonic() - cached[0] < 150:
                    rows, truncated = cached[1], cached[2]
                elif str(node).startswith("ths_"):
                    cid = str(node).split("_", 1)[1]
                    rows, truncated = await _ths_concept_members(hub, cid)
                elif str(node).startswith("cls"):
                    from app.plate_fund import fetch_cls_plate_members

                    rows, truncated = await fetch_cls_plate_members(hub, str(node))
                    hub.sw_members[node] = (time.monotonic(), rows, truncated)
                else:
                    rows, truncated = await _sina_stocks(hub, node, pages, num, sort)
                    if str(node).startswith("sw"):
                        hub.sw_members[node] = (time.monotonic(), rows, truncated)
            # 缓存里只留成分或新浪底稿。补行情和打分改副本，避免把旧价格写回缓存。
            rows = [dict(row) for row in rows]
            try:
                await _enrich_tencent(hub, rows)
            except UpstreamError:
                pass
            if (
                (str(node or "").startswith("ths_") and hub.member_origin.get(str(node)) == "hithink")
                or str(node or "").startswith("cls")
            ):
                _sort_rows_by_pct(rows)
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
                board_name = (meta or {}).get("name") or MARKET_NODE_NAMES.get(str(node), str(node))
            if scope == "market":
                try:
                    contexts = await _watch_adapt_contexts(hub, [row["code"] for row in rows], None)
                except (UpstreamError, ValueError):
                    contexts = {}
                compared = sum(1 for code in contexts if contexts[code].get("industry_pct") is not None)
                if truncated:
                    slice_note = (
                        f"已取该市场 {len(rows)} 只，名单可能还不完整。"
                        "适配度按各股所属申万一级对齐成分股算法；对不上行业的股票相对强度不计。"
                        "成交额序按当前结果排名。量比来自腾讯行情。"
                    )
                elif compared:
                    slice_note = (
                        f"覆盖该市场全部 {len(rows)} 只。"
                        "适配度按各股所属申万一级对齐成分股算法；对不上行业的股票相对强度不计。"
                        "成交额序按当前结果排名。量比来自腾讯行情。"
                    )
                else:
                    slice_note = (
                        f"覆盖该市场全部 {len(rows)} 只。"
                        "暂时对不上申万一级均涨幅，适配度只按个股可得字段计算。"
                        "成交额序按当前结果排名。量比来自腾讯行情。"
                    )
            elif str(node).startswith("sw2_") and truncated:
                slice_note = "申万二级成分较多，这里最多展示前 800 只。量比来自腾讯行情。"
            elif str(node).startswith("sw2_"):
                slice_note = "成分股按申万二级节点拉取，量比来自腾讯行情。"
            elif str(node).startswith("sw") and truncated:
                slice_note = "申万成分较多，这里最多展示前 800 只。量比来自腾讯行情。"
            elif str(node).startswith("sw"):
                slice_note = "成分股按申万一级节点拉取，量比来自腾讯行情。"
            elif str(node).startswith("ths_") and hub.member_origin.get(str(node)) == "hithink":
                slice_note = "概念成分来自同花顺官方接口，按涨幅排序。量比、换手、成交额、流通市值来自腾讯行情。"
            elif str(node).startswith("ths_") and truncated:
                slice_note = "同花顺概念成分较多，这里最多展示前 80 只。量比、换手、成交额、流通市值来自腾讯行情。"
            elif str(node).startswith("ths_"):
                slice_note = "成分股按同花顺概念节点拉取，量比、换手、成交额、流通市值来自腾讯行情。"
            elif str(node).startswith("cls") and truncated:
                slice_note = "财联社该板块成分较多，这里按核心与涨幅取前 200 只。量比、换手、成交额、流通市值来自腾讯行情。"
            elif str(node).startswith("cls"):
                slice_note = "成分股来自财联社板块接口，量比、换手、成交额、流通市值来自腾讯行情。"
            elif truncated:
                slice_note = "成分较多，这里最多展示前 400 只。"
            else:
                slice_note = "成分股来自公开行情，量比来自腾讯行情。"
        pools = None
        try:
            pools = await get_pools(hub)
        except UpstreamError:
            pools = None
        _score_rows(
            hub,
            rows,
            pools,
            industry_pct,
            industry_note,
            leader,
            node if scope == "board" else None,
            contexts=contexts if scope in {"codes", "market"} else None,
        )
        summary = _summary(rows, pools)
        summary["vs_open"] = summary["vs_open"] if scope == "board" else None
        if scope == "codes":
            source_label = "腾讯行情"
        elif str(node or "").startswith("cls"):
            source_label = "财联社 + 腾讯行情"
        else:
            source_label = "新浪行情 + 腾讯行情"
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
            "source": source_label,
        }

    if scope == "market" and not rebuild:
        return await _serve_market_snapshot(hub, str(node))
    if scope == "market" and rebuild:
        return await factory(), False

    if scope == "board" and node:
        hub.warm_node = node
    return await hub.store.fetch(key, ttl, factory, stale=600, prefer_stale=True)


def _market_snapshot_stale(snap: dict, info: dict | None = None) -> bool:
    ttl = ttl_for("stocks", info or session_info())
    return (time.monotonic() - float(snap["built_at"])) > ttl


def _schedule_market_snapshot(hub: Hub, node: str) -> asyncio.Task:
    task = hub.market_snap_tasks.get(node)
    if task is not None and not task.done():
        return task
    task = asyncio.create_task(
        _build_market_snapshot(hub, node),
        name=f"market-snap-{node}",
    )
    hub.market_snap_tasks[node] = task
    return task


def _schedule_market_theme_fill(hub: Hub, codes: list[str]) -> None:
    """每轮只补一小批缺失题材，避免全市场快照被概念页拖住。"""
    now = time.monotonic()
    started = 0
    for code in codes:
        if started >= 24:
            break
        if not CODE_RE.fullmatch(code):
            continue
        cached = hub.theme_members.get(code)
        if cached and now - cached[0] < THEME_MEMBER_TTL:
            continue
        if hub.theme_fail_until.get(code, 0) > now:
            continue
        task = hub.theme_tasks.get(code)
        if task is None or task.done():
            hub.theme_tasks[code] = asyncio.create_task(_load_one_theme(hub, code), name=f"theme-{code}")
        started += 1


async def _refresh_market_snapshot(hub: Hub, node: str) -> dict:
    return await _schedule_market_snapshot(hub, node)


async def _build_market_snapshot(hub: Hub, node: str) -> dict:
    current = asyncio.current_task()
    try:
        data, _stale = await get_stock_list(hub, node=node, codes=None, scope="market", rebuild=True)
        # 快照重算只贴已经缓存的题材，避免每轮给五千只股票新建抓取任务。
        await attach_stock_themes(
            hub,
            data.get("items") or [],
            scope="market",
            node=data.get("node"),
            fetch_missing=False,
        )
        _schedule_market_theme_fill(hub, [str(row.get("code") or "") for row in data.get("items") or []])
        public_items = [stock_public(row, slim_adapt=True) for row in data.get("items") or []]
        public = {key: value for key, value in data.items() if key != "items"}
        public["items"] = public_items
        adapt_by_code = {
            str(row.get("code")): row.get("adapt")
            for row in data.get("items") or []
            if row.get("code")
        }
        snap = {
            "built_at": time.monotonic(),
            "data": data,
            "public": public,
            "adapt": adapt_by_code,
        }
        hub.market_snaps[node] = snap
        return snap
    finally:
        held = hub.market_snap_tasks.get(node)
        if held is current:
            hub.market_snap_tasks.pop(node, None)


async def _serve_market_snapshot(hub: Hub, node: str) -> tuple[dict, bool]:
    hub.market_snap_nodes.add(node)
    hub.market_snap_last_access[node] = time.monotonic()
    snap = hub.market_snaps.get(node)
    if snap:
        stale = _market_snapshot_stale(snap)
        if stale:
            _schedule_market_snapshot(hub, node)
        return snap["data"], stale
    snap = await _refresh_market_snapshot(hub, node)
    return snap["data"], False


async def get_market_public_list(hub: Hub, node: str | None) -> tuple[dict, bool]:
    """给页面用的全市场列表：读成品快照，适配度只保留分数本身。"""
    node = clean_node(node or "hs_a")
    hub.market_snap_nodes.add(node)
    hub.market_snap_last_access[node] = time.monotonic()
    snap = hub.market_snaps.get(node)
    if snap:
        stale = _market_snapshot_stale(snap)
        if stale:
            _schedule_market_snapshot(hub, node)
        return snap["public"], stale
    snap = await _refresh_market_snapshot(hub, node)
    return snap["public"], False


async def get_cached_adapt(
    hub: Hub,
    code: str,
    *,
    scope: str,
    node: str | None = None,
    codes: list[str] | None = None,
) -> dict:
    """返回与当前列表同一份适配度明细，避免列表里给每只股票带上拆解。"""
    code = norm_code(code)
    if not CODE_RE.fullmatch(code):
        raise UpstreamError("参数", "股票代码不合法")
    if scope == "market":
        node = clean_node(node or "hs_a")
        hub.market_snap_last_access[node] = time.monotonic()
        snap = hub.market_snaps.get(node)
        if snap is None:
            await get_stock_list(hub, node=node, codes=None, scope="market")
            snap = hub.market_snaps.get(node)
        adapt = (snap or {}).get("adapt", {}).get(code)
        if not adapt:
            raise UpstreamError("参数", "这只股票不在当前全市场结果里")
        return {"code": code, "scope": "market", "node": node, "adapt": adapt}

    data, _stale = await get_stock_list(
        hub,
        node=node,
        codes=codes,
        scope=scope,
    )
    for row in data.get("items") or []:
        if row.get("code") == code and row.get("adapt"):
            return {"code": code, "scope": scope, "node": data.get("node"), "adapt": row["adapt"]}
    raise UpstreamError("参数", "这只股票不在当前列表里")


async def market_snap_loop(hub: Hub) -> None:
    """按需在后台维持近期被浏览的「全市场」快照；无人看时自动停算并释放内存。"""
    while not hub._warm_stop.is_set():
        info = session_info()
        now = time.monotonic()
        started = now
        active_nodes = [
            node
            for node in list(hub.market_snap_nodes)
            if now - hub.market_snap_last_access.get(node, 0.0) <= MARKET_SNAP_ACTIVE_WINDOW
        ]
        # 回收长时间无人看的全市场大快照（5000+ 只股）
        evicted = False
        for node in list(hub.market_snaps):
            if now - hub.market_snap_last_access.get(node, 0.0) >= MARKET_SNAP_EVICT_AFTER:
                hub.market_snaps.pop(node, None)
                hub.market_snap_nodes.discard(node)
                evicted = True
        if evicted:
            gc.collect()

        if active_nodes:
            for node in active_nodes:
                if hub._warm_stop.is_set():
                    break
                snap = hub.market_snaps.get(node)
                if not info.get("active") and snap and not _market_snapshot_stale(snap, info):
                    continue
                try:
                    await _refresh_market_snapshot(hub, node)
                except Exception:
                    continue
            delay = float(ttl_for("stocks", info))
            elapsed = time.monotonic() - started
            wait_for = max(1.0, delay - elapsed) if info.get("active") else max(30.0, delay)
        else:
            wait_for = 30.0

        try:
            await asyncio.wait_for(hub._warm_stop.wait(), timeout=wait_for)
            break
        except asyncio.TimeoutError:
            continue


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


THS_LIMIT_UP_POOL_URL = "https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool"
THS_LIMIT_UP_FIELDS = "199112,10,9001,330323,330324,330325,9002,330329,133971,133970,1968584,3475914,9003,9004"


def _decorate_limit_row(row: dict, reason: str = "") -> dict:
    return {
        **row,
        "board_label": days_boards_text(row),
        "reason": reason,
    }


async def _official_limit_up_reasons(hub: Hub, trade_date: str) -> dict[str, str]:
    reasons: dict[str, str] = {}
    pages = 1
    page = 1
    while page <= pages:
        data = await hithink_get(
            hub.http,
            LIMIT_UP_POOL_PATH,
            limit_up_pool_params(trade_date, page, LIMIT_UP_PAGE_SIZE),
            timeout=6.0,
        )
        reasons.update(official_limit_up_reasons(data))
        if page == 1:
            pages = official_limit_up_pages(data)
        page += 1
        if page > LIMIT_UP_MAX_PAGES:
            break
    return reasons


async def _ths_limit_up_reasons(hub: Hub, trade_date: str) -> dict[str, str]:
    reasons: dict[str, str] = {}
    pages = 1
    page = 1
    date = str(trade_date or "").replace("-", "")
    while page <= pages and page <= LIMIT_UP_MAX_PAGES:
        payload = await _json(
            hub,
            THS_LIMIT_UP_POOL_URL,
            {
                "page": page,
                "limit": 100,
                "filter": "HS,GEM2STAR,ST,NEW",
                "date": date,
                "field": THS_LIMIT_UP_FIELDS,
                "order_field": "330324",
                "order_type": 0,
            },
            5,
            "同花顺涨停原因",
        )
        chunk, pages = parse_ths_limit_up_reasons(payload)
        reasons.update(chunk)
        page += 1
    return reasons


async def _limit_up_reason_map(hub: Hub, trade_date: str) -> tuple[dict[str, str], str]:
    """涨停原因优先同花顺官方接口。没密钥或官方失败时，再用同花顺公开涨停揭秘。都没有就留空。"""

    async def factory():
        if hithink_api_key():
            try:
                official = await _official_limit_up_reasons(hub, trade_date)
                if official:
                    return {"reasons": official, "source": "同花顺官方涨停原因"}
            except (UpstreamError, ValueError):
                pass
        public = await _ths_limit_up_reasons(hub, trade_date)
        if not public:
            raise UpstreamError("同花顺涨停原因", "涨停原因是空的")
        return {"reasons": public, "source": "同花顺涨停原因"}

    try:
        data, _stale = await hub.store.fetch(
            f"limit-up-reasons:{trade_date}",
            LIMIT_UP_TTL,
            factory,
            stale=LIMIT_UP_STALE,
            fail_cooldown=FAIL_COOLDOWN,
        )
    except (UpstreamError, ValueError):
        return {}, ""
    reasons = data.get("reasons") if isinstance(data, dict) else None
    source = str(data.get("source") or "") if isinstance(data, dict) else ""
    if not isinstance(reasons, dict):
        return {}, ""
    return reasons, source


async def _load_limit_themes(hub: Hub, codes: list[str]) -> tuple[dict[str, list[dict]], list[dict], bool]:
    """为涨跌停三池加载概念目录与个股同花顺 F10 概念，超时不阻塞主结果。"""
    unique = [code for code in dict.fromkeys(codes) if code]
    if not unique:
        return {}, [], False
    budget = _theme_fetch_budget(hub, unique)
    cat_task = asyncio.create_task(_concept_catalog(hub))
    mem_task = asyncio.create_task(_ensure_theme_membership(hub, unique, budget))
    try:
        catalog = await cat_task
    except Exception:
        catalog = []
    try:
        pending = await mem_task
    except Exception:
        pending = False
    snapshot = {
        code: list(entry[1])
        for code in unique
        if (entry := hub.theme_members.get(code)) is not None
    }
    return snapshot, catalog, bool(pending)


async def get_limits(hub: Hub) -> tuple[dict, bool]:
    info = session_info()

    async def factory():
        date_task = asyncio.create_task(_pool_date(hub))
        pools_task = asyncio.create_task(get_pools(hub))
        catalog_task = asyncio.create_task(_load_catalog(hub))
        trade_date = await date_task
        reasons_task = asyncio.create_task(_limit_up_reason_map(hub, trade_date))
        pools = await pools_task
        try:
            reasons, reason_source = await reasons_task
        except Exception:
            reasons, reason_source = {}, ""
        names: set[str] = set()
        sw2_to_sw1: dict[str, tuple[str, str]] = {}
        sw1_by_id: dict[str, str] = {}
        try:
            catalog = await catalog_task
            names = {
                str(row.get("name") or "")
                for row in catalog
                if str(row.get("id") or "").startswith("sw2_") and "申万二级" in str(row.get("path") or "")
            }
            sw2_to_sw1, sw1_by_id = build_sw2_to_sw1_map(catalog)
        except Exception:
            names = set()
            if not catalog_task.done():
                catalog_task.cancel()

        code_sw1 = _code_to_sw1(hub)

        def label_rows(rows: list[dict], with_reason: bool) -> list[dict]:
            labeled = []
            for row in rows:
                code = str(row.get("code") or "")
                raw = row.get("industry") or ""
                full = expand_truncated_sw2(raw, names) if names else raw
                parent = sw2_to_sw1.get(full) or sw2_to_sw1.get(raw)
                if parent:
                    sw1_id, sw1_name = parent
                else:
                    mapped_id = code_sw1.get(code) or ""
                    sw1_id = mapped_id
                    sw1_name = sw1_by_id.get(mapped_id) or (hub.board_meta.get(mapped_id) or {}).get("name") or full or "未分类"
                reason = reasons.get(code, "") if with_reason else ""
                labeled.append(_decorate_limit_row(
                    {
                        **row,
                        "industry": full or "未分类",
                        "industry_raw": raw,
                        "sw1_id": sw1_id,
                        "sw1_name": sw1_name or "未分类",
                    },
                    reason,
                ))
            return labeled

        zt_rows = label_rows(pools["zt"]["rows"], True)
        zb_rows = label_rows(pools["zb"]["rows"], False)
        dt_rows = label_rows(pools["dt"]["rows"], False)
        ladder = ladder_groups(zt_rows)
        note = "默认按题材共振分类（涨停池按同花顺涨停原因对齐核心概念聚簇，炸板/跌停按同花顺核心概念聚簇；独立个股收拢至「其他」），也可切换申万一级或按时间。"
        source = "东方财富涨停专题"
        if reason_source:
            source = f"{source} + {reason_source}"
        return {
            "quote_date": pools["zt"].get("quote_date"),
            "zt": zt_rows,
            "zb": zb_rows,
            "dt": dt_rows,
            "zt_total": pools["zt"].get("total"),
            "zb_total": pools["zb"].get("total"),
            "dt_total": pools["dt"].get("total"),
            "ladder": ladder,
            "source": source,
            "note": note,
        }

    base, stale = await hub.store.fetch("limits-view", ttl_for("heavy", info), factory, stale=900, prefer_stale=True)
    zt_base = base.get("zt") or []
    zb_base = base.get("zb") or []
    dt_base = base.get("dt") or []
    codes = [
        str(row.get("code") or "")
        for row in (*zt_base, *zb_base, *dt_base[:80])
        if row.get("code")
    ]
    theme_members, concept_catalog, themes_pending = await _load_limit_themes(hub, codes)
    zt_rows = cluster_limit_themes(zt_base, theme_members, concept_catalog, pool_kind="zt")
    zb_rows = cluster_limit_themes(zb_base, theme_members, concept_catalog, pool_kind="zb")
    dt_rows = cluster_limit_themes(dt_base, theme_members, concept_catalog, pool_kind="dt")
    ladder = base.get("ladder") or ladder_groups(zt_rows)
    return {
        **base,
        "zt": zt_rows,
        "zb": zb_rows,
        "dt": dt_rows,
        "review": limit_review_tables(zt_rows, ladder),
        "themes_pending": themes_pending,
    }, stale


async def get_board_ladder(hub: Hub, node: str) -> tuple[dict, bool]:
    node = clean_node(node)
    if node_kind(node) is None:
        raise UpstreamError("参数", "板块内梯队只支持申万或概念板块")
    limits, stale = await get_limits(hub)
    if node.startswith("sw"):
        members, truncated = await _sw_members(hub, node)
    elif node.startswith("ths_"):
        members, truncated = await _ths_concept_members(hub, node.split("_", 1)[1])
    elif node.startswith("cls"):
        cached = hub.sw_members.get(node)
        if cached and time.monotonic() - cached[0] < 150:
            members, truncated = cached[1], cached[2]
        else:
            from app.plate_fund import fetch_cls_plate_members

            members, truncated = await fetch_cls_plate_members(hub, node)
            hub.sw_members[node] = (time.monotonic(), members, truncated)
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


STRATEGY_MIN_BOARD_ZT = 3
STRATEGY_SCORE_MIN = 75.0
STRATEGY_PCT_LO = 3.0
STRATEGY_PCT_HI = 8.0


def _board_strategy_ok(zt_rows: list[dict]) -> tuple[bool, int, list[str]]:
    """板块涨停数够、且至少两个连板高度才算有梯队。"""
    ladder = ladder_groups(zt_rows)
    heights = [group["label"] for group in ladder]
    ok = len(zt_rows) >= STRATEGY_MIN_BOARD_ZT and len(ladder) >= 2
    return ok, len(zt_rows), heights


async def get_strategy_picks(hub: Hub) -> tuple[dict, bool]:
    """进军 + 申万一级涨停多且有梯队 + 适配度≥75 + 涨幅 3%~8%。"""
    info = session_info()

    async def factory():
        rules = {
            "march": "进军",
            "min_board_zt": STRATEGY_MIN_BOARD_ZT,
            "ladder": "板块内至少两个连板高度",
            "score_min": STRATEGY_SCORE_MIN,
            "pct_lo": STRATEGY_PCT_LO,
            "pct_hi": STRATEGY_PCT_HI,
        }
        empty = {
            "scope": "strategy",
            "node": "strategy",
            "name": "进军半路",
            "industry_pct": None,
            "industry_note": None,
            "leader_code": None,
            "truncated": False,
            "summary": {"up": 0, "down": 0, "flat": 0, "vs_open": None, "limit_up": 0, "broken": 0, "limit_down": 0, "count": 0},
            "items": [],
            "source": "节奏 + 申万一级 + 涨停池 + 腾讯行情",
            "strategy": {
                "march": None,
                "action": None,
                "active": False,
                "rules": rules,
                "qualified_boards": [],
                "reason": "",
            },
        }
        try:
            rhythm, _rhythm_stale = await get_rhythm(hub)
        except UpstreamError:
            empty["slice_note"] = (
                "全A节奏暂时拿不到，进军半路暂停。"
                f"条件：进军 + 申万一级涨停≥{STRATEGY_MIN_BOARD_ZT}且有梯队 + 适配度≥{STRATEGY_SCORE_MIN:g} + 涨幅{STRATEGY_PCT_LO:g}%~{STRATEGY_PCT_HI:g}%。"
            )
            empty["strategy"]["reason"] = "节奏不可用"
            return empty
        march = rhythm.get("march")
        action = rhythm.get("action")
        empty["strategy"]["march"] = march
        empty["strategy"]["action"] = action
        if march != "进军":
            empty["slice_note"] = (
                f"当前全A节奏是「{march or '未知'}」，策略只在进军时选股。"
                f"条件：进军 + 申万一级涨停≥{STRATEGY_MIN_BOARD_ZT}且有梯队 + 适配度≥{STRATEGY_SCORE_MIN:g} + 涨幅{STRATEGY_PCT_LO:g}%~{STRATEGY_PCT_HI:g}%。"
            )
            empty["strategy"]["reason"] = "非进军"
            return empty

        try:
            boards_payload, _boards_stale = await get_boards(hub, "industry")
        except UpstreamError:
            empty["slice_note"] = "申万一级暂时拿不到，进军半路暂停。"
            empty["strategy"]["reason"] = "板块不可用"
            empty["strategy"]["active"] = True
            return empty
        board_items = [row for row in (boards_payload.get("items") or []) if str(row.get("id") or "").startswith("sw1_")]
        try:
            limits, _limits_stale = await get_limits(hub)
        except UpstreamError:
            empty["slice_note"] = "涨停池暂时拿不到，进军半路暂停。"
            empty["strategy"]["reason"] = "涨停池不可用"
            empty["strategy"]["active"] = True
            return empty
        zt_rows = limits.get("zt") or []
        zt_by_code = {row["code"]: row for row in zt_rows if row.get("code")}

        sem = asyncio.Semaphore(6)

        async def inspect(board: dict) -> dict | None:
            node = board.get("id")
            if not node:
                return None
            async with sem:
                try:
                    members, truncated = await _sw_members(hub, node)
                except UpstreamError:
                    return None
            codes = {row["code"] for row in members if row.get("code")}
            local_zt = [zt_by_code[code] for code in codes if code in zt_by_code]
            ok, zt_n, heights = _board_strategy_ok(local_zt)
            if not ok:
                return None
            return {
                "id": node,
                "name": board.get("name") or node,
                "zt_n": zt_n,
                "heights": heights,
                "truncated": truncated,
            }

        qualified = [item for item in await asyncio.gather(*(inspect(board) for board in board_items)) if item]
        if not qualified:
            empty["slice_note"] = (
                "今天是进军，但没有申万一级同时满足「涨停≥3且有梯队」。"
                f"条件：进军 + 申万一级涨停≥{STRATEGY_MIN_BOARD_ZT}且有梯队 + 适配度≥{STRATEGY_SCORE_MIN:g} + 涨幅{STRATEGY_PCT_LO:g}%~{STRATEGY_PCT_HI:g}%。"
            )
            empty["strategy"]["reason"] = "无合格板块"
            empty["strategy"]["active"] = True
            return empty

        async def load_board(board: dict) -> tuple[dict, dict | None]:
            async with sem:
                try:
                    data, _stale = await get_stock_list(hub, node=board["id"], codes=None, scope="board")
                    return board, data
                except UpstreamError:
                    return board, None

        loaded = await asyncio.gather(*(load_board(board) for board in qualified))
        picks: list[dict] = []
        seen: set[str] = set()
        for board, data in loaded:
            if not data:
                continue
            for row in data.get("items") or []:
                code = row.get("code")
                if not code or code in seen:
                    continue
                score = row.get("score")
                pct = row.get("pct")
                if score is None or pct is None:
                    continue
                if score < STRATEGY_SCORE_MIN:
                    continue
                if not (STRATEGY_PCT_LO <= pct <= STRATEGY_PCT_HI):
                    continue
                seen.add(code)
                item = dict(row)
                item["compare_board"] = board["name"]
                item["strategy_board_id"] = board["id"]
                item["strategy_board_zt"] = board["zt_n"]
                picks.append(item)

        picks.sort(key=lambda row: (row.get("score") is not None, row.get("score") or 0), reverse=True)
        for index, item in enumerate(
            sorted((row for row in picks if row.get("amount") is not None), key=lambda row: row["amount"], reverse=True),
            start=1,
        ):
            item["amount_rank"] = index

        pools = None
        try:
            pools = await get_pools(hub)
        except UpstreamError:
            pools = None
        summary = _summary(picks, pools)
        summary["vs_open"] = None
        board_names = "、".join(board["name"] for board in qualified[:6])
        more = f" 等 {len(qualified)} 个" if len(qualified) > 6 else f"共 {len(qualified)} 个"
        slice_note = (
            f"进军中。合格板块：{board_names}{more}。"
            f"筛适配度≥{STRATEGY_SCORE_MIN:g} 且涨幅 {STRATEGY_PCT_LO:g}%~{STRATEGY_PCT_HI:g}%。"
            "条件失效会自动移出本栏，与手动自选分开。"
        )
        if not picks:
            slice_note = (
                f"进军且已有合格板块（{board_names}{more}），"
                f"但暂无适配度≥{STRATEGY_SCORE_MIN:g} 且涨幅 {STRATEGY_PCT_LO:g}%~{STRATEGY_PCT_HI:g}% 的股票。"
            )
        return {
            "scope": "strategy",
            "node": "strategy",
            "name": "进军半路",
            "industry_pct": None,
            "industry_note": "按各股所属合格申万一级比较",
            "leader_code": None,
            "truncated": any(board.get("truncated") for board in qualified),
            "slice_note": slice_note,
            "summary": summary,
            "items": picks,
            "source": "节奏 + 申万一级 + 涨停池 + 腾讯行情",
            "strategy": {
                "march": march,
                "action": action,
                "active": True,
                "rules": rules,
                "qualified_boards": qualified,
                "reason": "" if picks else "无命中个股",
            },
        }

    return await hub.store.fetch("strategy-picks", ttl_for("stocks", info), factory, stale=600, prefer_stale=True)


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


async def _ths_history(hub: Hub, code: str, first_year: int = 0) -> tuple[list[dict], list[int]]:
    """拉取指数近 140 个交易日（约 7 个月）日 K。

    4 年实盘回测证实：883994 最长未创新高间隔仅 18 个交易日，140 日窗口与全历史 100% 一致；
    883957 仅用最近几根 K 线算包含锚区间。单次 last.js 替代逐年拉取，把冷启动从 20s+ 降到 1s 内。
    """
    cached = hub.ths_history.get(code)
    now = time.monotonic()
    if cached and cached[1]:
        fresh_for = 6 * 3600 if not cached[2] else 600
        if now - cached[0] < fresh_for:
            return cached[1], cached[2]

    rows: list[dict] = []
    for _attempt in range(2):
        try:
            text = await _request(
                hub,
                f"https://d.10jqka.com.cn/v6/line/48_{code}/01/last.js",
                None,
                8,
                "同花顺",
            )
            rows = _ths_bars(_ths_jsonp(text))
            if len(rows) >= 20:
                break
        except UpstreamError:
            continue

    missing: list[int] = []
    if len(rows) < 20:
        last_year = int(session_info()["now"][:4])
        fallback_years = [last_year - 1, last_year] if first_year <= last_year - 1 else [last_year]
        ordered: dict[str, dict] = {row["date"]: row for row in rows}
        for year in fallback_years:
            try:
                text = await _request(
                    hub,
                    f"https://d.10jqka.com.cn/v6/line/48_{code}/01/{year}.js",
                    None,
                    8,
                    "同花顺",
                )
                bars = _ths_bars(_ths_jsonp(text))
                if not bars:
                    missing.append(year)
                for row in bars:
                    ordered[row["date"]] = row
            except UpstreamError:
                missing.append(year)
        rows = [ordered[key] for key in sorted(ordered)][-140:]
    else:
        rows = rows[-140:]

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
        (full_bars, full_missing), (first_bars, first_missing) = await asyncio.gather(
            _ths_history(hub, "883957", 2018),
            _ths_history(hub, "883994", 2022),
        )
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
        note = "全A最新价高于锚高为进军，低于锚低为撤军，落在区间里为震荡。撤军次日即使站上锚高，也先记震荡。首板最新价超过近 140 个交易日最高价才算新高。"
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


async def get_flow(hub: Hub, kind: str, node: str | None = None) -> tuple[dict, bool]:
    """财联社板块主力净流入趋势。不跟左侧选中的申万/同花顺板块走。"""
    from app.plate_fund import get_plate_fund_flow

    wanted = kind if kind in {"industry", "concept"} else "industry"
    return await get_plate_fund_flow(hub, wanted)


async def _quote_date(hub: Hub) -> str:
    try:
        data, _stale = await get_indices(hub)
        if data.get("quote_date"):
            return data["quote_date"]
    except UpstreamError:
        pass
    return session_info()["now"][:10]


def _lhb_view(trade_date: str, items: list[dict], source: str) -> dict:
    return {
        "date": trade_date,
        "items": items,
        "source": source,
        "empty": "这一交易日的龙虎榜还没有记录，或尚未公布。" if not items else "",
    }


async def _eastmoney_lhb_rows(hub: Hub, trade_date: str, page_size: int = 40, pages: int = 1) -> list[dict]:
    rows: list[dict] = []
    for page in range(1, pages + 1):
        query = urlencode({
            "reportName": "RPT_DAILYBILLBOARD_DETAILSNEW",
            "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE,EXPLAIN,EXPLANATION,CLOSE_PRICE,CHANGE_RATE,BILLBOARD_NET_AMT,BILLBOARD_BUY_AMT,BILLBOARD_SELL_AMT",
            "pageNumber": page,
            "pageSize": page_size,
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
            batch = lhb_rows(payload)
        except ValueError as exc:
            raise UpstreamError("东方财富龙虎榜", str(exc)) from exc
        rows.extend(batch)
        if len(batch) < page_size:
            break
    return rows


async def _hithink_lhb_data(hub: Hub, quote_date: str) -> dict:
    """当天榜还没公布时，不带日期的官方接口返回上一交易日。"""
    data = None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", quote_date):
        try:
            data = await hithink_get(hub.http, LHB_PATH, lhb_params(quote_date))
        except UpstreamError:
            data = None
    items = data.get("stock_items") if isinstance(data, dict) else None
    if isinstance(items, list) and items:
        return data
    return await hithink_get(hub.http, LHB_PATH, lhb_params())


async def _lhb_hithink(hub: Hub, quote_date: str) -> dict:
    async def factory():
        data = await _hithink_lhb_data(hub, quote_date)
        rows = dragon_tiger_rows(data)
        shown = str(data.get("trade_date") or quote_date)[:10] or quote_date
        try:
            eastmoney = await _eastmoney_lhb_rows(hub, shown, 200, 3)
        except UpstreamError:
            eastmoney = []
        items = merge_lhb_reasons(rows, eastmoney)
        source = "同花顺龙虎榜"
        if any(item.get("reason") for item in items):
            source = "同花顺龙虎榜 + 东方财富上榜原因"
        return _lhb_view(shown, items, source)

    data, _stale = await hub.store.fetch(
        f"hithink-lhb:{quote_date}",
        LHB_TTL,
        factory,
        stale=LHB_STALE,
        fail_cooldown=FAIL_COOLDOWN,
    )
    return data


async def get_lhb(hub: Hub) -> tuple[dict, bool]:
    info = session_info()

    async def factory():
        trade_date = await _quote_date(hub)
        if hithink_api_key():
            try:
                return await _lhb_hithink(hub, trade_date)
            except UpstreamError:
                pass
        rows = await _eastmoney_lhb_rows(hub, trade_date, 40, 1)
        return _lhb_view(trade_date, rows, "东方财富龙虎榜")

    return await hub.store.fetch("lhb", ttl_for("heavy", info) + 30, factory, stale=1800)


async def _board_member_codes(hub: Hub, node: str | None) -> set[str] | None:
    if not node:
        return None
    node = clean_node(node)
    kind = node_kind(node)
    if kind is None:
        return None
    if node.startswith("sw"):
        members, _truncated = await _sw_members(hub, node)
    elif node.startswith("ths_"):
        members, _truncated = await _ths_concept_members(hub, node.split("_", 1)[1])
    else:
        cached = hub.sw_members.get(node)
        if cached and time.monotonic() - cached[0] < 150:
            members = cached[1]
        else:
            members, truncated = await _sina_stocks(hub, node, 6, 100, "symbol")
            hub.sw_members[node] = (time.monotonic(), members, truncated, 6)
    return {row["code"] for row in members if row.get("code")}


async def get_unusual(hub: Hub, node: str | None = None) -> tuple[dict, bool]:
    info = session_info()
    node = clean_node(node) if node else None
    cache_key = f"unusual:{node or 'market'}"

    async def factory():
        scan = []
        errors = []
        members = None
        try:
            members = await _board_member_codes(hub, node)
        except UpstreamError as exc:
            if node:
                errors.append(str(exc))
            members = None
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
                    "strength": move_strength({"kind": kind, "pct": row.get("pct")}),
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
                    "strength": move_strength({"kind": "炸板", "pct": row.get("pct")}),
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
                    item = {
                        "code": row["code"],
                        "name": row["name"],
                        "kind": "高量比",
                        "detail": f"量比 {ratio:.2f}，换手前排",
                        "time": row.get("time") or "",
                        "live": False,
                        "pct": pct,
                    }
                    item["strength"] = move_strength(item)
                    scan.append(item)
        except UpstreamError as exc:
            errors.append(str(exc))
        live = hub.tape.live_events() if info["active"] else []
        for item in live:
            item["strength"] = move_strength(item)
        if members is not None:
            scan = [item for item in scan if item.get("code") in members]
            live = [item for item in live if item.get("code") in members]
        scan = dedupe_moves(scan)[:48]
        live = dedupe_moves(live)[:36]
        scope_note = f"当前只看「{hub.board_meta.get(node or '', {}).get('name') or node}」成分。" if node else "当前是全市场。"
        return {
            "mode": "live" if info["active"] else "snapshot",
            "scope": "board" if node else "market",
            "node": node,
            "live": live,
            "live_note": f"{scope_note} 急拉、下挫、放量和封板进出只在连续竞价里按相邻快照差分生成；同一股票只保留强度最高的一条，并按强度排序。进程重启后清空，收盘后不再追加。",
            "scan": scan,
            "scan_note": f"{scope_note} 封板、回封、炸板来自东方财富涨停专题。高量比是沪深 A 股换手前 30 里量比 ≥ 3、涨幅 ≥ 4%、成交额 ≥ 1 亿的快照。列表已去重并按强度排序。",
            "errors": errors,
        }

    ttl = 3 if info["active"] else ttl_for("heavy", info)
    return await hub.store.fetch(cache_key, ttl, factory, stale=300, prefer_stale=True)


async def _wait_warm_or_stop(hub: Hub, timeout: float) -> bool:
    """等待定时到期、用户唤醒或进程关闭。返回 True 表示应退出循环。"""
    hub._warm_wake.clear()
    stop_task = asyncio.create_task(hub._warm_stop.wait())
    wake_task = asyncio.create_task(hub._warm_wake.wait())
    try:
        done, pending = await asyncio.wait(
            {stop_task, wake_task},
            timeout=timeout,
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        return hub._warm_stop.is_set()
    finally:
        for task in (stop_task, wake_task):
            if not task.done():
                task.cancel()


async def warm_loop(hub: Hub) -> None:
    """后台预热常用接口：启动即预热一次；休市定格后停刷，盘中有人看盘保持秒开、无人看盘自动暂停。"""
    await asyncio.sleep(0.4)
    boot_warmed = False
    settled_bucket = ""
    while not hub._warm_stop.is_set():
        info = session_info()
        phase = str(info.get("phase") or "")
        sh_now = now_sh()
        hhmm = sh_now.strftime("%H%M")
        day_key = sh_now.strftime("%Y%m%d")
        is_off_hours = phase in {"closed", "weekend"} or (phase == "pre" and hhmm < "0910")
        bucket = f"{day_key}:{phase}"
        user_active = hub.last_request_at > 0 and (time.monotonic() - hub.last_request_at) <= WARM_IDLE_AFTER

        # 收盘/周末/深夜：每个休市阶段只预热一次，行情定格后不再每 90 秒空转拉接口
        should_warm = (not boot_warmed) or (
            (bucket != settled_bucket) if is_off_hours else (user_active or (phase == "pre" and hhmm >= "0910"))
        )

        if should_warm:
            try:
                hub.sweep_memory()
                await asyncio.gather(
                    get_indices(hub),
                    get_rhythm(hub),
                    get_breadth(hub),
                    get_boards(hub, "industry"),
                    get_boards(hub, "concept"),
                    get_limits(hub),
                    return_exceptions=True,
                )
                try:
                    concept, _concept_stale = await get_boards(hub, "concept")
                    top = (concept.get("items") or [None])[0]
                    top_id = top.get("id") if isinstance(top, dict) else None
                    if top_id:
                        await get_stock_list(hub, node=top_id, codes=None, scope="board")
                except UpstreamError:
                    pass
                node = hub.warm_node
                if not node:
                    try:
                        boards, _stale = await get_boards(hub, "industry")
                        items = boards.get("items") or []
                        if items:
                            node = items[0].get("id")
                    except UpstreamError:
                        node = None
                if node:
                    try:
                        await get_stock_list(hub, node=node, codes=None, scope="board")
                    except UpstreamError:
                        pass
                try:
                    await get_hot(hub, None)
                except UpstreamError:
                    pass
                boot_warmed = True
                if is_off_hours:
                    settled_bucket = bucket
            except Exception:
                pass
        else:
            hub.sweep_memory()

        if is_off_hours:
            delay = 300.0
        elif info["active"]:
            delay = 15.0 if user_active else 60.0
        else:
            delay = 90.0

        # 仅在盘中因无人看盘而暂停预热时，才监听用户新请求立即唤醒；刚预热完或休市定格时按正常节奏休眠
        if not should_warm and not is_off_hours:
            if await _wait_warm_or_stop(hub, delay):
                break
        else:
            try:
                await asyncio.wait_for(hub._warm_stop.wait(), timeout=delay)
                break
            except asyncio.TimeoutError:
                continue


HOT_LIMIT = 15


async def _hot_eastmoney(hub: Hub, limit: int = HOT_LIMIT) -> dict:
    last: UpstreamError | None = None
    payload = None
    for attempt in range(2):
        try:
            payload = await _json_post(
                hub,
                "https://emappdata.eastmoney.com/stockrank/getAllCurrentList",
                {
                    "appId": "appId01",
                    "globalId": "786e4c21-70dc-435a-93bb-38",
                    "marketType": "",
                    "pageNo": 1,
                    "pageSize": limit,
                },
                6.5,
                "东财人气榜",
            )
            break
        except UpstreamError as exc:
            last = exc
            if attempt == 0:
                await asyncio.sleep(0.25)
    if payload is None:
        raise last or UpstreamError("东财人气榜", "上游暂时没有返回")
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise UpstreamError("东财人气榜", "人气榜是空的")
    items = []
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        code = norm_code(row.get("sc"))
        if not code:
            continue
        items.append({
            "rank": int(row["rk"]) if row.get("rk") is not None else len(items) + 1,
            "code": code,
            "name": "",
            "heat": None,
            "hint": None,
        })
    if not items:
        raise UpstreamError("东财人气榜", "人气榜没有有效代码")
    return {
        "id": "eastmoney",
        "name": "东财人气",
        "note": "东方财富股吧人气榜公开接口，按当前关注热度排序。",
        "items": items,
    }


async def _hot_ths_hithink(hub: Hub, limit: int) -> dict:
    async def factory():
        data = await hithink_get(hub.http, HOT_PATH, hot_stock_params(limit))
        items = hot_stock_items(data, limit)
        if not items:
            raise UpstreamError("同花顺官方", "热股榜是空的")
        return {
            "id": "ths",
            "name": "同花顺热榜",
            "note": "同花顺官方热股小时榜。涨跌幅用现有行情补。旁注官方榜没有，留空。",
            "items": items,
        }

    data, _stale = await hub.store.fetch(
        f"hithink-hot-hour:{limit}",
        HOT_TTL,
        factory,
        stale=HOT_STALE,
        fail_cooldown=FAIL_COOLDOWN,
    )
    return data


async def _hot_ths(hub: Hub, limit: int = HOT_LIMIT) -> dict:
    if hithink_api_key():
        try:
            return await _hot_ths_hithink(hub, limit)
        except UpstreamError:
            pass
    return await _hot_ths_web(hub, limit)


async def _hot_ths_web(hub: Hub, limit: int = HOT_LIMIT) -> dict:
    payload = await _json(
        hub,
        "https://dq.10jqka.com.cn/fuyao/hot_list_data/out/hot_list/v1/stock",
        {"stock_type": "a", "type": "hour", "list_type": "normal"},
        5.0,
        "同花顺热榜",
    )
    stock_list = ((payload.get("data") or {}).get("stock_list") if isinstance(payload, dict) else None) or []
    if not isinstance(stock_list, list) or not stock_list:
        raise UpstreamError("同花顺热榜", "热股榜是空的")
    items = []
    for index, row in enumerate(stock_list[:limit], start=1):
        if not isinstance(row, dict):
            continue
        code = norm_code(row.get("code"))
        if not code:
            continue
        analyse = str(row.get("analyse") or "").strip()
        hint = analyse.split("。")[0][:36] if analyse else None
        if hint and analyse and not hint.endswith(("。", "！", "？")) and len(analyse) > len(hint):
            hint = hint + "…"
        heat = fnum(row.get("rate"))
        items.append({
            "rank": int(row["order"]) if str(row.get("order") or "").isdigit() else index,
            "code": code,
            "name": str(row.get("name") or ""),
            "heat": heat,
            "hint": hint,
            "pct": fnum(row.get("rise_and_fall")),
        })
    if not items:
        raise UpstreamError("同花顺热榜", "热股榜没有有效代码")
    return {
        "id": "ths",
        "name": "同花顺热榜",
        "note": "同花顺公开热股小时榜。旁注来自接口自带的 analyse 摘要，不是本站编写。",
        "items": items,
    }


async def _hot_guba(hub: Hub, limit: int = HOT_LIMIT) -> dict:
    """股吧热股：东财股吧人气飙升榜（与人气榜同站，按热度较昨日上升排序）。"""
    last: UpstreamError | None = None
    payload = None
    for attempt in range(2):
        try:
            payload = await _json_post(
                hub,
                "https://emappdata.eastmoney.com/stockrank/getAllHisRcList",
                {
                    "appId": "appId01",
                    "globalId": "786e4c21-70dc-435a-93bb-38",
                    "marketType": "",
                    "pageNo": 1,
                    "pageSize": limit,
                },
                6.5,
                "股吧热股",
            )
            break
        except UpstreamError as exc:
            last = exc
            if attempt == 0:
                await asyncio.sleep(0.25)
    if payload is None:
        raise last or UpstreamError("股吧热股", "上游暂时没有返回")
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise UpstreamError("股吧热股", "股吧飙升榜是空的")
    items = []
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        code = norm_code(row.get("sc"))
        if not code:
            continue
        soar = fnum(row.get("hrc"))
        rank = row.get("hrcrk")
        try:
            rank_n = int(rank) if rank is not None else len(items) + 1
        except (TypeError, ValueError):
            rank_n = len(items) + 1
        items.append({
            "rank": rank_n,
            "code": code,
            "name": "",
            "heat": soar,
            "hint": None,
        })
    if not items:
        raise UpstreamError("股吧热股", "股吧飙升榜没有有效代码")
    return {
        "id": "guba",
        "name": "股吧热股",
        "note": "东方财富股吧人气飙升榜公开接口，按较昨日热度上升排序，不是成交额榜。",
        "items": items,
    }


def _hot_concept_semaphore(hub: Hub) -> asyncio.Semaphore:
    if hub.hot_concept_sem is None:
        hub.hot_concept_sem = asyncio.Semaphore(HOT_CONCEPT_FETCH_CONCURRENCY)
    return hub.hot_concept_sem


async def _fetch_hot_stock_concepts(hub: Hub, code: str) -> list[dict]:
    """和个股详情同一条东财相关板块接口，多取一些，过滤后还够排出今日涨幅前几名。"""
    secid_market = "1" if tencent_symbol(code).startswith("sh") else "0"
    payload = await _em_json(
        hub,
        "/api/qt/slist/get",
        {
            "fltt": 2,
            "secid": f"{secid_market}.{code}",
            "spt": 3,
            "pi": 0,
            "pz": HOT_CONCEPT_PAGE_SIZE,
            "fields": "f12,f14,f3",
            "np": 1,
            "ut": "bd1d9ddb04089700cf9c27f6f7426281",
        },
        "东方财富板块",
        4,
    )
    return parse_concepts(payload)


async def _load_one_hot_concept(hub: Hub, code: str) -> None:
    try:
        async with _hot_concept_semaphore(hub):
            try:
                concepts = await _fetch_hot_stock_concepts(hub, code)
            except UpstreamError:
                hub.hot_concept_fail_until[code] = time.monotonic() + HOT_CONCEPT_FAIL_COOLDOWN
                return
            hub.hot_concepts[code] = (time.monotonic(), concepts)
            hub.hot_concept_fail_until.pop(code, None)
    finally:
        current = hub.hot_concept_tasks.get(code)
        if current is asyncio.current_task():
            hub.hot_concept_tasks.pop(code, None)


def _schedule_hot_concepts(hub: Hub, codes: list[str]) -> None:
    now = time.monotonic()
    for code in codes:
        cached = hub.hot_concepts.get(code)
        if cached and now - cached[0] < HOT_CONCEPT_TTL:
            continue
        if hub.hot_concept_fail_until.get(code, 0) > now:
            continue
        task = hub.hot_concept_tasks.get(code)
        if task is None or task.done():
            hub.hot_concept_tasks[code] = asyncio.create_task(_load_one_hot_concept(hub, code), name=f"hot-concept-{code}")


async def _load_em_industry_names(hub: Hub) -> None:
    names: set[str] = set()
    page = 1
    try:
        while page <= 8:
            payload = await _em_json(
                hub,
                "/api/qt/clist/get",
                {
                    "pn": page,
                    "pz": 100,
                    "po": 1,
                    "np": 1,
                    "fltt": 2,
                    "invt": 2,
                    "fid": "f12",
                    "fs": "m:90+t:2",
                    "fields": "f12,f14",
                },
                "东方财富行业",
                6,
            )
            diff = ((payload.get("data") or {}).get("diff")) or []
            if not isinstance(diff, list) or not diff:
                break
            for item in diff:
                if isinstance(item, dict) and item.get("f14"):
                    names.add(str(item.get("f14")).strip())
            total = (payload.get("data") or {}).get("total")
            if not isinstance(total, int) or page * 100 >= total:
                break
            page += 1
        if names:
            hub.em_industry_names = names
    except Exception:
        return


def _schedule_em_industry_names(hub: Hub) -> None:
    if hub.em_industry_names:
        return
    task = hub.em_industry_task
    if task is None or task.done():
        hub.em_industry_task = asyncio.create_task(_load_em_industry_names(hub), name="em-industry-names")


def _cached_hot_concepts(hub: Hub, code: str) -> list[dict] | None:
    cached = hub.hot_concepts.get(code)
    if cached is not None and time.monotonic() - cached[0] < HOT_CONCEPT_TTL * 4:
        return cached[1]
    return None


def _fallback_ths_hot_concepts(hub: Hub, code: str) -> list[dict] | None:
    """东财个股相关板块失败或缺失时，回退使用已缓存的同花顺 F10 核心概念（带概念榜实时涨幅）。"""
    cached = hub.theme_members.get(code)
    if not cached or not cached[1]:
        return None
    pct_by_cid: dict[str, float | None] = {}
    pct_by_name: dict[str, float | None] = {}
    for row in hub.ths_concepts or []:
        if not isinstance(row, dict):
            continue
        cid = str(row.get("cid") or "")
        name = str(row.get("name") or "").strip()
        pct_val = fnum(row.get("pct"))
        if cid:
            pct_by_cid[cid] = pct_val
        if name:
            pct_by_name[name] = pct_val
    out: list[dict] = []
    for item in cached[1]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        cid = str(item.get("cid") or "").strip()
        if not name:
            continue
        pct_val = pct_by_cid.get(cid) if cid in pct_by_cid else pct_by_name.get(name)
        out.append({"code": cid, "name": name, "pct": pct_val})
    return out or None


def _hot_note_for_code(
    code: str,
    *,
    zt_map: dict[str, dict],
    zb_map: dict[str, dict],
    reasons: dict[str, str],
    concepts: list[dict] | None,
    industry_names: set[str] | None,
) -> dict:
    blank = {"note_kind": "", "reason": "", "board_label": None, "concepts": []}
    zt_row = zt_map.get(code)
    if zt_row is not None:
        reason = str(zt_row.get("reason") or reasons.get(code) or "").strip()
        label = zt_row.get("board_label") or days_boards_text(zt_row)
        if reason:
            return {"note_kind": "limit", "reason": reason, "board_label": label, "concepts": []}
        if label:
            # 涨停股有板数但暂缺涨停原因时，附带热门概念兜底，避免右侧原因栏留白
            picked = pick_hot_concepts(concepts, limit=2, industry_names=industry_names) if concepts else []
            return {"note_kind": "limit", "reason": "", "board_label": label, "concepts": picked}
    zb_row = zb_map.get(code)
    if zb_row is not None:
        reason = str(reasons.get(code) or "").strip()
        label = zb_row.get("board_label") or days_boards_text(zb_row)
        if reason:
            return {"note_kind": "limit", "reason": reason, "board_label": label, "concepts": []}
    if concepts is None:
        return blank
    picked = pick_hot_concepts(concepts, limit=3, industry_names=industry_names)
    if not picked:
        return blank
    return {"note_kind": "concept", "reason": "", "board_label": None, "concepts": picked}


def _apply_hot_note(row: dict, note: dict) -> None:
    row["note_kind"] = note.get("note_kind") or ""
    row["reason"] = note.get("reason") or ""
    row["board_label"] = note.get("board_label")
    row["concepts"] = list(note.get("concepts") or [])


async def attach_hot_notes(hub: Hub, payload: dict) -> dict:
    """给热榜补涨停原因或热门概念。东财板块接口偶发失败时自动回退同花顺 F10 缓存概念，不挡住榜单本身。"""
    merged = payload.get("merged") or []
    columns = payload.get("columns") or []
    codes: list[str] = []
    seen: set[str] = set()
    for row in merged:
        code = str(row.get("code") or "")
        if CODE_RE.fullmatch(code) and code not in seen:
            seen.add(code)
            codes.append(code)
    zt_map: dict[str, dict] = {}
    zb_map: dict[str, dict] = {}
    reasons: dict[str, str] = {}
    try:
        limits, _stale = await get_limits(hub)
        zt_map = {str(row.get("code") or ""): row for row in (limits.get("zt") or []) if row.get("code")}
        zb_map = {str(row.get("code") or ""): row for row in (limits.get("zb") or []) if row.get("code")}
    except Exception:
        limits = None
    try:
        trade_date = await _pool_date(hub)
        reasons, _source = await _limit_up_reason_map(hub, trade_date)
    except Exception:
        reasons = {}

    need_concepts = []
    for code in codes:
        zt_row = zt_map.get(code)
        if zt_row is not None and str(zt_row.get("reason") or reasons.get(code) or "").strip():
            continue
        if code in zb_map and str(reasons.get(code) or "").strip():
            continue
        need_concepts.append(code)
    _schedule_em_industry_names(hub)
    _schedule_hot_concepts(hub, need_concepts)

    pending = False
    notes: dict[str, dict] = {}
    industry_names = hub.em_industry_names or None
    now = time.monotonic()
    for code in codes:
        concepts = None
        if code in need_concepts:
            concepts = _cached_hot_concepts(hub, code)
            if concepts is None:
                fallback = _fallback_ths_hot_concepts(hub, code)
                if fallback is not None:
                    concepts = fallback
                elif hub.hot_concept_fail_until.get(code, 0) <= now:
                    pending = True
        notes[code] = _hot_note_for_code(
            code,
            zt_map=zt_map,
            zb_map=zb_map,
            reasons=reasons,
            concepts=concepts,
            industry_names=industry_names,
        )

    out_merged = []
    for row in merged:
        item = dict(row)
        _apply_hot_note(item, notes.get(str(item.get("code") or ""), {"note_kind": "", "reason": "", "board_label": None, "concepts": []}))
        out_merged.append(item)
    out_columns = []
    for column in columns:
        items = []
        for row in column.get("items") or []:
            item = dict(row)
            _apply_hot_note(item, notes.get(str(item.get("code") or ""), {"note_kind": "", "reason": "", "board_label": None, "concepts": []}))
            items.append(item)
        out_columns.append({**column, "items": items})
    note = payload.get("note") or ""
    extra = "涨停股显示涨停原因和几天几板，其余股票显示今日涨幅最高的概念。概念在后台补齐。"
    if extra not in note:
        note = f"{note} {extra}".strip()
    return {
        **payload,
        "columns": out_columns,
        "merged": out_merged,
        "notes_pending": pending,
        "note": note,
    }


def _hot_public_item(raw: dict, scored: dict | None) -> dict:
    item = {
        "rank": raw.get("rank"),
        "code": raw.get("code"),
        "name": (scored or {}).get("name") or raw.get("name") or raw.get("code"),
        "pct": (scored or {}).get("pct") if scored and scored.get("pct") is not None else raw.get("pct"),
        "heat": raw.get("heat"),
        "hint": raw.get("hint"),
        "score": (scored or {}).get("score"),
        "adapt": (scored or {}).get("adapt"),
    }
    return item


async def _cached_hot_source(hub: Hub, column_id: str, loader, info: dict) -> dict:
    """三家热榜各自独立缓存与 stale 回退：切板块不重拉上游，单源偶发超时沿用最近一次有效榜，不回整列空白。"""
    ttl = 45 if info["active"] else ttl_for("heavy", info)

    async def factory():
        result = await loader(hub)
        if not isinstance(result, dict) or not (result.get("items") or []):
            raise UpstreamError(column_id, "热榜是空的")
        return result

    data, _stale = await hub.store.fetch(
        f"hot-src:{column_id}",
        ttl,
        factory,
        stale=1800,
        prefer_stale=True,
        fail_cooldown=5,
    )
    return data


async def get_hot(hub: Hub, node: str | None = None) -> tuple[dict, bool]:
    """三家公开热榜对照，并给每只股票补上牧股人适配度。"""
    info = session_info()
    preferred = clean_node(node) if node else ""
    cache_key = f"hot:{preferred or 'none'}"

    async def factory():
        errors: list[str] = []
        loaders = (
            (_hot_eastmoney, "东财人气", "eastmoney"),
            (_hot_guba, "股吧热股", "guba"),
            (_hot_ths, "同花顺热榜", "ths"),
        )
        gathered = await asyncio.gather(
            *[_cached_hot_source(hub, column_id, loader, info) for loader, _label, column_id in loaders],
            return_exceptions=True,
        )
        columns_raw: list[dict] = []
        for (_loader, label, column_id), result in zip(loaders, gathered):
            if isinstance(result, UpstreamError):
                errors.append(f"{label}：{result}")
                columns_raw.append({"id": column_id, "name": label, "note": str(result), "items": []})
            elif isinstance(result, Exception):
                errors.append(f"{label}：上游暂时没有返回")
                columns_raw.append({"id": column_id, "name": label, "note": "上游暂时没有返回", "items": []})
            else:
                columns_raw.append(result)

        codes: list[str] = []
        seen: set[str] = set()
        for column in columns_raw:
            for item in column.get("items") or []:
                code = item.get("code")
                if code and code not in seen:
                    seen.add(code)
                    codes.append(code)

        if not codes:
            raise UpstreamError("热榜", "三家热榜上游暂时都未返回数据")

        scored_map: dict[str, dict] = {}
        try:
            scored, _stale = await get_stock_list(hub, node=preferred or None, codes=codes, scope="codes")
            scored_map = {row["code"]: row for row in scored.get("items") or []}
        except UpstreamError as exc:
            errors.append(f"适配度行情：{exc}")

        columns = []
        for column in columns_raw:
            columns.append({
                "id": column.get("id"),
                "name": column.get("name"),
                "note": column.get("note"),
                "items": [_hot_public_item(item, scored_map.get(item["code"])) for item in (column.get("items") or [])],
            })

        ranks = {column["id"]: {item["code"]: item["rank"] for item in column["items"]} for column in columns}
        merged = []
        for code in codes:
            row = scored_map.get(code) or {}
            em = ranks.get("eastmoney", {}).get(code)
            guba = ranks.get("guba", {}).get(code)
            ths = ranks.get("ths", {}).get(code)
            hit = sum(1 for value in (em, guba, ths) if value is not None)
            merged.append({
                "code": code,
                "name": row.get("name") or code,
                "pct": row.get("pct"),
                "eastmoney": em,
                "guba": guba,
                "ths": ths,
                "hit": hit,
                "score": row.get("score"),
                "adapt": row.get("adapt"),
            })
        merged.sort(key=lambda item: (-(item.get("hit") or 0), -(item.get("score") if item.get("score") is not None else -1), item["code"]))

        return {
            "columns": columns,
            "merged": merged,
            "errors": errors,
            "note": "",
            "node": preferred or None,
        }

    full_key = f"{cache_key}:v3"
    ttl = 30 if info["active"] else ttl_for("heavy", info)
    data, stale = await hub.store.fetch(full_key, ttl, factory, stale=600, prefer_stale=True)
    # 若某一家上游偶发缺列，不要把残缺结果锁在 30s~300s 缓存里，5 秒后自动重试补齐
    if any(not (col.get("items") or []) for col in (data.get("columns") or [])):
        cached = hub.store._data.get(full_key)
        if cached is not None:
            val, fresh_until, stale_until = cached
            cap = time.monotonic() + 5.0
            if fresh_until > cap:
                hub.store._data[full_key] = (val, cap, stale_until)
    try:
        data = await attach_hot_notes(hub, data)
    except Exception:
        pass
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


async def _attach_stock_boards(hub: Hub, stocks: list[dict]) -> list[dict]:
    """给搜索个股挂上可打开的申万板块，优先三级，其次一级。"""
    if not stocks:
        return stocks
    try:
        await get_boards(hub, "industry")
    except UpstreamError:
        return stocks
    sw1_map = _code_to_sw1(hub)
    enriched = []
    for stock in stocks:
        item = dict(stock)
        code = item.get("code") or ""
        sw1 = sw1_map.get(code) if code else None
        if sw1:
            meta = hub.board_meta.get(sw1) or {}
            item["board_id"] = sw1
            item["board_name"] = meta.get("name") or sw1
            item["board_kind"] = "industry"
            item["board_path"] = f"申万一级 · {item['board_name']}"
        enriched.append(item)
    return enriched


def _board_search_label(row: dict) -> str:
    nid = str(row.get("id") or "")
    path = str(row.get("path") or "")
    if nid.startswith("sw1_") or "申万一级" in path:
        return "申万一级"
    if nid.startswith("sw2_") or "申万二级" in path:
        return "申万二级"
    if (row.get("kind") or node_kind(nid)) == "concept" or nid.startswith(("ths_", "gn_", "chgn_")):
        return "概念"
    return "板块"


def _board_parent_meta(catalog: list[dict], row: dict) -> tuple[str | None, str | None]:
    nid = str(row.get("id") or "")
    if not nid.startswith("sw2_"):
        return None, None
    family = shenwan_family(nid)
    if not family:
        return None, None
    parent_id = f"sw1_{family}000"
    for item in catalog:
        if str(item.get("id") or "") == parent_id:
            return parent_id, str(item.get("name") or "") or None
    return parent_id, None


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
            concept_rows = await _concept_search_index(hub)
        except UpstreamError:
            concept_rows = []

    def match_score(row: dict) -> tuple[int, int, str]:
        name = str(row.get("name") or "")
        py = str(row.get("pinyin") or "")
        ini = str(row.get("initials") or "")
        nid = str(row.get("id") or "")
        if name.lower() == lowered:
            rank = 0
        elif name.lower().startswith(lowered):
            rank = 1
        elif lowered in name.lower():
            rank = 2
        elif lowered in py.lower() or lowered in ini.lower():
            rank = 3
        elif lowered in nid.lower():
            rank = 4
        else:
            return (99, 9, name)
        # 优先：概念 / 申万二级 / 申万一级
        if nid.startswith(("ths_", "gn_", "chgn_")) or row.get("kind") == "concept":
            kind_rank = 0
        elif nid.startswith("sw2_"):
            kind_rank = 1
        elif nid.startswith("sw1_"):
            kind_rank = 2
        else:
            kind_rank = 3
        return (rank, kind_rank, name)

    candidates = []
    for row in list(catalog) + list(concept_rows or []):
        nid = str(row.get("id") or "")
        path = str(row.get("path") or "")
        if nid.startswith("sw3_") or "申万三级" in path:
            continue
        hay = [row.get("name") or "", row.get("pinyin") or "", row.get("initials") or "", nid]
        if any(lowered in str(item).lower() for item in hay if item):
            candidates.append(row)
    candidates.sort(key=match_score)
    for row in candidates[:8]:
        parent_id, parent_name = _board_parent_meta(catalog, row)
        label = _board_search_label(row)
        path = row.get("path") or label
        if label and label not in str(path):
            path = f"{label} · {row.get('name') or ''}"
        boards.append({
            "type": "board",
            "id": row["id"],
            "name": row["name"],
            "kind": row.get("kind") or node_kind(str(row["id"])) or "concept",
            "path": path,
            "label": label,
            "parent_id": parent_id,
            "parent_name": parent_name,
        })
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
    stocks = await _attach_stock_boards(hub, stocks)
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
        "persist_5": row.get("persist_5"),
        "ret_5": row.get("ret_5"),
        "ret_5_rank": row.get("ret_5_rank"),
        "ret_5_total": row.get("ret_5_total"),
        "amt_ratio": row.get("amt_ratio"),
        "amt_ratio_at": row.get("amt_ratio_at"),
    }
    if kept["pinyin"] is None and kept["name"]:
        full, initials = pinyin_keys(kept["name"])
        kept["pinyin"] = full
        kept["initials"] = initials
    return kept


def adapt_list_view(adapt: dict | None) -> dict | None:
    """列表只带分数、覆盖率和版本。拆解在悬停或打开个股时再取。"""
    if not isinstance(adapt, dict):
        return adapt
    return {
        "score": adapt.get("score"),
        "coverage": adapt.get("coverage"),
        "version": adapt.get("version"),
    }


def stock_public(row: dict, *, slim_adapt: bool = False) -> dict:
    adapt = row.get("adapt")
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
        "limit_tag": row.get("limit_tag"),
        "industry_name": row.get("industry_name") or "",
        "industry_id": row.get("industry_id") or "",
        "theme_tags": row.get("theme_tags") or [],
        "theme_others": row.get("theme_others") or [],
        "market": row.get("market"),
        "st": row.get("st"),
        "score": row.get("score"),
        "adapt": adapt_list_view(adapt) if slim_adapt else adapt,
        "compare_pct": row.get("compare_pct"),
        "compare_board": row.get("compare_board"),
        "compare_leader": row.get("compare_leader"),
        "strategy_board_id": row.get("strategy_board_id"),
        "strategy_board_zt": row.get("strategy_board_zt"),
        "open": row.get("open"),
        "high": row.get("high"),
        "low": row.get("low"),
        "prev_close": row.get("prev_close"),
        "time": row.get("time"),
        "vs_open": row.get("vs_open"),
    }
