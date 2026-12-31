"""A 股交易时段（Asia/Shanghai）。"""

from datetime import datetime
from zoneinfo import ZoneInfo

SH = ZoneInfo("Asia/Shanghai")


def now_sh(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(SH)
    if now.tzinfo is None:
        return now.replace(tzinfo=SH)
    return now.astimezone(SH)


def session_info(now: datetime | None = None) -> dict:
    current = now_sh(now)
    weekday = current.weekday()
    minutes = current.hour * 60 + current.minute
    if weekday >= 5:
        phase, label = "weekend", "周末休市"
    elif minutes < 9 * 60 + 15:
        phase, label = "pre", "盘前"
    elif minutes < 9 * 60 + 30:
        phase, label = "auction", "集合竞价"
    elif minutes < 11 * 60 + 30:
        phase, label = "morning", "上午交易"
    elif minutes < 13 * 60:
        phase, label = "lunch", "午间休市"
    elif minutes < 15 * 60:
        phase, label = "afternoon", "下午交易"
    elif minutes < 15 * 60 + 10:
        phase, label = "post", "收盘整理"
    else:
        phase, label = "closed", "已收盘"

    active = phase in {"auction", "morning", "afternoon"}
    if phase in {"morning", "afternoon"}:
        polls = {"indices": 4, "boards": 30, "stocks": 7, "heavy": 45}
    elif phase == "auction":
        polls = {"indices": 5, "boards": 30, "stocks": 8, "heavy": 45}
    elif phase == "lunch":
        polls = {"indices": 60, "boards": 120, "stocks": 90, "heavy": 120}
    elif phase == "post":
        polls = {"indices": 20, "boards": 60, "stocks": 30, "heavy": 60}
    else:
        polls = {"indices": 180, "boards": 300, "stocks": 300, "heavy": 300}

    return {
        "phase": phase,
        "label": label,
        "active": active,
        "recap_ready": phase in {"post", "closed", "weekend"},
        "polls": polls,
        "now": current.isoformat(timespec="seconds"),
        "tz": "Asia/Shanghai",
    }


def ttl_for(kind: str, info: dict | None = None) -> int:
    current = info or session_info()
    base = int(current["polls"].get(kind, 30))
    if current["active"]:
        return max(2, base - 1)
    return base
