"""把公开行情原文解析成内部结构。解析失败抛 ValueError，不填猜测值。"""

import json
import re
from html import unescape

from pypinyin import Style, lazy_pinyin


def fnum(value) -> float | None:
    if value is None or value is False:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and value != value:
            return None
        return float(value)
    text = str(value).strip().replace("%", "").replace(",", "")
    if text in {"", "-", "--", "—", "null", "None"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def norm_code(value) -> str:
    text = str(value or "").strip()
    if text.lower().startswith(("sh", "sz", "bj")):
        text = text[2:]
    if text.isdigit() and len(text) < 6:
        return text.zfill(6)
    return text


def market_of(code: str) -> str:
    if code.startswith(("688", "689")):
        return "star"
    if code.startswith(("300", "301")):
        return "chinext"
    if code.startswith(("43", "83", "87", "82", "920")) or (len(code) == 6 and code[:1] in {"4", "8"}):
        return "bse"
    if code.startswith("6"):
        return "sh"
    if code.startswith(("0", "3")):
        return "sz"
    return "other"


def tencent_symbol(code: str) -> str:
    lowered = code.lower()
    if lowered.startswith(("sh", "sz", "bj")):
        return lowered
    market = market_of(code)
    if market == "bse":
        return "bj" + code
    if market in {"sh", "star"}:
        return "sh" + code
    if market == "other" and code.startswith("6"):
        return "sh" + code
    return "sz" + code


def is_st_name(name: str | None) -> bool:
    if not name:
        return False
    return "ST" in "".join(name.split()).upper()


def pinyin_keys(name: str) -> tuple[str, str]:
    full = "".join(lazy_pinyin(name or ""))
    initials = "".join(lazy_pinyin(name or "", style=Style.FIRST_LETTER))
    full = re.sub(r"[^a-z]", "", full.lower())
    initials = re.sub(r"[^a-z]", "", initials.lower())
    return full, initials


def fmt_hms(value) -> str | None:
    if value is None or value == "":
        return None
    try:
        text = str(int(float(value))).zfill(6)
    except (TypeError, ValueError):
        return None
    return f"{text[0:2]}:{text[2:4]}:{text[4:6]}"


def fmt_quote_time(raw: str | None) -> str | None:
    if not raw:
        return None
    text = raw.strip()
    if re.fullmatch(r"\d{14}", text):
        return f"{text[0:4]}-{text[4:6]}-{text[6:8]} {text[8:10]}:{text[10:12]}:{text[12:14]}"
    return text


def quote_date(raw: str | None) -> str | None:
    formatted = fmt_quote_time(raw)
    if not formatted:
        return None
    match = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", formatted)
    if not match:
        return None
    return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"


def parse_sina_industry_map(text: str) -> list[dict]:
    match = re.search(r"=\s*(\{.*\})\s*;?\s*$", text, re.S)
    if not match:
        raise ValueError("行业原文里没有板块表")
    payload = json.loads(match.group(1))
    if not isinstance(payload, dict):
        raise ValueError("行业原文不是对象")
    rows = []
    for raw in payload.values():
        if not isinstance(raw, str):
            continue
        parts = raw.split(",")
        if len(parts) < 13:
            continue
        code = norm_code(parts[8])
        full, initials = pinyin_keys(parts[1])
        rows.append({
            "id": parts[0],
            "name": parts[1],
            "kind": "industry",
            "count": int(float(parts[2])) if fnum(parts[2]) is not None else None,
            "pct": fnum(parts[5]),
            "amount": fnum(parts[7]),
            "leader_code": code,
            "leader_name": ",".join(parts[12:]),
            "leader_pct": fnum(parts[9]),
            "leader_price": fnum(parts[10]),
            "pinyin": full,
            "initials": initials,
            "source": "新浪行业",
        })
    if not rows:
        raise ValueError("行业表是空的")
    return rows


def parse_flow_rows(payload) -> list[dict]:
    if isinstance(payload, dict) and payload.get("__ERROR"):
        raise ValueError(payload.get("__ERRORMSG") or "资金流接口返回错误")
    if not isinstance(payload, list):
        raise ValueError("资金流格式异常")
    rows = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        pct = fnum(item.get("avg_changeratio"))
        leader_pct = fnum(item.get("ts_changeratio"))
        ratio = fnum(item.get("ratioamount"))
        name = item.get("name") or ""
        full, initials = pinyin_keys(name)
        rows.append({
            "id": item.get("category") or "",
            "name": name,
            "pct": None if pct is None else pct * 100,
            "net": fnum(item.get("netamount")),
            "inflow": fnum(item.get("inamount")),
            "outflow": fnum(item.get("outamount")),
            "net_ratio": None if ratio is None else ratio * 100,
            "leader_name": item.get("ts_name") or "",
            "leader_code": norm_code(item.get("ts_symbol") or ""),
            "leader_pct": None if leader_pct is None else leader_pct * 100,
            "leader_price": fnum(item.get("ts_trade")),
            "pinyin": full,
            "initials": initials,
        })
    return rows


def parse_sina_stock(row: dict) -> dict | None:
    code = norm_code(row.get("code") or "")
    if not code:
        return None
    price = fnum(row.get("trade"))
    prev = fnum(row.get("settlement"))
    high = fnum(row.get("high"))
    low = fnum(row.get("low"))
    opened = fnum(row.get("open"))
    amplitude = None
    if prev and prev > 0 and high is not None and low is not None:
        amplitude = (high - low) / prev * 100
    vs_open = None
    if price is not None and opened and opened > 0:
        vs_open = (price / opened - 1) * 100
    nmc = fnum(row.get("nmc"))
    total = fnum(row.get("mktcap"))
    name = row.get("name") or ""
    return {
        "code": code,
        "symbol": row.get("symbol") or "",
        "name": name,
        "price": price,
        "pct": fnum(row.get("changepercent")),
        "change": fnum(row.get("pricechange")),
        "open": opened,
        "high": high,
        "low": low,
        "prev_close": prev,
        "amount": fnum(row.get("amount")),
        "turnover": fnum(row.get("turnoverratio")),
        "float_mv": None if nmc is None else nmc * 10000,
        "total_mv": None if total is None else total * 10000,
        "amplitude": amplitude,
        "vs_open": vs_open,
        "volume_ratio": None,
        "time": row.get("ticktime") or "",
        "market": market_of(code),
        "st": is_st_name(name),
    }


def parse_tencent_quotes(text: str) -> list[dict]:
    rows = []
    for line in text.split(";"):
        line = line.strip()
        if "=\"" not in line:
            continue
        left, right = line.split("=\"", 1)
        symbol = left.split("_")[-1]
        fields = right.rstrip("\"").split("~")
        if len(fields) < 34:
            continue
        amount_wan = fnum(fields[57]) if len(fields) > 57 else None
        if amount_wan is None and len(fields) > 37:
            amount_wan = fnum(fields[37])
        rows.append({
            "symbol": symbol,
            "name": fields[1],
            "code": norm_code(fields[2]),
            "price": fnum(fields[3]),
            "prev_close": fnum(fields[4]),
            "open": fnum(fields[5]),
            "time": fields[30],
            "quote_time": fmt_quote_time(fields[30]),
            "quote_date": quote_date(fields[30]),
            "change": fnum(fields[31]),
            "pct": fnum(fields[32]),
            "high": fnum(fields[33]),
            "low": fnum(fields[34]),
            "amount": None if amount_wan is None else amount_wan * 10000,
            "turnover": fnum(fields[38]) if len(fields) > 38 else None,
            "amplitude": fnum(fields[43]) if len(fields) > 43 else None,
            # 44 是流通市值（亿元），45 是总市值（亿元）。茅台两者相同，不能用来区分。
            "float_mv": None if len(fields) <= 44 or fnum(fields[44]) is None else fnum(fields[44]) * 1e8,
            "total_mv": None if len(fields) <= 45 or fnum(fields[45]) is None else fnum(fields[45]) * 1e8,
            "volume_ratio": fnum(fields[49]) if len(fields) > 49 else None,
        })
    return rows


def parse_minute(payload: dict, symbol: str) -> list[dict]:
    node = (payload.get("data") or {}).get(symbol) or {}
    series = ((node.get("data") or {}).get("data")) or []
    points = []
    if not isinstance(series, list):
        return points
    for row in series:
        if not isinstance(row, str):
            continue
        bits = row.split()
        price = fnum(bits[1]) if len(bits) > 1 else None
        if price is None:
            continue
        points.append({"t": bits[0], "p": price})
    return points


def downsample(points: list[dict], limit: int = 48) -> list[float]:
    if len(points) <= limit:
        return [point["p"] for point in points]
    if limit < 2:
        return [points[-1]["p"]]
    last = len(points) - 1
    picked = []
    for index in range(limit):
        picked.append(points[round(index * last / (limit - 1))]["p"])
    return picked


def parse_fenbu(payload: dict) -> dict:
    data = payload.get("data") or {}
    buckets = data.get("fenbu")
    if not isinstance(buckets, list):
        raise ValueError("涨跌分布格式异常")
    dist: dict[int, int] = {}
    for item in buckets:
        if not isinstance(item, dict):
            continue
        for key, value in item.items():
            dist[int(key)] = int(value)
    up = sum(value for key, value in dist.items() if key > 0)
    down = sum(value for key, value in dist.items() if key < 0)
    flat = dist.get(0, 0)
    qdate = str(data.get("qdate") or "")
    quote = None
    if re.fullmatch(r"\d{8}", qdate):
        quote = f"{qdate[0:4]}-{qdate[4:6]}-{qdate[6:8]}"
    return {
        "up": up,
        "down": down,
        "flat": flat,
        "limit_up_bucket": dist.get(11, 0),
        "limit_down_bucket": dist.get(-11, 0),
        "quote_date": quote,
        "source": "东方财富涨跌分布",
    }


def _pool_first_time(item: dict, kind: str) -> str | None:
    """跌停池没有 fbt，列表上的时间用最后跌停时间 lbt。"""
    first = fmt_hms(item.get("fbt"))
    if first or kind != "dt":
        return first
    return fmt_hms(item.get("lbt"))


def _pool_row(item: dict, kind: str) -> dict:
    code = norm_code(item.get("c"))
    stat = item.get("zttj") or {}
    return {
        "code": code,
        "name": item.get("n") or "",
        "price": None if fnum(item.get("p")) is None else fnum(item.get("p")) / 1000,
        "pct": fnum(item.get("zdp")),
        "amount": fnum(item.get("amount")),
        "float_mv": fnum(item.get("ltsz")),
        "turnover": fnum(item.get("hs")),
        "boards": None if item.get("lbc") is None else int(item.get("lbc") or 0),
        "first_time": _pool_first_time(item, kind),
        "last_time": fmt_hms(item.get("lbt")),
        "seal": fnum(item.get("fund")),
        "broken": None if item.get("zbc") is None else int(item.get("zbc") or 0),
        "industry": item.get("hybk") or "",
        "days": stat.get("days"),
        "count_in_days": stat.get("ct"),
        "kind": kind,
        "market": market_of(code),
        "st": is_st_name(item.get("n") or ""),
    }


def parse_ths_limit_up_reasons(payload: dict) -> tuple[dict[str, str], int]:
    """同花顺涨停揭秘公开池。reason_type 是涨停原因；high_days 只作对照，展示仍用东财几天几板。"""
    if not isinstance(payload, dict):
        raise ValueError("同花顺涨停池格式异常")
    status = payload.get("status_code")
    if status not in (0, "0", None):
        raise ValueError(str(payload.get("status_msg") or "同花顺涨停池没有成功返回"))
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    info = data.get("info") or []
    if info is None:
        info = []
    if not isinstance(info, list):
        raise ValueError("同花顺涨停池格式异常")
    reasons: dict[str, str] = {}
    for item in info:
        if not isinstance(item, dict):
            continue
        code = norm_code(item.get("code"))
        reason = str(item.get("reason_type") or "").strip()
        if re.fullmatch(r"\d{6}", code) and reason and code not in reasons:
            reasons[code] = reason
    page = data.get("page") if isinstance(data.get("page"), dict) else {}
    try:
        pages = int(page.get("count") or 1)
    except (TypeError, ValueError):
        pages = 1
    return reasons, max(pages, 1)


def parse_limit_pool(payload: dict, kind: str) -> dict:
    data = payload.get("data") or {}
    pool = data.get("pool") or []
    if pool is None:
        pool = []
    if not isinstance(pool, list):
        raise ValueError("涨跌停池格式异常")
    qdate = str(data.get("qdate") or "")
    quote = None
    if re.fullmatch(r"\d{8}", qdate):
        quote = f"{qdate[0:4]}-{qdate[4:6]}-{qdate[6:8]}"
    return {
        "total": data.get("tc"),
        "quote_date": quote,
        "rows": [_pool_row(item, kind) for item in pool if isinstance(item, dict)],
    }


def _positive_int(value) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, float) and value.is_integer():
        number = int(value)
        return number if number > 0 else None
    text = str(value).strip()
    if text.isdigit():
        number = int(text)
        return number if number > 0 else None
    return None


