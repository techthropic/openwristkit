# SPDX-License-Identifier: AGPL-3.0-or-later
# Python port of ZeppOsActivityDetailsParser.java from Gadgetbridge (commit ed37d5f), extended with the 103-byte lap.
# Copyright (C) 2022-2025 José Rebelo
# Copyright (C) 2026 Techthropic
"""Second-by-second detail of a Zepp OS workout (fetch type 0x06): records with a tag and a BER length.

Same point semantics as Gadgetbridge: values carry over to the next point, and each change of time closes the
previous one. It also keeps what it does not understand (`unknown`), because that is where new features are found.
"""

import struct
from collections import Counter

__all__ = ["parse_detail"]

TAGS = {1: "timestamp", 2: "gps", 3: "gps_delta", 4: "event", 5: "speed", 7: "altitude", 8: "heart_rate",
        11: "lap", 13: "temperature", 15: "strength_set", 20: "swim", 0x1F09: "distance"}
_LENGTHS = {1: {12}, 2: {20, 28}, 3: {8, 16}, 4: {4}, 5: {8}, 7: {6, 7}, 8: {3}, 11: {99, 103},
            13: {7}, 15: {34}, 20: {31}, 0x1F09: {6}}
_EVENTS = {1: "start", 4: "pause", 5: "resume", 6: "end"}
# Byte 51 of the 103-byte lap: the block of a strength template. Checked against real workouts.
# Other values have not been seen: they come out as None, with the raw number in `block_type`.
_BLOCKS = {1: "warmup", 2: "training", 4: "cooldown", 5: "recover"}
_DEGREES = 3_000_000


def _tag(b: bytes, i: int) -> tuple[int, int]:
    t = b[i]
    i += 1
    if t & 0x1F != 0x1F:
        return t, i
    while i < len(b):
        x = b[i]
        i += 1
        t = (t << 8) | x
        if not x & 0x80:
            break
    return t, i


def _length(b: bytes, i: int) -> tuple[int, int]:
    n = b[i]
    i += 1
    if not n & 0x80:
        return n, i
    k = n & 0x7F
    if not 0 < k <= 4:
        raise ValueError(f"BER length of {k} bytes")
    return int.from_bytes(b[i:i + k], "big"), i + k


class _Parser:
    def __init__(self):
        self.base = self.offset = 0  # ms since the epoch, and ms after it
        self.lon = self.lat = 0
        self.values: dict = {}
        self.segments: list[dict] = [{"paused": False, "points": []}]
        self.laps: list[dict] = []
        self.sets: list[dict] = []
        self.events: list[dict] = []
        self.unknown: Counter = Counter()
        self.samples: dict[str, list[str]] = {}

    def point(self) -> None:
        if self.base == 0:
            return
        p = {"t": round((self.base + self.offset) / 1000) * 1000, **self.values}
        if self.lon or self.lat:
            p.update(lat=self.lat / _DEGREES, lon=self.lon / _DEGREES)
        points = self.segments[-1]["points"]
        if points and points[-1]["t"] == p["t"]:
            points[-1] = p
        else:
            points.append(p)

    def move(self, b: bytes, i: int) -> int:
        self.point()
        (self.offset,) = struct.unpack_from("<h", b, i)
        return i + 2

    def feed(self, tag: int, b: bytes) -> None:
        n = len(b)
        if tag == 1:
            self.point()
            (self.base,) = struct.unpack_from("<q", b, 4)
            self.offset = 0
        elif tag == 2:
            self.lon, self.lat = struct.unpack_from("<ii", b, 6)
        elif tag == 3:
            i = self.move(b, 0)
            dlon, dlat = struct.unpack_from("<hh", b, i)
            if self.lon or self.lat:
                self.lon += dlon
                self.lat += dlat
        elif tag == 4:
            i = self.move(b, 0)
            (code,) = struct.unpack_from("<h", b, i)
            self.events.append({"t": self.base + self.offset, "event": _EVENTS.get(code, f"unknown_{code}")})
            if code in (4, 5):
                self.segments.append({"paused": code == 4, "points": []})
            elif code == 6:
                self.point()
        elif tag == 5:
            i = self.move(b, 0)
            cadence, stride, pace = struct.unpack_from("<hhh", b, i)
            self.values.update(cadence_spm=cadence, stride_cm=stride)
            if pace:
                self.values.update(pace_s_km=pace, speed_m_s=1000 / pace)
        elif tag == 0x1F09:
            i = self.move(b, 0)
            self.values["distance_m"] = struct.unpack_from("<I", b, i)[0] / 100
        elif tag == 7:
            i = self.move(b, 0)
            (alt,) = struct.unpack_from("<i", b, i)
            if n == 7 and alt != -1 and b[i + 4] != 0xFF:
                self.values["altitude_m"] = alt / 100_000
            elif n == 6 and alt != -1:
                self.values["altitude_m"] = alt / 100
        elif tag == 8:
            i = self.move(b, 0)
            self.values["hr"] = b[i]
        elif tag == 13:
            i = self.move(b, 0)
            (self.values["temperature_c"],) = struct.unpack_from("<f", b, i)
        elif tag == 15:
            reps, weight = struct.unpack_from("<H", b, 15)[0], struct.unpack_from("<H", b, 18)[0]
            self.sets.append({"reps": reps, "weight_kg": weight / 10 if weight != 0xFFFF else None})
        elif tag == 11:
            self.laps.append(_lap(b))


def _lap(b: bytes) -> dict:
    number, _kind, hr, pace, kcal, distance = struct.unpack_from("<HBBHHH", b, 2)
    lap = {"number": number, "hr": hr, "pace_s_km": pace, "kcal": kcal, "distance_m": distance,
           "duration_ms": struct.unpack_from("<i", b, 16)[0]}
    if len(b) == 103:  # Zepp OS 6. Gadgetbridge drops these laps.
        lap["block_type"] = b[51]
        lap["block"] = _BLOCKS.get(b[51])
        lap["exercise_id"] = struct.unpack_from("<H", b, 71)[0] or None
        # What the watch counted. Unreliable: it is often not what the person did.
        lap["watch_reps"] = struct.unpack_from("<H", b, 42)[0]
        if lap["block"] == "training":
            # In the unit of the template (5 lb arrives as 50), and the unit is not in the record
            weight = struct.unpack_from("<H", b, 40)[0]
            lap["weight_in_template_unit"] = weight / 10 if weight not in (0, 0xFFFF) else None
    return lap


def parse_detail(data: bytes) -> dict:
    p, i = _Parser(), 0
    while i < len(data):
        tag, i = _tag(data, i)
        n, i = _length(data, i)
        body = data[i:i + n]
        if len(body) != n:
            raise ValueError("the detail is cut short")
        i += n
        if tag in TAGS and n in _LENGTHS[tag]:
            if tag == 20:
                p.unknown["swim (not decoded yet)"] += 1
            p.feed(tag, body)
            continue
        name = f"tag {tag:#x}, {n} bytes"
        p.unknown[name] += 1
        samples = p.samples.setdefault(name, [])
        if len(samples) < 5:
            samples.append(body.hex())
    return {"segments": [s for s in p.segments if s["points"]], "events": p.events, "laps": p.laps,
            "strength_sets": p.sets, "unknown": dict(p.unknown), "unknown_samples": p.samples}
