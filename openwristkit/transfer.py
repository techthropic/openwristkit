# SPDX-License-Identifier: AGPL-3.0-or-later
# Python port of ZeppOsFileTransferService.java and ZeppOsFileTransferV3.java from Gadgetbridge (commit ed37d5f).
# Copyright (C) 2023-2025 José Rebelo
# Copyright (C) 2026 Techthropic
"""Send files to the watch and receive them (endpoint 0x000d, version 3).

Control goes through endpoint 0x000d, data through characteristic 0x0023 in blocks (8192 bytes on the Active 3
Premium), and the watch confirms each block. An upload that breaks can be resumed: reconnect, ask again with the
same length and checksum, and the watch says how much it already has.
"""

import asyncio
import json
import logging
import struct
import zlib
from collections.abc import Callable

from bleak.exc import BleakError

from .chunks import max_write
from .client import Watch, WatchUnavailable

__all__ = ["Transfer", "podcast_url", "send_file"]

log = logging.getLogger(__name__)

EP_FILES = 0x000D
UUID_SEND = "00000023-0000-3512-2118-0009af100700"
UUID_RECEIVE = "00000024-0000-3512-2118-0009af100700"
APP_PODCAST = 1105350  # the Podcast app on the Active 3 Premium
Progress = Callable[[int, int], None]


def upload_request(session: int, url: str, name: str, length: int, crc: int) -> bytes:
    return (bytes([0x03, session & 0xFF]) + url.encode() + b"\0" + name.encode() + b"\0"
            + struct.pack("<II", length, crc) + b"\0\0")


def podcast_url(guid: str, podcast: str, title: str, author: str, duration_s: int, date_iso: str,
                source_url: str = "", source_length: int = 0, source_type: str = "audio/mpeg", image: str = "") -> str:
    """The address the Podcast app takes. Same fields, in the same order, as the Zepp app sends them."""
    params = {"guid": guid, "podcastTitle": podcast, "title": title, "author": author, "duration": duration_s,
              "image": {"url": image}, "pubDate": date_iso,
              "enclosure": {"url": source_url, "length": source_length, "type": source_type}}
    return (f"jsapp://file_transfer?appId={APP_PODCAST}&v=2&params="
            + json.dumps(params, ensure_ascii=False, separators=(",", ":")))