def days_boards_text(row: dict) -> str | None:
    """几天几板来自涨停池 zttj.days / zttj.ct，不是连板数 lbc。

    当天核对：天融信 days=4、ct=2、lbc=1，应显示「4天2板」。
    days=1 且 ct=1 是第一次涨停，显示「首板」。
    炸板里 days=0、ct=0 表示近期没有涨停统计，不显示。
    """
    days = _positive_int(row.get("days"))
    count = _positive_int(row.get("count_in_days"))
    if days is None or count is None:
        return None
    if days == 1 and count == 1:
        return "首板"
    return f"{days}天{count}板"


def board_text(row: dict) -> str | None:
    text = days_boards_text(row)
    if text:
        return text
    boards = row.get("boards")
    if isinstance(boards, int) and boards > 0:
        return f"{boards}连板"
    return None


def lhb_rows(payload: dict) -> list[dict]:
    """龙虎榜当天未公布时，东财会用 success=false 和「返回数据为空」，这是空列表，不是故障。"""
    if not isinstance(payload, dict):
        raise ValueError("龙虎榜格式异常")
    message = str(payload.get("message") or "")
    success = payload.get("success", True)
    code = payload.get("code")
    if success is False or code not in {0, None, "0"}:
        if "为空" in message or payload.get("result") in (None, {}, []):
            return []
        raise ValueError(message or "龙虎榜查询失败")
    return parse_lhb(payload)


def parse_lhb(payload: dict) -> list[dict]:
    result = payload.get("result") or {}
    rows = result.get("data") or []
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ValueError("龙虎榜格式异常")
    parsed = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        trade_date = str(item.get("TRADE_DATE") or "")[:10]
        parsed.append({
            "code": norm_code(item.get("SECURITY_CODE")),
            "name": item.get("SECURITY_NAME_ABBR") or "",
            "reason": item.get("EXPLANATION") or item.get("EXPLAIN") or "",
            "pct": fnum(item.get("CHANGE_RATE")),
            "close": fnum(item.get("CLOSE_PRICE")),
            "net": fnum(item.get("BILLBOARD_NET_AMT")),
            "buy": fnum(item.get("BILLBOARD_BUY_AMT")),
            "sell": fnum(item.get("BILLBOARD_SELL_AMT")),
            "date": trade_date,
        })
    return parsed


