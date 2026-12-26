# SPDX-License-Identifier: AGPL-3.0-or-later
# Screenshot request ported from ZeppOsAppsService.java in Gadgetbridge (commit ed37d5f).
# Copyright (C) 2023-2024 José Rebelo
# Copyright (C) 2026 Techthropic
"""Messages to the apps on the watch (endpoint 0x00a0): screenshots, and deleting podcast episodes.

The Podcast app deletes an episode with `deleteTask {guid}`, but only while it is open on the watch, and the watch
only announces that it was opened if the client asked for the app list first.
"""

import json
import struct
import time
from dataclasses import dataclass

from .client import Watch
from .transfer import APP_PODCAST, Transfer

__all__ = ["AppMessage", "open_reply", "podcast_delete", "screenshot", "subscribe"]

EP_APPS = 0x00A0
WATCH_PORT, PHONE_PORT = 20, 1002  # what the Podcast app and Zepp use
OPEN, CLOSE, DATA = 1, 2, 4
_LIST_APPS = bytes.fromhex("02010100") + bytes(12)
_API_LEVEL = bytes.fromhex("020105") + bytes(13)
_SCREENSHOT = bytes([0x03, 0x01, 0x01, 0x00]) + bytes(16)
_ENVELOPE = struct.Struct("<6IBB7IBB10x")  # 66 bytes


@dataclass
class AppMessage:
    kind: int
    watch_port: int
    phone_port: int
    app: int
    body: bytes

    @classmethod
    def parse(cls, b: bytes) -> "AppMessage | None":
        """None if it is not a message from an app."""
        if len(b) < 16 or b[0] != 0x01:
            return None
        _flag, _version, kind, wp, pp, app, _extra = struct.unpack_from("<BBHHHII", b)
        return cls(kind, wp, pp, app, b[16:])

    def json(self) -> dict | None:
        """The JSON-RPC message inside a DATA message."""
        if self.kind != DATA or len(self.body) < _ENVELOPE.size:
            return None
        e = _ENVELOPE.unpack_from(self.body)
        return json.loads(self.body[_ENVELOPE.size:_ENVELOPE.size + e[5]]) if e[15] == 2 else None


def _header(kind: int, app: int, watch_port: int = WATCH_PORT) -> bytes:
    return struct.pack("<BBHHHII", 0x01, 0x01, kind, watch_port, PHONE_PORT, app, 0)


def open_reply(m: AppMessage) -> bytes:
    """What Zepp answers when the watch says an app was opened."""
    return _header(OPEN, m.app, m.watch_port) + b"\x01"


def podcast_delete(guid: str, n: int = 0, watch_port: int = WATCH_PORT, clock_ms: int | None = None) -> bytes:
    """`n` numbers the messages of one session."""
    body = json.dumps({"jsonrpc": "hmrpcv1", "method": "deleteTask", "params": {"guid": guid}}, ensure_ascii=False,
                      separators=(",", ":")).encode()
    if clock_ms is None:
        clock_ms = int(time.monotonic() * 1000)
    envelope = _ENVELOPE.pack(10001 + n, 0, 1001 + n, 0, len(body), len(body), 3, 1, clock_ms & 0xFFFFFFFF,
                              0, 0, 0, 0, 0, 0, 2, 0)
    return _header(DATA, APP_PODCAST, watch_port) + envelope + body


async def subscribe(watch: Watch) -> None:
    """Without these two requests the watch does not announce that an app was opened."""
    for request in (_LIST_APPS, _API_LEVEL):
        await watch.send(EP_APPS, request)


async def screenshot(watch: Watch) -> tuple[str, bytes]:
    """What is on the screen right now, as (name, BMP bytes). It changes nothing on the watch."""
    t = Transfer(watch)
    await t.prepare()
    t.need("screenshot")
    await watch.send(EP_APPS, _SCREENSHOT)
    return await t.receive()