class Transfer:
    def __init__(self, watch: Watch, pause_s: float = 0.01):
        self.w = watch
        # 0x0023 only takes writes without response. On a weak link, writes back to back get lost.
        self.pause_s = pause_s
        self.block = 0
        self.kinds: list[str] = []
        self._acks: asyncio.Queue = asyncio.Queue()
        self._incoming: asyncio.Queue = asyncio.Queue()
        self._session = 0
        self._no_response = False

    async def prepare(self) -> None:
        await self.w.send(EP_FILES, b"\x01")
        version, self.block, self.kinds = parse_capabilities(await self.w.receive(EP_FILES))
        if version != 3:
            raise RuntimeError(f"this watch uses file transfer version {version}; only version 3 is supported")
        char = self.w.ble.services.get_characteristic(UUID_SEND)
        self._no_response = "write-without-response" in char.properties
        await self.w.ble.start_notify(UUID_SEND, lambda _c, d: self._acks.put_nowait(bytes(d)))
        await self.w.ble.start_notify(UUID_RECEIVE, lambda _c, d: self._incoming.put_nowait(bytes(d)))

    def need(self, kind: str) -> None:
        if kind not in self.kinds:
            raise RuntimeError(f"this watch does not accept files of kind {kind!r}, only {', '.join(self.kinds)}")

    async def upload(self, url: str, name: str, data: bytes, progress: Progress | None = None) -> None:
        """If an ack does not arrive it raises TimeoutError. The watch refuses a second request on the same
        connection, so the caller has to reconnect and call again: `send_file` does that."""
        self.need(url.split("://")[0])
        session, self._session = self._session, (self._session + 1) & 0xFF
        await self.w.send(EP_FILES, upload_request(session, url, name, len(data), zlib.crc32(data)))
        p = await self.w.receive(EP_FILES, 15)
        if p[0] != 0x04 or p[1] != session or p[2] != 0:
            raise RuntimeError(f"the watch refused the file: {p.hex()} (no space left?)")
        done = struct.unpack_from("<I", p, 3)[0]  # what it already has from an earlier attempt
        part, index = max_write(self.w.ble.mtu_size), 0
        while done < len(data):
            block = data[done:done + self.block]
            flags = (0x01 if done == 0 else 0) | (0x02 if done + len(block) >= len(data) else 0)
            body = bytes([0x12, flags, index & 0xFF]) + struct.pack("<H", len(block)) + block
            for i in range(0, len(body), part):
                await self.w.ble.write_gatt_char(UUID_SEND, body[i:i + part], response=not self._no_response)
                if self.pause_s:
                    await asyncio.sleep(self.pause_s)
            ack = await asyncio.wait_for(self._acks.get(), 8)
            if ack[0] != 0x13 or ack[1] != 0 or ack[2] != index & 0xFF:
                raise RuntimeError(f"unexpected reply to block {index}: {ack.hex()}")
            done += len(block)
            index += 1
            if progress:
                progress(done, len(data))

    async def receive(self, timeout: float = 30) -> tuple[str, bytes]:
        """Take a file the watch sends (a screenshot). Returns (name, bytes)."""
        async with asyncio.timeout(timeout):
            while (p := await self.w.receive(EP_FILES, timeout))[0] != 0x03:
                pass  # a repeated capabilities reply
        end_url = p.index(0, 2)
        end_name = p.index(0, end_url + 1)
        name = p[end_url + 1:end_name].decode()
        length, crc = struct.unpack_from("<II", p, end_name + 1)
        compressed = p[end_name + 9:end_name + 10] == b"\x01"
        await self.w.send(EP_FILES, bytes([0x04, p[1], 0x00]) + struct.pack("<I", 0) + b"\x01")
        data, index, ack = bytearray(), 0, None
        while True:
            packet = await self._next_block(ack, timeout)
            flags, idx, n = packet[1], packet[2], struct.unpack_from("<H", packet, 3)[0]
            block = bytearray(packet[5:])
            while len(block) < n:
                block += await asyncio.wait_for(self._incoming.get(), timeout)
            repeated = ack is not None and idx == ack[2]  # our ack was lost: send it again
            if not repeated:
                if idx != index & 0xFF:
                    raise RuntimeError(f"block {idx} arrived, expected {index}")
                data += block[:n]
                index += 1
                ack = bytes([0x13, 0x00, idx, 0x01, 0, 0, 0])
            await self.w.ble.write_gatt_char(UUID_RECEIVE, ack, response=False)
            if flags & 0x02 and not repeated:
                break
        out = zlib.decompress(bytes(data)) if compressed else bytes(data)
        if len(out) != length or zlib.crc32(out) != crc:
            raise RuntimeError(f"{name}: got {len(out)} of {length} bytes, or the checksum does not match")
        return name, out

    async def _next_block(self, ack: bytes | None, timeout: float, patience: float = 3) -> bytes:
        async with asyncio.timeout(timeout):
            while True:
                try:
                    return await asyncio.wait_for(self._incoming.get(), patience)
                except TimeoutError:
                    if ack is not None:
                        await self.w.ble.write_gatt_char(UUID_RECEIVE, ack, response=False)


def parse_capabilities(p: bytes) -> tuple[int, int, list[str]]:
    """(version, block size, kinds of file) from the reply to `01`."""
    if p[0] != 0x02:
        raise RuntimeError(f"unexpected file transfer reply: {p[:4].hex()}")
    version, block = p[1], struct.unpack_from("<H", p, 2)[0]
    kinds = []
    if version >= 3:
        _compressed, n = struct.unpack_from("<IH", p, 4)
        i = 10
        for _ in range(n):
            end = p.index(0, i)
            kinds.append(p[i:end].decode())
            i = end + 1
    return version, block, kinds


async def send_file(connect: Callable[[], Watch], url: str, name: str, data: bytes, progress: Progress | None = None,
                    reconnections: int = 10) -> None:
    """Upload, reconnecting and resuming if the link breaks. `connect` returns a new Watch each time."""
    for n in range(reconnections + 1):
        try:
            async with connect() as w:
                t = Transfer(w)
                await t.prepare()
                await t.upload(url, name, data, progress)
                return
        except (TimeoutError, BleakError, WatchUnavailable) as e:
            if n == 0 and isinstance(e, WatchUnavailable):
                raise  # it was never in range
            if n == reconnections:
                raise WatchUnavailable("the upload kept breaking; bring the watch closer") from e
            log.warning("the link broke; reconnecting to resume (%d of %d)", n + 1, reconnections)
        await asyncio.sleep(2)