def parse_em_diff_flow(payload: dict) -> list[dict]:
    data = payload.get("data") or {}
    diff = data.get("diff") or []
    if not isinstance(diff, list):
        raise ValueError("个股资金格式异常")
    rows = []
    for item in diff:
        if not isinstance(item, dict):
            continue
        code = norm_code(item.get("f12"))
        rows.append({
            "code": code,
            "name": item.get("f14") or "",
            "price": fnum(item.get("f2")),
            "pct": fnum(item.get("f3")),
            "amount": fnum(item.get("f6")),
            "net": fnum(item.get("f62")),
            "net_ratio": fnum(item.get("f184")),
            "market": market_of(code),
        })
    return rows


def parse_suggest(payload: dict) -> list[dict]:
    table = (payload.get("QuotationCodeTable") or {}).get("Data") or []
    if not isinstance(table, list):
        return []
    rows = []
    for item in table:
        if not isinstance(item, dict):
            continue
        classify = item.get("Classify") or ""
        if classify and classify != "AStock":
            continue
        code = norm_code(item.get("Code") or item.get("UnifiedCode"))
        if not re.fullmatch(r"\d{6}", code):
            continue
        rows.append({
            "type": "stock",
            "code": code,
            "name": item.get("Name") or "",
            "pinyin": (item.get("PinYin") or "").lower(),
            "market": market_of(code),
            "quote_id": item.get("QuoteID") or "",
        })
    return rows


def parse_concepts(payload: dict) -> list[dict]:
    diff = ((payload.get("data") or {}).get("diff")) or []
    if not isinstance(diff, list):
        return []
    rows = []
    for item in diff:
        if not isinstance(item, dict):
            continue
        name = item.get("f14")
        if not name:
            continue
        rows.append({"code": item.get("f12") or "", "name": name, "pct": fnum(item.get("f3"))})
    return rows


# 热榜中间栏只保留有题材含义的概念。行业分级、地域、交易资格、昨日状态和风格标签参考价值低。
_HOT_CONCEPT_DROP_EXACT = frozenset({
    "融资融券",
    "转融券标的",
    "沪股通",
    "深股通",
    "港股通",
    "陆股通",
    "创业板综",
    "科创板综",
    "标准普尔",
    "富时罗素",
    "MSCI中国",
    "证金持股",
    "基金重仓",
    "基金增仓",
    "基金减仓",
    "QFII重仓",
    "QFII新进",
    "社保重仓",
    "机构重仓",
    "保险重仓",
    "私募重仓",
    "破发股",
    "微盘股",
    "小盘股",
    "小盘成长",
    "举牌",
    "风险警示",
    "风险提示",
    "久不分红",
    "疑似减持受限",
    "回购计划",
    "次新股",
    "注册制次新股",
    "核准制次新股",
    "东方财富热股",
    "最近多板",
    "近期新高",
    "百日新高",
    "趋势股",
    "题材股",
    "深圳特区",
    "成渝特区",
    "长江三角",
    "京津冀",
    "连续亏损",
    "高市盈率",
    "低市盈率",
    "高市净率",
    "低市净率",
    "股权分散",
    "股权集中",
    "破增发价股",
    "高质押",
    "高负债",
})
_HOT_CONCEPT_DROP_PREFIXES = ("昨日", "2025", "2026", "2027")
_HOT_CONCEPT_DROP_SUFFIXES = ("板块", "重仓", "Ⅱ", "Ⅲ", "预增", "预减", "扭亏", "首亏")
_HOT_CONCEPT_DROP_CONTAINS = ("中报预", "年报预", "一季报预", "三季报预")


def is_low_value_hot_concept(name: str, industry_names: set[str] | frozenset[str] | None = None) -> bool:
    """热榜概念栏要去掉的低参考标签。industry_names 是东财行业目录，有则一并去掉。"""
    text = str(name or "").strip()
    if not text:
        return True
    if text in _HOT_CONCEPT_DROP_EXACT:
        return True
    if text.endswith("_") or text in SHENWAN_2021_LEVEL1:
        return True
    if industry_names and text in industry_names:
        return True
    if text.startswith(_HOT_CONCEPT_DROP_PREFIXES):
        return True
    if text.endswith(_HOT_CONCEPT_DROP_SUFFIXES):
        return True
    return any(token in text for token in _HOT_CONCEPT_DROP_CONTAINS)


def pick_hot_concepts(
    concepts: list[dict] | None,
    *,
    limit: int = 3,
    industry_names: set[str] | frozenset[str] | None = None,
) -> list[dict]:
    """从个股相关板块里取今日涨幅最高的概念。

    东财 slist 前三条通常是行业分级，先跳过。没有今日涨幅的不参与排序。
    """
    rows = [item for item in (concepts or []) if isinstance(item, dict)]
    if len(rows) >= 3:
        rows = rows[3:]
    picked: list[dict] = []
    seen: set[str] = set()
    ranked: list[dict] = []
    for item in rows:
        name = str(item.get("name") or "").strip()
        pct = item.get("pct")
        if not name or name in seen or is_low_value_hot_concept(name, industry_names):
            continue
        if isinstance(pct, bool) or not isinstance(pct, (int, float)):
            continue
        seen.add(name)
        ranked.append({"name": name, "pct": float(pct), "code": str(item.get("code") or "")})
    ranked.sort(key=lambda item: item["pct"], reverse=True)
    for item in ranked:
        picked.append(item)
        if len(picked) >= max(1, limit):
            break
    return picked


def walk_nodes(node, path: list[str] | None = None):
    path = path or []
    if isinstance(node, list) and node and isinstance(node[0], str) and len(node) >= 3 and isinstance(node[2], str):
        name = node[0]
        if node[2] and "<" not in name:
            yield path + [name], node[2]
        if isinstance(node[1], list):
            for child in node[1]:
                yield from walk_nodes(child, path + [name])
        return
    if isinstance(node, list):
        for child in node:
            yield from walk_nodes(child, path)


# 申万2021一级行业的官方名称。用来核对目录，避免把东财行业或新浪行业当成申万。
SHENWAN_2021_LEVEL1 = frozenset({
    "农林牧渔",
    "基础化工",
    "钢铁",
    "有色金属",
    "电子",
    "家用电器",
    "食品饮料",
    "纺织服饰",
    "轻工制造",
    "医药生物",
    "公用事业",
    "交通运输",
    "房地产",
    "商贸零售",
    "社会服务",
    "综合",
    "建筑材料",
    "建筑装饰",
    "电力设备",
    "国防军工",
    "计算机",
    "传媒",
    "通信",
    "银行",
    "非银金融",
    "汽车",
    "机械设备",
    "煤炭",
    "石油石化",
    "环保",
    "美容护理",
})


SHENWAN_LEVEL1_SOURCE = "申万一级（2021）"
SHENWAN_LEVEL1_NOTE = "申万一级成分涨幅简单平均"
SHENWAN_LEVEL2_SOURCE = "申万二级（2021）"
SHENWAN_LEVEL2_NOTE = "申万二级成分涨幅简单平均"

# 申万代码前三位里，这三组二级不跟一级的前三位相同。
_SW_FAMILY_PARENT = {"421": "420", "461": "460", "721": "720"}
# 2021 版才有的二级名称。用来拒绝东财行业和新浪自有行业。
SHENWAN_2021_LEVEL2_MARKERS = frozenset({
    "电子化学品Ⅱ",
    "化妆品",
    "医疗美容",
    "光伏设备",
    "白酒Ⅱ",
    "IT服务Ⅱ",
})
def is_shenwan_2021_level1(names: set[str]) -> bool:
    if not names or names - SHENWAN_2021_LEVEL1:
        return False
    return len(names & SHENWAN_2021_LEVEL1) >= 28


