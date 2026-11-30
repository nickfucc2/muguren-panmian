"""交易时段里用相邻快照生成涨速和异动。收盘后不再记新样本。"""

import time
from collections import deque
from datetime import datetime

from app.clock import SH


class Tape:
    def __init__(self) -> None:
        self.samples: dict[str, deque] = {}
        self.boards: dict[str, deque] = {}
        self.events: deque = deque(maxlen=80)
        self.last_emit: dict[tuple[str, str], float] = {}
        self.zt: set[str] = set()
        self.zb: set[str] = set()
        self.pool_ready = False

    def record_stock(self, code: str, name: str, price, pct, amount, volume_ratio, active: bool, now: float | None = None) -> None:
        if not active or price is None or price <= 0:
            return
        now = time.time() if now is None else now
        history = self.samples.setdefault(code, deque(maxlen=24))
        speed = self._speed(history, price, now)
        previous = history[-1] if history else None
        history.append((now, price, pct, amount, volume_ratio))
        if speed is not None and speed >= 1.2:
            self._emit(code, name, "急速拉升", f"近分钟 {speed:+.2f}%", now)
        elif speed is not None and speed <= -1.2:
            self._emit(code, name, "快速下挫", f"近分钟 {speed:+.2f}%", now)
        if previous and volume_ratio is not None and amount is not None and previous[3] is not None:
            prev_ratio = previous[4]
            if volume_ratio >= 3 and (prev_ratio is None or prev_ratio < 2) and amount - previous[3] >= 5e7:
                self._emit(code, name, "放量", f"量比 {volume_ratio:.2f}", now)

    def stock_speed(self, code: str, active: bool) -> float | None:
        if not active:
            return None
        history = self.samples.get(code)
        if not history:
            return None
        current = history[-1]
        older = list(history)[:-1]
        return self._speed(older, current[1], current[0])

    def record_board(self, board_id: str, pct, active: bool, now: float | None = None) -> None:
        if not active or pct is None:
            return
        now = time.time() if now is None else now
        history = self.boards.setdefault(board_id, deque(maxlen=24))
        history.append((now, pct))

    def board_speed(self, board_id: str, active: bool) -> float | None:
        if not active:
            return None
        history = self.boards.get(board_id)
        if not history or len(history) < 2:
            return None
        now, pct = history[-1]
        best = None
        best_dist = 1e9
        for ts, old in list(history)[:-1]:
            age = now - ts
            if 20 <= age <= 120:
                dist = abs(age - 60)
                if dist < best_dist:
                    best_dist = dist
                    best = old
        if best is None:
            return None
        return pct - best

    def note_pools(self, zt_rows: list[dict], zb_rows: list[dict], active: bool, now: float | None = None) -> None:
        now = time.time() if now is None else now
        zt = {row["code"] for row in zt_rows}
        zb = {row["code"] for row in zb_rows}
        names = {row["code"]: row.get("name") or "" for row in list(zt_rows) + list(zb_rows)}
        if not self.pool_ready:
            self.zt = zt
            self.zb = zb
            self.pool_ready = True
            return
        if active:
            for code in zt - self.zt:
                self._emit(code, names.get(code, ""), "首次封板", "新进入涨停池", now)
            for code in (self.zt - zt) & zb:
                self._emit(code, names.get(code, ""), "涨停打开", "转入炸板池", now)
            for code in (self.zt - zt) - zb:
                self._emit(code, names.get(code, ""), "脱离涨停", "已不在涨停池", now)
        self.zt = zt
        self.zb = zb

    def live_events(self) -> list[dict]:
        return list(self.events)

    def _speed(self, history, price, now) -> float | None:
        if not price:
            return None
        best = None
        best_dist = 1e9
        for item in history:
            ts, old = item[0], item[1]
            age = now - ts
            if old and 20 <= age <= 120:
                dist = abs(age - 60)
                if dist < best_dist:
                    best_dist = dist
                    best = old
        if not best:
            return None
        return (price / best - 1) * 100

    def _emit(self, code: str, name: str, kind: str, detail: str, now: float) -> None:
        key = (code, kind)
        if now - self.last_emit.get(key, 0) < 90:
            return
        self.last_emit[key] = now
        self.events.appendleft({
            "code": code,
            "name": name,
            "kind": kind,
            "detail": detail,
            "time": datetime.fromtimestamp(now, SH).strftime("%H:%M:%S"),
            "live": True,
        })
