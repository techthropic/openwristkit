# SPDX-License-Identifier: AGPL-3.0-or-later
# Python port of AbstractFetchOperation.java, FetchSportsSummaryOperation.java and FetchSportsDetailsOperation.java
# from Gadgetbridge (commit ed37d5f).
# Copyright (C) 2018-2024 Andreas Shimokawa, Carsten Pfeiffer, Daniele Gobbetti and the Gadgetbridge contributors
# Copyright (C) 2026 Techthropic
"""Download stored data from the watch (endpoint 0x004b, bytes on characteristic 0x0005).

The ack is ALWAYS `03 09`: confirm and KEEP the data on the watch. `03 01` deletes it, and then the phone app
never receives it. This module has no way to send `03 01`, on purpose. Do not add one.
"""

import datetime as dt
import logging
import struct
import zlib

from .client import Watch

__all__ = ["DETAIL", "SUMMARY", "Fetch"]

log = logging.getLogger(__name__)

EP_FETCH = 0x004B
UUID_CONTROL = "00000004-0000-3512-2118-0009af100700"
UUID_DATA = "00000005-0000-3512-2118-0009af100700"
SUMMARY, DETAIL = 0x05, 0x06
_ACK_KEEP = b"\x03\x09"


def encode_time(t: dt.datetime) -> bytes:
    """Minute precision: year u16, month, day, hour, minute, seconds = 0, UTC offset in quarters of an hour."""
    t = t.astimezone()
    return struct.pack("<HBBBBBb", t.year, t.month, t.day, t.hour, t.minute, 0,
                       int(t.utcoffset().total_seconds() // 900))


def decode_time(b: bytes) -> dt.datetime:
    year, month, day, h, m, s, quarters = struct.unpack_from("<HBBBBBb", b)
    return dt.datetime(year, month, day, h, m, s, tzinfo=dt.timezone(dt.timedelta(minutes=15 * quarters)))


class Fetch:
    def __init__(self, watch: Watch):
        self.w = watch
        self._begin()

    def _begin(self) -> None:
        self._buf, self._counter, self._valid = bytearray(), -1, True

    def _on_data(self, _char, data: bytearray) -> None:
        if not self._valid:
            return
        if data[0] != (self._counter + 1) & 0xFF:
            log.error("packet %d arrived, expected %d", data[0], (self._counter + 1) & 0xFF)
            self._valid = False
            return
        self._counter = data[0]
        self._buf += data[1:]

    async def prepare(self) -> None:
        await self.w.ble.start_notify(UUID_DATA, self._on_data)
        if self.w.ble.services.get_characteristic(UUID_CONTROL) is not None:
            # fallback, in case the watch answers on the characteristic instead of the endpoint
            await self.w.ble.start_notify(UUID_CONTROL, lambda _c, d: self.w.push(EP_FETCH, bytes(d)))

    async def _reply(self, command: int, timeout: float) -> bytes:
        while True:
            p = await self.w.receive(EP_FETCH, timeout)
            if len(p) >= 2 and p[0] == 0x10 and p[1] == command:
                return p
            log.info("ignored control message: %s", p.hex())

    async def _ack(self) -> None:
        await self.w.send(EP_FETCH, _ACK_KEEP)
        await self._reply(0x03, 15)

    async def get(self, kind: int, since: dt.datetime, timeout: float = 120) -> tuple[dt.datetime, bytes] | None:
        """The first item of `kind` from `since` on, as (start, bytes), or None if there is nothing."""
        self._begin()
        await self.w.send(EP_FETCH, bytes([0x01, kind]) + encode_time(since))
        p = await self._reply(0x01, 15)
        if p[2] != 0x01:
            raise RuntimeError(f"the watch refused the request: {p.hex()}")
        (expected,) = struct.unpack_from("<I", p, 3)
        try:
            start = decode_time(p[7:])
        except (ValueError, struct.error):
            # During a workout the watch answers with a date of zeros: nothing to download yet
            log.info("the watch gave no start date (workout in progress?)")
            await self._ack()
            return None
        if expected == 0:
            await self._ack()
            return None
        await self.w.send(EP_FETCH, b"\x02")
        p = await self._reply(0x02, timeout)
        data = bytes(self._buf)
        await self._ack()
        if p[2] != 0x01:
            raise RuntimeError(f"the transfer failed: {p.hex()}")
        if not self._valid:
            raise RuntimeError("packets were lost; try again closer to the watch")
        if len(p) >= 7 and struct.unpack_from("<I", p, 3)[0] != zlib.crc32(data):
            raise RuntimeError(f"wrong checksum after {len(data)} bytes; try again")
        return start, data