def shenwan_level1_nodes(catalog_rows: list[dict]) -> list[dict]:
    picked = []
    for row in catalog_rows:
        node_id = str(row.get("id") or "")
        path = str(row.get("path") or "")
        if node_id.startswith("sw1_") and "申万一级" in path:
            picked.append(row)
    names = {str(row.get("name") or "") for row in picked}
    if not is_shenwan_2021_level1(names):
        raise ValueError("板块目录不是申万2021一级")
    return picked


def shenwan_family(node_id: str) -> str | None:
    matched = re.fullmatch(r"sw[12]_(\d{6})", node_id or "")
    if not matched:
        return None
    family = matched.group(1)[:3]
    return _SW_FAMILY_PARENT.get(family, family)


def shenwan_level2_children(catalog_rows: list[dict], parent_id: str) -> list[dict]:
    parent_family = shenwan_family(parent_id)
    if not str(parent_id).startswith("sw1_") or parent_family is None:
        raise ValueError("不是申万一级编号")
    parent = next((
        row for row in catalog_rows
        if row.get("id") == parent_id and "申万一级" in str(row.get("path") or "")
    ), None)
    if parent is None:
        raise ValueError("没有这个申万一级")
    level2 = [
        row for row in catalog_rows
        if str(row.get("id") or "").startswith("sw2_") and "申万二级" in str(row.get("path") or "")
    ]
    names = {str(row.get("name") or "") for row in level2}
    if len(level2) < 120 or not SHENWAN_2021_LEVEL2_MARKERS <= names or names & {"玻璃行业", "次新股", "江苏板块"}:
        raise ValueError("板块目录不是申万2021二级")
    children = [row for row in level2 if shenwan_family(str(row.get("id") or "")) == parent_family]
    if not children:
        raise ValueError("这个申万一级下面没有申万二级")
    return children


def summarize_shenwan_board(node: dict, stocks: list[dict], level: int = 1) -> dict:
    pcts = [stock["pct"] for stock in stocks if stock.get("pct") is not None]
    average = sum(pcts) / len(pcts) if pcts else None
    leader = None
    for stock in stocks:
        if stock.get("pct") is None:
            continue
        if leader is None or stock["pct"] > leader["pct"]:
            leader = stock
    moves = summarize_moves([stock.get("pct") for stock in stocks])
    opens = [stock["vs_open"] for stock in stocks if stock.get("vs_open") is not None]
    amounts = [stock["amount"] for stock in stocks if stock.get("amount") is not None]
    return {
        "id": node.get("id"),
        "name": node.get("name") or "",
        "kind": "industry",
        "count": len(stocks),
        "pct": average,
        "amount": sum(amounts) if amounts else None,
        "leader_code": None if leader is None else leader.get("code"),
        "leader_name": None if leader is None else leader.get("name"),
        "leader_pct": None if leader is None else leader.get("pct"),
        "up": moves["up"],
        "down": moves["down"],
        "flat": moves["flat"],
        "vs_open": median(opens),
        "pinyin": node.get("pinyin") or "",
        "initials": node.get("initials") or "",
        "source": SHENWAN_LEVEL2_SOURCE if level == 2 else SHENWAN_LEVEL1_SOURCE,
        "standard": "申万2021二级" if level == 2 else "申万2021一级",
        "stat_note": SHENWAN_LEVEL2_NOTE if level == 2 else SHENWAN_LEVEL1_NOTE,
        "level": 2 if level == 2 else 1,
    }


def expand_truncated_sw2(label: str, official_names: set[str]) -> str:
    """涨停池行业名经常被截断。只有能唯一对上申万二级全称时才补全。"""
    text = (label or "").strip()
    if not text or not official_names:
        return text
    if text in official_names:
        return text
    matches = [name for name in official_names if name.startswith(text)]
    if len(matches) == 1:
        return matches[0]
    return text


def node_kind(node_id: str) -> str | None:
    if node_id.startswith(("sw1_", "sw2_")):
        return "industry"
    if node_id.startswith(("ths_", "gn_", "chgn_", "cls")):
        return "concept"
    return None


def parse_ths_gn_section(html: str) -> list[dict]:
    """同花顺概念榜隐藏字段 gnSection：cid、指数涨幅、指数代码。"""
    match = re.search(r"id=['\"]gnSection['\"]\s+value='(\{.*?\})'", html, re.S)
    if not match:
        raise ValueError("同花顺概念表里没有 gnSection")
    payload = json.loads(match.group(1))
    if not isinstance(payload, dict):
        raise ValueError("同花顺概念表格式异常")
    rows = []
    seen = set()
    for item in payload.values():
        if not isinstance(item, dict):
            continue
        cid = str(item.get("cid") or "").strip()
        name = str(item.get("platename") or "").strip()
        if not cid.isdigit() or not name or cid in seen:
            continue
        seen.add(cid)
        full, initials = pinyin_keys(name)
        rows.append({
            "id": f"ths_{cid}",
            "cid": cid,
            "platecode": str(item.get("platecode") or "").strip(),
            "name": name,
            "kind": "concept",
            "pct": fnum(item.get("199112")),
            "pinyin": full,
            "initials": initials,
            "source": "同花顺概念",
            "standard": "同花顺概念",
            "stat_note": "同花顺概念指数涨幅",
            "level": None,
        })
    if len(rows) < 40:
        raise ValueError("同花顺概念目录不完整")
    return rows


def parse_ths_stock_concepts(html: str) -> list[dict]:
    """同花顺 F10 概念题材页：这只股票所属概念的 cid 和名称。可为空。"""
    if "概念题材" not in html and "gnName" not in html:
        raise ValueError("不是同花顺概念题材页")
    rows = []
    seen: set[str] = set()
    for match in re.finditer(r"<a\b([^>]*\bcid=\"(\d+)\"[^>]*)>", html, re.I):
        attrs, cid = match.group(1), match.group(2)
        tagged = re.search(r"\btag=\"([^\"]*)\"", attrs)
        name = unescape(tagged.group(1)).strip() if tagged else ""
        if not name or cid in seen:
            continue
        seen.add(cid)
        rows.append({"cid": cid, "name": name})
    return rows


def _name_contains(board_name: str, concept_name: str) -> bool:
    """板块名和概念名互相包含，且较短的一边至少两个字。同名不算包含。"""
    if not board_name or not concept_name or board_name == concept_name:
        return False
    shorter, longer = (board_name, concept_name) if len(board_name) <= len(concept_name) else (concept_name, board_name)
    return len(shorter) >= 2 and shorter in longer


def _board_match_tier(item: dict, board: dict | None) -> int | None:
    """和当前板块的匹配档。0 同名，1 就是正在看的概念，2 名称互相包含。对不上返回 None。"""
    if not board:
        return None
    board_name = str(board.get("name") or "").strip()
    board_id = str(board.get("id") or "").strip()
    name = str(item.get("name") or "").strip()
    concept_id = str(item.get("id") or "").strip()
    if board_name and name == board_name:
        return 0
    if board_id and concept_id and concept_id == board_id:
        return 1
    if _name_contains(board_name, name):
        return 2
    return None


def _theme_tag(item: dict, role: str) -> dict:
    return {"id": item["id"], "name": item["name"], "pct": item["pct"], "role": role}


THEME_TAG_LIMIT = 3

