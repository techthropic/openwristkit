# SPDX-License-Identifier: AGPL-3.0-or-later
# Field names from huami.proto in Gadgetbridge (commit ed37d5f), plus a few identified here.
# Copyright (C) 2022-2025 José Rebelo and the Gadgetbridge contributors
# Copyright (C) 2026 Techthropic
"""Minimal protobuf reader, without a compiled schema, for the workout summary (fetch type 0x05).

Unknown fields come out as `field_<n>`, so nothing the watch sends is lost.
"""

import struct

__all__ = ["decode", "named", "parse_summary"]


def _varint(b: bytes, i: int) -> tuple[int, int]:
    v = s = 0
    while True:
        c = b[i]
        i += 1
        v |= (c & 0x7F) << s
        s += 7
        if not c & 0x80:
            return v, i


class _Message(dict):
    """A length-delimited field that also reads as a message. It keeps its bytes: a packed list of numbers
    sometimes looks like a valid message, and then the raw form is the right one."""

    raw = b""


def decode(b: bytes, depth: int = 0) -> dict[int, list]:
    out: dict[int, list] = {}
    i = 0
    while i < len(b):
        key, i = _varint(b, i)
        field, wire = key >> 3, key & 7
        if field == 0:
            raise ValueError("field 0")
        if wire == 0:
            v, i = _varint(b, i)
        elif wire == 1:
            v = struct.unpack_from("<d", b, i)[0]
            i += 8
        elif wire == 5:
            v = struct.unpack_from("<f", b, i)[0]
            i += 4
        elif wire == 2:
            n, i = _varint(b, i)
            v = b[i:i + n]
            if len(v) != n:
                raise ValueError("length beyond the message")
            i += n
            if depth < 6 and v:
                try:
                    m = _Message(decode(v, depth + 1))
                    m.raw = bytes(v)
                    v = m
                except (ValueError, IndexError, struct.error):
                    pass
        else:
            raise ValueError(f"wire type {wire}")
        out.setdefault(field, []).append(v)
    return out


SUMMARY = {
    1: "version", 2: ("location", {1: "startTimestamp", 5: "baseLatitude", 6: "baseLongitude", 7: "baseAltitude",
                                   8: "maxLatitude", 9: "minLatitude", 10: "maxLongitude", 11: "minLongitude",
                                   12: "name"}),
    3: ("type", {1: "type", 2: "ai"}),
    4: ("distance", {1: "distance"}),
    5: ("count", {1: "totalJumps"}),
    7: ("time", {1: "totalDuration", 2: "workoutDuration", 3: "pauseDuration"}),
    9: "swimmingData",
    10: ("pace", {1: "avg", 2: "best"}),
    11: ("steps", {1: "avgCadence", 2: "maxCadence", 3: "avgStride", 4: "steps"}),
    13: ("altitude", {1: "maxAltitude", 2: "minAltitude", 3: "avgAltitude", 4: "totalClimbing", 5: "elevationGain",
                      6: "elevationLoss"}),
    16: ("calories", {1: "calories"}),
    18: ("frequency", {1: "avgFrequency", 2: "maxFrequency"}),
    19: ("heartRate", {1: "avg", 2: "max", 3: "min"}),
    20: ("temperature", {1: "avg", 2: "max", 3: "min"}),
    21: ("trainingEffect", {1: "totalGroups", 2: "maximumSpO2", 3: "minimumSpO2", 4: "aerobicTrainingEffect",
                            5: "anaerobicTrainingEffect", 6: "currentWorkoutLoad", 7: "maximumOxygenUptake",
                            16: "manualRPE"}),
    22: ("heartRateZones", {2: "zoneMax", 3: "zoneTime"}),
    23: ("elevation", {3: "uphillTime", 4: "downhillTime"}),
    42: ("movementEvaluation", {1: "consistency", 2: "stability", 3: "continuity", 4: "rhythm", 5: "speedDecay"}),
    54: "externalSensor",
}
_PACKED, _TEXT = {"zoneMax", "zoneTime"}, {"name", "version"}


def _varints(b: bytes) -> list[int]:
    out, i = [], 0
    while i < len(b):
        v, i = _varint(b, i)
        out.append(v)
    return out


def _raw(v) -> bytes:
    return v.raw if isinstance(v, _Message) else v


def _clean(v):
    if isinstance(v, bytes):
        return v.hex()
    if isinstance(v, int) and v >= 1 << 63:
        return v - (1 << 64)  # a negative int32 travels as a 10-byte varint
    return round(v, 6) if isinstance(v, float) else v


def named(d: dict[int, list], schema: dict | None = None) -> dict:
    out = {}
    for field, values in sorted(d.items()):
        info = (schema or {}).get(field)
        name, sub = info if isinstance(info, tuple) else (info or f"field_{field}", None)
        if name in _PACKED:
            out[name] = [x for v in values for x in (_varints(_raw(v)) if isinstance(v, (bytes, _Message)) else [v])]
            continue
        if name in _TEXT:
            values = [_raw(v).decode(errors="replace") if isinstance(v, (bytes, _Message)) else v for v in values]
        items = [named(v, sub) if isinstance(v, dict) else _clean(v) for v in values]
        out[name] = items[0] if len(items) == 1 else items
    return out


def parse_summary(data: bytes) -> dict:
    """The summary as the watch sends it, with names. The first two bytes are a version."""
    return named(decode(data[2:]), SUMMARY)
