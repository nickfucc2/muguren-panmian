"""把公开行情原文解析成内部结构。解析失败抛 ValueError，不填猜测值。"""

import json
import re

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
        "first_time": fmt_hms(item.get("fbt")),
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


def board_text(row: dict) -> str | None:
    days = row.get("days")
    count = row.get("count_in_days")
    if isinstance(days, int) and isinstance(count, int) and days > 0 and count > 0:
        return f"{days}天{count}板"
    boards = row.get("boards")
    if isinstance(boards, int) and boards > 0:
        return f"{boards}连板"
    return None


def board_height_label(boards) -> str:
    try:
        value = int(boards or 0)
    except (TypeError, ValueError):
        value = 0
    if value <= 1:
        return "首板"
    if value == 2:
        return "二板"
    if value == 3:
        return "三板"
    if value == 4:
        return "四板"
    return f"{value}板"


def limit_shape(row: dict) -> str | None:
    """一字/T字是公开池字段上的启发式推断，不是交易所官方标记。"""
    first = str(row.get("first_time") or "")
    broken = row.get("broken")
    try:
        broken_n = int(broken) if broken is not None else 0
    except (TypeError, ValueError):
        broken_n = 0
    if first.startswith("09:25") and broken_n <= 0:
        return "yizi"
    if broken_n > 0:
        return "t"
    return None


def enrich_limit_row(row: dict) -> dict:
    return {
        **row,
        "board_label": board_height_label(row.get("boards")),
        "shape": limit_shape(row),
        "shape_note": "推断" if limit_shape(row) else None,
    }


def wind_focus(zt_rows: list[dict], *, zt_total: int | None, zb_total: int | None, promoted: int | None, yesterday_total: int | None) -> dict:
    """涨停风口：按申万二级聚类，不含催化剂/个股理由。"""
    enriched = [enrich_limit_row(row) for row in zt_rows]
    grouped: dict[str, list[dict]] = {}
    for row in enriched:
        name = str(row.get("industry") or "未分类").strip() or "未分类"
        grouped.setdefault(name, []).append(row)
    cards = []
    for name, stocks in grouped.items():
        ordered = sorted(
            stocks,
            key=lambda item: (-(item.get("boards") or 0), item.get("first_time") or "99:99:99"),
        )
        max_boards = max((item.get("boards") or 0) for item in ordered) if ordered else 0
        cards.append({
            "name": name,
            "count": len(ordered),
            "max_boards": max_boards,
            "max_label": board_height_label(max_boards) if ordered else "—",
            "stocks": [
                {
                    "code": item.get("code"),
                    "name": item.get("name"),
                    "boards": item.get("boards"),
                    "board_label": item.get("board_label"),
                    "first_time": item.get("first_time"),
                    "pct": item.get("pct"),
                    "shape": item.get("shape"),
                    "broken": item.get("broken"),
                }
                for item in ordered
            ],
        })
    cards.sort(key=lambda item: (-item["count"], -(item["max_boards"] or 0), item["name"]))
    broken_rate = None
    if zt_total is not None and zb_total is not None and (zt_total + zb_total) > 0:
        broken_rate = round(zb_total / (zt_total + zb_total) * 100, 2)
    promotion_rate = None
    if promoted is not None and yesterday_total and yesterday_total > 0:
        promotion_rate = round(promoted / yesterday_total * 100, 2)
    ladder = ladder_groups(enriched)
    return {
        "summary": {
            "zt_count": zt_total if zt_total is not None else len(enriched),
            "zb_count": zb_total,
            "broken_rate": broken_rate,
            "promotion_rate": promotion_rate,
            "promoted": promoted,
            "yesterday_zt": yesterday_total,
            "auction_pct": None,
        },
        "cards": cards,
        "ladder": ladder,
        "note": (
            "按涨停池申万二级聚成风口卡片，盘中随涨停池刷新。"
            "一字/T字由首封时间与炸板次数推断，不是官方标记。"
            "晋级率=今日仍涨停且昨连板≥1的股票 / 昨涨停家数。"
            "公开源没有板块催化剂和个股涨停理由，这里不编。"
            "总竞价涨幅暂无稳定公开汇总，留空。"
        ),
    }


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
# 2021 版三级才有的名称。用来确认目录不是新浪自有行业。
SHENWAN_2021_LEVEL3_MARKERS = frozenset({
    "铜",
    "铝",
    "黄金",
    "锂",
    "磁性材料",
    "医美服务",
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


def shenwan_level3_nodes(catalog_rows: list[dict]) -> list[dict]:
    picked = []
    for row in catalog_rows:
        node_id = str(row.get("id") or "")
        path = str(row.get("path") or "")
        if node_id.startswith("sw3_") and "申万三级" in path:
            picked.append(row)
    names = {str(row.get("name") or "") for row in picked}
    if (
        not 280 <= len(picked) <= 380
        or not SHENWAN_2021_LEVEL3_MARKERS <= names
        or "玻璃行业" in names
    ):
        raise ValueError("板块目录不是申万2021三级")
    return picked


def shenwan_family(node_id: str) -> str | None:
    matched = re.fullmatch(r"sw[123]_(\d{6})", node_id or "")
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
    if node_id.startswith(("sw1_", "sw2_", "sw3_")):
        return "industry"
    if node_id.startswith(("ths_", "gn_", "chgn_")):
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


def limit_review_tables(zt_rows: list[dict], ladder: list[dict]) -> dict:
    """涨停复盘：按高度、按行业、按首次封板时间。"""
    by_industry: dict[str, list[dict]] = {}
    for row in zt_rows:
        name = str(row.get("industry") or "未分类").strip() or "未分类"
        by_industry.setdefault(name, []).append(row)
    industry_groups = []
    for name, stocks in by_industry.items():
        ordered = sorted(
            stocks,
            key=lambda item: (-(item.get("boards") or 0), item.get("first_time") or "99:99"),
        )
        industry_groups.append({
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
        })
    industry_groups.sort(key=lambda item: (-item["count"], item["name"]))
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
    buckets: dict[str, list] = {"4": [], "3": [], "2": [], "1": []}
    labels = {"4": "4连板及以上", "3": "3连板", "2": "2连板", "1": "首板"}
    for row in rows:
        boards = row.get("boards") or 1
        key = "4" if boards >= 4 else str(boards if boards in {1, 2, 3} else 1)
        buckets[key].append(row)
    groups = []
    for key in ("4", "3", "2", "1"):
        stocks = sorted(buckets[key], key=lambda item: item.get("first_time") or "99:99:99")
        if not stocks:
            continue
        groups.append({"key": key, "label": labels[key], "count": len(stocks), "stocks": stocks})
    return groups