# 指数编制/交易属性/宽泛持股/区域改革类标签：短线辨识度低，降权到最后兜底。
_NOISE_THEME_EXACT = {
    "融资融券",
    "转融券标的",
    "沪股通",
    "深股通",
    "标普道琼斯A股",
    "MSCI概念",
    "富时罗素概念",
    "富时罗素概念股",
    "证金持股",
    "汇金持股",
    "高股息精选",
    "破净股",
    "百元股",
    "昨日涨停",
    "昨日连板",
    "昨日首板",
    "中字头股票",
    "参股新三板",
    "参股券商",
    "参股保险",
    "参股银行",
    "参股期货",
    "新股与次新股",
    "注册制次新股",
    "核准制次新股",
    "国企改革",
    "央企国企改革",
    "地方国企改革",
}
_NOISE_THEME_RE = re.compile(
    r"^(?:同花顺|HS300|上证\d+|深证\d+|沪深\d+|中证\d+|创业板\d+|科创\d+)|(?:国企改革|自贸区)$"
)


def is_noise_theme(name: str) -> bool:
    text = (name or "").strip()
    if not text:
        return True
    return text in _NOISE_THEME_EXACT or bool(_NOISE_THEME_RE.search(text))


def primary_theme(concepts: list[dict], catalog: list[dict], board: dict | None = None) -> dict | None:
    """题材最多给出三条同花顺概念：
    1. 优先从非水标签里选「相关」和「今日最热」，再按今日涨幅补足；
    2. 不足三条（或对不上今日涨幅榜）时，按同花顺 F10 原生核心顺序补足，避免大面积空白；
    3. 指数编制/融资融券/沪深股通等水标签降权，只有该股没有其他核心题材时才用于兜底。
    """
    if not concepts:
        return None
    by_id: dict[str, dict] = {}
    by_name: dict[str, dict] = {}
    for row in catalog or []:
        if not isinstance(row, dict):
            continue
        pct = row.get("pct")
        if isinstance(pct, bool) or not isinstance(pct, (int, float)):
            continue
        node_id = str(row.get("id") or "")
        cid = str(row.get("cid") or "")
        if not cid and node_id.startswith("ths_"):
            cid = node_id.split("_", 1)[1]
        name = str(row.get("name") or "").strip()
        if cid and cid not in by_id:
            by_id[cid] = row
        if name and name not in by_name:
            by_name[name] = row

    resolved_core: list[dict] = []
    resolved_noise: list[dict] = []
    fallback_core: list[dict] = []
    fallback_noise: list[dict] = []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()

    for item in concepts:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("cid") or "").strip()
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        hit = by_id.get(cid) or by_name.get(name)
        if hit is not None:
            concept_id = str(hit.get("id") or (f"ths_{cid}" if cid else ""))
            concept_name = str(hit.get("name") or name).strip()
            if not concept_id or not concept_name or concept_id in seen_ids or concept_name in seen_names:
                continue
            seen_ids.add(concept_id)
            seen_names.add(concept_name)
            entry = {"id": concept_id, "name": concept_name, "pct": float(hit["pct"])}
            # 如果用户当前正停在该概念板块上，即使它属于宽泛标签也不过滤。
            on_this_board = _board_match_tier(entry, board) is not None
            if is_noise_theme(concept_name) and not on_this_board:
                resolved_noise.append(entry)
            else:
                resolved_core.append(entry)
        else:
            concept_id = f"ths_{cid}" if cid else ""
            if (concept_id and concept_id in seen_ids) or name in seen_names:
                continue
            if concept_id:
                seen_ids.add(concept_id)
            seen_names.add(name)
            entry = {"id": concept_id, "name": name, "pct": None}
            on_this_board = _board_match_tier(entry, board) is not None
            if is_noise_theme(name) and not on_this_board:
                fallback_noise.append(entry)
            else:
                fallback_core.append(entry)

    tags: list[dict] = []
    shown_names: set[str] = set()

    def _pick_from_resolved(pool: list[dict]) -> list[dict]:
        ordered = sorted(pool, key=lambda item: item["pct"], reverse=True)
        hot = ordered[0]
        matched = [(_board_match_tier(item, board), item) for item in pool]
        matched = [(tier, item) for tier, item in matched if tier is not None]
        relevant = None
        if matched:
            best = min(tier for tier, _item in matched)
            candidates = [item for tier, item in matched if tier == best]
            candidates.sort(key=lambda item: item["pct"], reverse=True)
            relevant = candidates[0]
        picked: list[dict] = []
        if relevant and relevant["id"] != hot["id"]:
            picked = [_theme_tag(relevant, "relevant"), _theme_tag(hot, "hot")]
        elif relevant:
            picked = [_theme_tag(hot, "both")]
        else:
            picked = [_theme_tag(hot, "hot")]
        picked_ids = {tag["id"] for tag in picked}
        for item in ordered:
            if len(picked) >= THEME_TAG_LIMIT:
                break
            if item["id"] in picked_ids:
                continue
            picked.append(_theme_tag(item, "extra"))
            picked_ids.add(item["id"])
        return picked

    if resolved_core:
        tags = _pick_from_resolved(resolved_core)
        shown_names.update(tag["name"] for tag in tags)

    # 不足三条时，按 F10 原生核心顺序补足非水标签，避免空白或只剩一条。
    if len(tags) < THEME_TAG_LIMIT and fallback_core:
        # 如果还没选出相关标签，先从 fallback_core 里找匹配当前板块的。
        has_relevant = any(tag["role"] in {"relevant", "both"} for tag in tags)
        ordered_fb = list(fallback_core)
        if not has_relevant and board:
            matched_fb = [(_board_match_tier(item, board), i, item) for i, item in enumerate(ordered_fb)]
            matched_fb = [entry for entry in matched_fb if entry[0] is not None]
            if matched_fb:
                matched_fb.sort(key=lambda entry: (entry[0], entry[1]))
                rel_item = matched_fb[0][2]
                ordered_fb = [rel_item] + [item for item in ordered_fb if item is not rel_item]
                tags.insert(0, _theme_tag(rel_item, "relevant"))
                shown_names.add(rel_item["name"])
        for item in ordered_fb:
            if len(tags) >= THEME_TAG_LIMIT:
                break
            if item["name"] in shown_names:
                continue
            tags.append(_theme_tag(item, "extra"))
            shown_names.add(item["name"])

    # 只有在完全没有任何核心题材时，才用降权的水标签兜底。
    if not tags:
        if resolved_noise:
            tags = _pick_from_resolved(resolved_noise)
            shown_names.update(tag["name"] for tag in tags)
        for item in fallback_noise:
            if len(tags) >= THEME_TAG_LIMIT:
                break
            if item["name"] in shown_names:
                continue
            tags.append(_theme_tag(item, "extra"))
            shown_names.add(item["name"])

    if not tags:
        return None

    others: list[dict] = []
    for pool in (
        sorted(resolved_core, key=lambda item: item["pct"], reverse=True),
        fallback_core,
        sorted(resolved_noise, key=lambda item: item["pct"], reverse=True),
        fallback_noise,
    ):
        for item in pool:
            if item["name"] in shown_names:
                continue
            shown_names.add(item["name"])
            others.append({"name": item["name"], "pct": item["pct"]})
    return {"tags": tags, "others": others}


