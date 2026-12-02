"""同花顺 hexin-v / cookie(v) 加解密（纯 Python，EdgeOne 无 Node 也能用）。

算法与 ths_hexin_v.js 一致，来源 chameleon.1.9.min.js。
"""

from __future__ import annotations

import random
import time

ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
WIDTHS = [4, 4, 4, 4, 1, 1, 1, 3, 2, 2, 2, 2, 2, 2, 2, 4, 2, 1]
_ALPHABET_MAP = {ch: i for i, ch in enumerate(ALPHABET)}


def _b64encode(data: list[int]) -> str:
    out: list[str] = []
    for i in range(0, len(data), 3):
        a = data[i]
        b = data[i + 1] if i + 1 < len(data) else 0
        c = data[i + 2] if i + 2 < len(data) else 0
        tri = (a << 16) | (b << 8) | c
        out.append(ALPHABET[(tri >> 18) & 63])
        out.append(ALPHABET[(tri >> 12) & 63])
        if i + 1 < len(data):
            out.append(ALPHABET[(tri >> 6) & 63])
        if i + 2 < len(data):
            out.append(ALPHABET[tri & 63])
    return "".join(out)


def _checksum(data: list[int]) -> int:
    u = 0
    for n in data:
        u = ((u << 5) - u + n) & 0xFFFFFFFF
    return u & 255


def _compress_xor(raw: list[int], cs: int) -> list[int]:
    out = [3, cs]
    c = cs
    for b in raw:
        out.append(b ^ (c & 255))
        c = (~(131 * c)) & 0xFFFFFFFF
    return out


def _pack(fields: list[int]) -> list[int]:
    raw: list[int] = []
    for i, width in enumerate(WIDTHS):
        value = (fields[i] if i < len(fields) else 0) & 0xFFFFFFFF
        for k in range(width - 1, -1, -1):
            raw.append((value >> (8 * k)) & 255)
    return raw


def encode_hexin_v(fields: list[int]) -> str:
    if len(fields) != len(WIDTHS):
        raise ValueError(f"expected {len(WIDTHS)} fields, got {len(fields)}")
    raw = _pack([int(x) & 0xFFFFFFFF for x in fields])
    cs = _checksum(raw)
    return _b64encode(_compress_xor(raw, cs))


def build_fingerprint(
    *,
    server_time: int | None = None,
    client_time: int | None = None,
    user_agent: str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
) -> list[int]:
    now = int(time.time())
    server = int(server_time if server_time is not None else now)
    client = int(client_time if client_time is not None else now)
    ua_hash = 0
    for ch in user_agent:
        ua_hash = ((ua_hash << 5) - ua_hash + ord(ch)) & 0xFFFFFFFF
    return [
        random.randint(0, 0xFFFFFFFF),
        server,
        client,
        ua_hash,
        1,
        10,
        5,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        3,
    ]


def make_hexin_v(*, server_time: int | None = None, user_agent: str | None = None) -> str:
    fields = build_fingerprint(
        server_time=server_time,
        user_agent=user_agent or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    )
    return encode_hexin_v(fields)
