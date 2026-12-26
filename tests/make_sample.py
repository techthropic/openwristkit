# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Writes examples/sample-workout: an INVENTED 5 km run around a lake in Central Park, in the bytes the watch uses.

Nobody ran it. It is here to try the exporters and the examples without a watch. Usage: python -m tests.make_sample
"""

import datetime as dt
import math
import struct
from pathlib import Path

START = dt.datetime(2026, 1, 10, 12, 0, tzinfo=dt.timezone.utc)
KM = 5
SCALE = 3_000_000


def tlv(tag: int, body: bytes) -> bytes:
    return (tag.to_bytes(2, "big") if tag > 255 else bytes([tag])) + bytes([len(body)]) + body


def varint(v: int) -> bytes:
    out = b""
    while v > 127:
        out, v = out + bytes([v & 127 | 128]), v >> 7
    return out + bytes([v])


def field(n: int, v) -> bytes:
    if isinstance(v, bytes):
        return varint(n << 3 | 2) + varint(len(v)) + v
    if isinstance(v, float):
        return varint(n << 3 | 5) + struct.pack("<f", v)
    return varint(n << 3) + varint(v)


def message(n: int, fields: dict) -> bytes:
    return field(n, b"".join(field(k, v) for k, v in fields.items()))


def pace_at(m: float) -> int:
    return round(330 + 28 * math.sin(m / 390) + 14 * math.sin(m / 130) - 12 * m / 1000)


def position(m: float) -> tuple[float, float]:
    a = -2 * math.pi * m / 2540 + 0.6
    r = 1 + 0.10 * math.sin(3 * a) + 0.05 * math.cos(5 * a)
    return 40.7855 + 0.00315 * r * math.sin(a), -73.9625 + 0.0052 * r * math.cos(a)


def sample() -> tuple[bytes, bytes, dict]:
    t0 = int(START.timestamp() * 1000)
    out, m, t, hr, hrs = bytearray(), 0.0, 0, 95.0, []
    base = None

    def at() -> int:
        """Milliseconds since the last timestamp, writing a new one before the field overflows."""
        nonlocal base
        if base is None or t * 1000 - base > 30_000:
            out.extend(tlv(1, struct.pack("<iq", 0, t0 + t * 1000)))
            base = t * 1000
        return t * 1000 - base

    lap_start, lap_n, paused = 0, 1, False
    out += tlv(4, struct.pack("<hh", 0, 1)) if at() == 0 else b""
    lat, lon = (round(x * SCALE) for x in position(0))
    out += tlv(2, bytes(6) + struct.pack("<ii", lon, lat) + bytes(6))
    while m < KM * 1000:
        pace = pace_at(m)
        o = at()
        nlat, nlon = (round(x * SCALE) for x in position(m))
        out += tlv(3, struct.pack("<hhhh", o, nlon - lon, nlat - lat, 2))
        lat, lon = nlat, nlon
        out += tlv(5, struct.pack("<hhhh", o, round(172 + 6 * math.sin(m / 300)), round(6e6 / pace / 172), pace))
        out += tlv(0x1F09, struct.pack("<hI", o, round(m * 100)))
        out += tlv(7, struct.pack("<hi", o, round((38 + 4 * math.sin(m / 400)) * 100_000)) + b"\0")
        hr += (150 + 12 * math.sin(m / 390) + 3 * m / 1000 - hr) / 25
        hrs.append(round(hr))
        out += tlv(8, struct.pack("<hB", o, round(hr)))
        if m >= lap_n * 1000:
            lap = bytearray(99)
            struct.pack_into("<HBBHHH", lap, 2, lap_n, 0, round(hr), t - lap_start, 65, 1000)
            struct.pack_into("<i", lap, 16, (t - lap_start) * 1000)
            out += tlv(11, bytes(lap))
            lap_start, lap_n = t, lap_n + 1
        if m > 2600 and not paused:
            paused = True
            out += tlv(4, struct.pack("<hh", o, 4))
            t += 40
            out += tlv(4, struct.pack("<hh", at(), 5))
        t += 1
        m += 1000 / pace
    out += tlv(4, struct.pack("<hh", at(), 6))
    limits = [90, 108, 126, 144, 162, 180]
    zones = [sum(1 for x in hrs if lo <= x < hi) for lo, hi in zip([0, *limits], limits, strict=False)]
    summary = b"\x00\x80" + field(1, b"2.1") + message(2, {1: int(START.timestamp()), 12: b"Easy 5 km (sample)"})
    summary += message(3, {1: 1, 2: 0}) + message(4, {1: float(m)}) + message(7, {1: t, 2: t - 40, 3: 40})
    summary += message(10, {1: (t - 40) / m, 2: min(map(pace_at, range(0, 5000, 10))) / 1000})
    summary += message(11, {1: 172 / 60, 2: 178 / 60, 3: 104, 4: round(m / 1.04)})
    summary += message(13, {1: 42 * 200, 2: 34 * 200, 3: 38 * 200, 5: 1600, 6: 1500}) + message(16, {1: 330})
    summary += message(19, {1: round(sum(hrs) / len(hrs)), 2: max(hrs), 3: min(hrs)})
    summary += message(21, {4: 3.1, 5: 0.4, 6: 78, 7: 48, 16: 5})
    summary += message(22, {2: b"".join(map(varint, limits)), 3: b"".join(map(varint, zones))})
    return summary, bytes(out), {"seconds": t, "meters": m, "points": len(hrs)}


if __name__ == "__main__":
    folder = Path(__file__).parent.parent / f"examples/sample-workout/{START:%Y-%m-%dT%H%M%SZ}"
    folder.mkdir(parents=True, exist_ok=True)
    summary, detail, facts = sample()
    (folder / "summary.bin").write_bytes(summary)
    (folder / "detail.bin").write_bytes(detail)
    from openwristkit.sync import decode_folder
    decode_folder(folder)
    print(folder, facts)