def parse_ths_concept_stocks(html: str) -> tuple[list[dict], int]:
    """同花顺概念成分股分页表。返回 (成分, 总页数)。"""
    rows = []
    seen = set()
    for match in re.finditer(
        r"<tr>\s*<td[^>]*>\d+</td>\s*<td[^>]*>\s*<a[^>]*>(\d{6})</a>\s*</td>\s*<td[^>]*>\s*<a[^>]*>([^<]+)</a>\s*</td>\s*<td[^>]*>[^<]*</td>\s*<td[^>]*>([^<]*)</td>",
        html,
        re.I,
    ):
        code, name, pct_text = match.group(1), match.group(2).strip(), match.group(3)
        if code in seen:
            continue
        seen.add(code)
        rows.append({
            "code": code,
            "name": name,
            "symbol": "",
            "price": None,
            "pct": fnum(pct_text),
            "change": None,
            "open": None,
            "high": None,
            "low": None,
            "prev_close": None,
            "amount": None,
            "turnover": None,
            "float_mv": None,
            "total_mv": None,
            "amplitude": None,
            "vs_open": None,
            "volume_ratio": None,
            "time": "",
            "market": market_of(code),
            "st": is_st_name(name),
        })
    if not rows:
        for code, name in re.findall(
            r"<tr>\s*<td[^>]*>\d+</td>\s*<td[^>]*>\s*<a[^>]*>(\d{6})</a>\s*</td>\s*<td[^>]*>\s*<a[^>]*>([^<]+)</a>",
            html,
            re.I,
        ):
            if code in seen:
                continue
            seen.add(code)
            rows.append({
                "code": code,
                "name": name.strip(),
                "symbol": "",
                "price": None,
                "pct": None,
                "change": None,
                "open": None,
                "high": None,
                "low": None,
                "prev_close": None,
                "amount": None,
                "turnover": None,
                "float_mv": None,
                "total_mv": None,
                "amplitude": None,
                "vs_open": None,
                "volume_ratio": None,
                "time": "",
                "market": market_of(code),
                "st": is_st_name(name),
            })
    pages = [int(value) for value in re.findall(r'page="(\d+)"', html)]
    info = re.search(r"(\d+)\s*/\s*(\d+)", html)
    total_pages = int(info.group(2)) if info else (max(pages) if pages else 1)
    return rows, max(1, total_pages)


MOVE_STRENGTH = {
    "炸板": 100,
    "涨停打开": 95,
    "急速拉升": 80,
    "快速下挫": 75,
    "首次封板": 70,
    "回封": 65,
    "封板涨停": 60,
    "放量": 50,
    "高量比": 40,
    "脱离涨停": 30,
}


def move_strength(item: dict) -> float:
    base = MOVE_STRENGTH.get(str(item.get("kind") or ""), 10)
    pct = item.get("pct")
    boost = abs(pct) if isinstance(pct, (int, float)) else 0.0
    return base + min(boost, 20)


def dedupe_moves(items: list[dict]) -> list[dict]:
    """同一股票只留强度最高的一条；强度相同留更晚出现的。"""
    best: dict[str, dict] = {}
    for item in items:
        code = str(item.get("code") or "")
        if not code:
            continue
        current = best.get(code)
        if current is None or move_strength(item) >= move_strength(current):
            best[code] = item
    ranked = sorted(best.values(), key=move_strength, reverse=True)
    return ranked


OTHER_THEME_GROUP = "其他（独立逻辑）"

_REASON_SPLIT_RE = re.compile(r"[+＋、,，;；/]+")
_REASON_BOILERPLATE_RE = re.compile(
    r"(?:央企|国企|国资|实控|预增|预盈|扭亏|扭盈|定增|募投|创新基金|海外拓展|项目|渠道|概念$)"
)
_CLUSTER_DEMOTE_RE = re.compile(
    r"(?:预增|预盈|扭亏|大湾区|西部大开发|一带一路|振兴东北|长三角|京津冀|雄安新区|海峡两岸|乡村振兴|共同富裕|人民币贬值|横琴新区|新型城镇化|统一大市场)"
)
_REASON_CONCEPT_ALIASES: tuple[tuple[str, str], ...] = (
    ("抗量子", "量子科技"),
    ("量子", "量子科技"),
    ("机器人", "机器人概念"),
    ("稀土", "稀土永磁"),
    ("固态电池", "固态电池"),
    ("钠离子", "钠离子电池"),
    ("磷酸铁锂", "锂电池概念"),
    ("锂电", "锂电池概念"),
    ("AI安全", "网络安全"),
    ("AI安全", "数据安全"),
    ("网络安全", "网络安全"),
    ("数据安全", "数据安全"),
    ("并购重组", "股权转让(并购重组)"),
    ("重组", "股权转让(并购重组)"),
    ("拟收购", "股权转让(并购重组)"),
    ("资产注入", "股权转让(并购重组)"),
    ("股权转让", "股权转让(并购重组)"),
    ("控制权变更", "股权转让(并购重组)"),
    ("光刻机", "光刻机"),
    ("低空经济", "低空经济"),
    ("商业航天", "商业航天"),
    ("算力", "算力租赁"),
    ("信创", "信创"),
    ("电子烟", "新型烟草(电子烟)"),
    ("以纸代塑", "以纸代塑概念"),
    ("熔盐储能", "储能"),
    ("储能", "储能"),
    ("华为", "华为概念"),
)


def _norm_cluster_name(text: str) -> str:
    clean = re.sub(r"\s+", "", str(text or "")).strip()
    for suffix in ("概念股", "概念", "板块", "产业链"):
        if clean.endswith(suffix) and len(clean) > len(suffix) + 1:
            clean = clean[: -len(suffix)]
            break
    return clean.lower()


def build_sw2_to_sw1_map(catalog_rows: list[dict]) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """从板块目录建立「申万二级名 -> (申万一级id, 申万一级名)」与「sw1_id -> sw1_name」。"""
    sw1_by_family: dict[str, tuple[str, str]] = {}
    sw1_by_id: dict[str, str] = {}
    for row in catalog_rows or []:
        node_id = str(row.get("id") or "")
        path = str(row.get("path") or "")
        name = str(row.get("name") or "").strip()
        if node_id.startswith("sw1_") and "申万一级" in path and name:
            family = shenwan_family(node_id)
            if family:
                sw1_by_family[family] = (node_id, name)
            sw1_by_id[node_id] = name
    sw2_to_sw1: dict[str, tuple[str, str]] = {}
    stripped_hits: dict[str, set[tuple[str, str]]] = {}
    for row in catalog_rows or []:
        node_id = str(row.get("id") or "")
        path = str(row.get("path") or "")
        name = str(row.get("name") or "").strip()
        if node_id.startswith("sw2_") and "申万二级" in path and name:
            family = shenwan_family(node_id)
            parent = sw1_by_family.get(family or "")
            if parent:
                sw2_to_sw1[name] = parent
                bare = name.rstrip("Ⅱ").strip()
                if bare and bare != name:
                    stripped_hits.setdefault(bare, set()).add(parent)
    for bare, parents in stripped_hits.items():
        if len(parents) == 1 and bare not in sw2_to_sw1:
            sw2_to_sw1[bare] = next(iter(parents))
    return sw2_to_sw1, sw1_by_id


def cluster_limit_themes(
    rows: list[dict],
    theme_members: dict[str, list[dict]],
    concept_catalog: list[dict],
    *,
    pool_kind: str = "zt",
) -> list[dict]:
    """按当日池内题材共振为涨停/炸板/跌停股分配唯一主线分类。

    - 涨停池：优先把同花顺涨停原因拆词对齐到个股核心概念 / 概念目录，按池内共振家数聚簇；
    - 炸板/跌停池：按个股同花顺 F10 非水核心概念的池内共振聚簇；
    - 最终只有 1 家孤立的组统一收拢到「其他（独立逻辑）」，并在每行保留 theme_label。
    """
    if not rows:
        return []
    cat_by_id: dict[str, dict] = {}
    cat_by_name: dict[str, dict] = {}
    cat_by_norm: dict[str, dict] = {}
    cat_entries: list[dict] = []
    for item in concept_catalog or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name or is_noise_theme(name):
            continue
        node_id = str(item.get("id") or "")
        cid = str(item.get("cid") or "")
        if not cid and node_id.startswith("ths_"):
            cid = node_id.split("_", 1)[1]
        if not node_id and cid:
            node_id = f"ths_{cid}"
        pct = item.get("pct")
        pct_val = float(pct) if isinstance(pct, (int, float)) and not isinstance(pct, bool) else None
        entry = {
            "id": node_id,
            "cid": cid,
            "name": name,
            "norm": _norm_cluster_name(name),
            "pct": pct_val,
            "demoted": bool(_CLUSTER_DEMOTE_RE.search(name)),
        }
        cat_entries.append(entry)
        if cid and cid not in cat_by_id:
            cat_by_id[cid] = entry
        if name not in cat_by_name:
            cat_by_name[name] = entry
        if entry["norm"] and entry["norm"] not in cat_by_norm:
            cat_by_norm[entry["norm"]] = entry

    def _resolve_f10(code: str) -> list[dict]:
        resolved: list[dict] = []
        seen: set[str] = set()
        for raw in theme_members.get(code) or []:
            if not isinstance(raw, dict):
                continue
            cid = str(raw.get("cid") or "").strip()
            name = str(raw.get("name") or "").strip()
            if not name or is_noise_theme(name):
                continue
            hit = cat_by_id.get(cid) or cat_by_name.get(name)
            if hit:
                entry = hit
            else:
                entry = {
                    "id": f"ths_{cid}" if cid else "",
                    "cid": cid,
                    "name": name,
                    "norm": _norm_cluster_name(name),
                    "pct": None,
                    "demoted": bool(_CLUSTER_DEMOTE_RE.search(name)),
                }
            if entry["name"] in seen:
                continue
            seen.add(entry["name"])
            resolved.append(entry)
        return resolved

    def _match_segment(seg: str, f10_list: list[dict]) -> list[dict]:
        seg_norm = _norm_cluster_name(seg)
        if not seg_norm:
            return []
        matched: list[dict] = []
        seen: set[str] = set()

        def add(entry: dict) -> None:
            if entry["name"] not in seen:
                seen.add(entry["name"])
                matched.append(entry)

        # 1. 优先匹配个股自身 F10 核心概念（准确度最高）
        for entry in f10_list:
            enorm = entry["norm"]
            if not enorm:
                continue
            if seg == entry["name"] or seg_norm == enorm:
                add(entry)
            elif len(enorm) >= 2 and enorm in seg_norm:
                add(entry)
            elif len(seg_norm) >= 2 and seg_norm in enorm:
                add(entry)

        # 2. 常见短线简称/语义映射（如「抗量子密码」→「量子科技」、「拟收购」→「股权转让(并购重组)」）
        seg_upper = seg.upper()
        for needle, target_name in _REASON_CONCEPT_ALIASES:
            if (needle.isascii() and needle.upper() in seg_upper) or (not needle.isascii() and needle in seg):
                hit = next((e for e in f10_list if e["name"] == target_name), None) or cat_by_name.get(target_name)
                if hit:
                    add(hit)
                else:
                    add({
                        "id": "",
                        "cid": "",
                        "name": target_name,
                        "norm": _norm_cluster_name(target_name),
                        "pct": None,
                        "demoted": bool(_CLUSTER_DEMOTE_RE.search(target_name)),
                    })

        if matched:
            return matched

        # 3. 回退匹配同花顺概念目录（精确或长关键词包含）
        hit = cat_by_name.get(seg) or cat_by_norm.get(seg_norm)
        if hit:
            add(hit)
            return matched
        for entry in cat_entries:
            enorm = entry["norm"]
            if len(enorm) >= 3 and enorm in seg_norm:
                add(entry)
                if len(matched) >= 2:
                    break
        return matched

    # 为每只股票抽取候选题材列表
    stock_candidates: list[list[dict]] = []
    stock_fallback_label: list[str] = []
    stats: dict[str, dict] = {}

    for row in rows:
        code = str(row.get("code") or "")
        reason = str(row.get("reason") or "").strip()
        boards = int(row.get("boards") or 1)
        f10_list = _resolve_f10(code)
        cands: dict[str, dict] = {}
        first_clean_reason = ""

        if reason:
            segments = [part.strip() for part in _REASON_SPLIT_RE.split(reason) if part.strip()]
            for seg_idx, seg in enumerate(segments):
                if not first_clean_reason and not _REASON_BOILERPLATE_RE.search(seg):
                    first_clean_reason = seg
                hits = _match_segment(seg, f10_list)
                if hits:
                    for hit in hits:
                        name = hit["name"]
                        prev = cands.get(name)
                        if prev is None or (not prev["from_reason"]):
                            cands[name] = {
                                "name": name,
                                "id": hit["id"],
                                "pct": hit["pct"],
                                "demoted": hit["demoted"],
                                "from_reason": True,
                                "seg_rank": seg_idx,
                                "f10_rank": 999,
                            }
                elif 2 <= len(seg) <= 8 and not _REASON_BOILERPLATE_RE.search(seg) and not is_noise_theme(seg):
                    if seg not in cands:
                        cands[seg] = {
                            "name": seg,
                            "id": "",
                            "pct": None,
                            "demoted": bool(_CLUSTER_DEMOTE_RE.search(seg)),
                            "from_reason": True,
                            "seg_rank": seg_idx,
                            "f10_rank": 999,
                        }

        for f10_idx, entry in enumerate(f10_list):
            name = entry["name"]
            if name in cands:
                cands[name]["f10_rank"] = min(cands[name]["f10_rank"], f10_idx)
                if not cands[name]["id"] and entry["id"]:
                    cands[name]["id"] = entry["id"]
                if cands[name]["pct"] is None and entry["pct"] is not None:
                    cands[name]["pct"] = entry["pct"]
            else:
                cands[name] = {
                    "name": name,
                    "id": entry["id"],
                    "pct": entry["pct"],
                    "demoted": entry["demoted"],
                    "from_reason": False,
                    "seg_rank": 999,
                    "f10_rank": f10_idx,
                }

        cand_list = list(cands.values())
        stock_candidates.append(cand_list)

        # 单股自用标签（用于「其他（独立逻辑）」和「按时间」展示）
        reason_cands = [c for c in cand_list if c["from_reason"]]
        reason_cands.sort(key=lambda c: (c["demoted"], c["seg_rank"]))
        if reason_cands:
            stock_fallback_label.append(reason_cands[0]["name"])
        elif first_clean_reason:
            stock_fallback_label.append(first_clean_reason)
        elif f10_list:
            core_f10 = [e for e in f10_list if not e["demoted"]] or f10_list
            stock_fallback_label.append(core_f10[0]["name"])
        else:
            stock_fallback_label.append(str(row.get("sw1_name") or row.get("industry") or ""))

        for cand in cand_list:
            st = stats.setdefault(cand["name"], {
                "name": cand["name"],
                "id": cand["id"],
                "pct": cand["pct"],
                "demoted": cand["demoted"],
                "total": 0,
                "reason_count": 0,
                "max_boards": 0,
            })
            st["total"] += 1
            if cand["from_reason"]:
                st["reason_count"] += 1
            if boards > st["max_boards"]:
                st["max_boards"] = boards
            if not st["id"] and cand["id"]:
                st["id"] = cand["id"]
            if st["pct"] is None and cand["pct"] is not None:
                st["pct"] = cand["pct"]

    def _pct_score(val: float | None) -> float:
        if val is None:
            return -999.0
        return -val if pool_kind == "dt" else val

    # 第一轮：每只股优先选池内共振 >= 2 的最强题材
    assigned: list[dict | None] = []
    for idx, cand_list in enumerate(stock_candidates):
        has_reason = bool(str(rows[idx].get("reason") or "").strip())
        if has_reason:
            # 有涨停原因时，严格按涨停原因命中的题材聚簇，不用无关 F10 概念强行归组。
            tier1 = [
                c for c in cand_list
                if c["from_reason"] and stats[c["name"]]["reason_count"] >= 2
            ]
            if tier1:
                tier1.sort(
                    key=lambda c: (
                        not c["demoted"],
                        c["seg_rank"] == 0,
                        stats[c["name"]]["reason_count"],
                        -c["seg_rank"],
                        stats[c["name"]]["max_boards"],
                        _pct_score(stats[c["name"]]["pct"]),
                    ),
                    reverse=True,
                )
                assigned.append(tier1[0])
            else:
                assigned.append(None)
            continue

        # 炸板/跌停（或无涨停原因的涨停股）：按个股 F10 非水核心概念共振聚簇
        tier2 = [
            c for c in cand_list
            if stats[c["name"]]["total"] >= 2
        ]
        if tier2:
            tier2.sort(
                key=lambda c: (
                    not c["demoted"],
                    stats[c["name"]]["total"],
                    _pct_score(stats[c["name"]]["pct"]),
                    -c["f10_rank"],
                ),
                reverse=True,
            )
            assigned.append(tier2[0])
            continue

        assigned.append(None)

    # 第二轮：把只剩 1 家的组尝试并入已成型的 >=2 家大组，实在归不进则收拢到「其他（独立逻辑）」
    counts: dict[str, int] = {}
    for pick in assigned:
        if pick is not None:
            counts[pick["name"]] = counts.get(pick["name"], 0) + 1
    established = {name for name, cnt in counts.items() if cnt >= 2}

    final_rows: list[dict] = []
    for idx, row in enumerate(rows):
        has_reason = bool(str(row.get("reason") or "").strip())
        pick = assigned[idx]
        if pick is not None and pick["name"] not in established:
            alts = [
                c for c in stock_candidates[idx]
                if c["name"] in established and (not has_reason or c["from_reason"])
            ]
            if alts:
                alts.sort(
                    key=lambda c: (
                        not c["demoted"],
                        counts.get(c["name"], 0),
                        -c["seg_rank"],
                        _pct_score(stats[c["name"]]["pct"]),
                    ),
                    reverse=True,
                )
                pick = alts[0]
            else:
                pick = None

        if pick is not None:
            st = stats[pick["name"]]
            group_name = pick["name"]
            board_id = st["id"] or ""
        else:
            group_name = OTHER_THEME_GROUP
            board_id = ""

        final_rows.append({
            **row,
            "theme_group": group_name,
            "theme_board_id": board_id,
            "theme_label": stock_fallback_label[idx] or group_name,
        })
    return final_rows


def limit_review_tables(zt_rows: list[dict], ladder: list[dict]) -> dict:
    """涨停复盘：按高度、按题材、按行业、按首次封板时间。"""
    def _group_rows(field: str, fallback: str, board_field: str = "") -> list[dict]:
        grouped: dict[str, list[dict]] = {}
        board_ids: dict[str, str] = {}
        for row in zt_rows:
            name = str(row.get(field) or fallback).strip() or fallback
            grouped.setdefault(name, []).append(row)
            if board_field and row.get(board_field) and name not in board_ids:
                board_ids[name] = str(row.get(board_field))
        result = []
        for name, stocks in grouped.items():
            ordered = sorted(
                stocks,
                key=lambda item: (-(item.get("boards") or 0), item.get("first_time") or "99:99"),
            )
            entry = {
                "name": name,
                "count": len(ordered),
                "stocks": [
                    {
                        "code": item.get("code"),
                        "name": item.get("name"),
                        "boards": item.get("boards"),
                        "first_time": item.get("first_time"),
                        "pct": item.get("pct"),
                    }
                    for item in ordered[:12]
                ],
            }
            if board_ids.get(name):
                entry["board_id"] = board_ids[name]
            result.append(entry)
        result.sort(key=lambda item: (item["name"] == OTHER_THEME_GROUP, -item["count"], item["name"]))
        return result

    industry_groups = _group_rows("industry", "未分类")
    theme_groups = _group_rows("theme_group", OTHER_THEME_GROUP, "theme_board_id") if any(row.get("theme_group") for row in zt_rows) else []
    by_time = sorted(
        zt_rows,
        key=lambda item: (item.get("first_time") or "99:99", -(item.get("boards") or 0)),
    )
    return {
        "by_height": [
            {
                "key": group.get("key"),
                "label": group.get("label"),
                "count": group.get("count"),
                "stocks": [
                    {
                        "code": item.get("code"),
                        "name": item.get("name"),
                        "boards": item.get("boards"),
                        "first_time": item.get("first_time"),
                        "industry": item.get("industry"),
                        "pct": item.get("pct"),
                    }
                    for item in (group.get("stocks") or [])[:12]
                ],
            }
            for group in ladder
        ],
        "by_theme": theme_groups[:40],
        "by_industry": industry_groups[:40],
        "by_time": [
            {
                "code": item.get("code"),
                "name": item.get("name"),
                "boards": item.get("boards"),
                "first_time": item.get("first_time"),
                "industry": item.get("industry"),
                "pct": item.get("pct"),
            }
            for item in by_time[:80]
        ],
    }


def parse_node_catalog(payload) -> list[dict]:
    if not isinstance(payload, list):
        raise ValueError("板块目录格式异常")
    rows = []
    seen = set()
    for path, node_id in walk_nodes(payload):
        kind = node_kind(node_id)
        if kind is None or node_id in seen:
            continue
        seen.add(node_id)
        name = path[-1]
        full, initials = pinyin_keys(name)
        rows.append({
            "id": node_id,
            "name": name,
            "kind": kind,
            "path": "/".join(path[-3:]),
            "pinyin": full,
            "initials": initials,
        })
    return rows


def summarize_moves(pcts: list[float | None]) -> dict:
    up = down = flat = 0
    usable = []
    for value in pcts:
        if value is None:
            continue
        usable.append(value)
        if value > 0:
            up += 1
        elif value < 0:
            down += 1
        else:
            flat += 1
    return {"up": up, "down": down, "flat": flat, "counted": up + down + flat}


def median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def ladder_for_members(rows: list[dict], codes: set[str]) -> list[dict]:
    """板块内梯队：只留这个板块成分里的涨停，高度仍按连板数。"""
    return ladder_groups([row for row in rows if row.get("code") in codes])


def ladder_groups(rows: list[dict]) -> list[dict]:
    """按实际连板高度分档：首板 / 2连板 / 3连板 / 4连板 / 5连板…（不再把 4 板及以上揉成一桶）。"""
    buckets: dict[int, list] = {}
    for row in rows:
        try:
            boards = int(row.get("boards") or 1)
        except (TypeError, ValueError):
            boards = 1
        if boards < 1:
            boards = 1
        buckets.setdefault(boards, []).append(row)
    groups = []
    for height in sorted(buckets.keys(), reverse=True):
        stocks = sorted(buckets[height], key=lambda item: item.get("first_time") or "99:99:99")
        if not stocks:
            continue
        label = "首板" if height == 1 else f"{height}连板"
        groups.append({"key": str(height), "label": label, "count": len(stocks), "stocks": stocks})
    return groups
