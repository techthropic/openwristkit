# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""A pretend watch behind the interface of bleak's BleakClient, to run whole conversations without Bluetooth.

It answers as the real one was seen to. It proves the client is consistent, not that a real watch agrees.
"""

import datetime as dt
import json
import os
import struct
import zlib
from types import SimpleNamespace

from openwristkit import apps, client, fetch, transfer
from openwristkit.chunks import Decoder, Encoder, aes_ecb
from openwristkit.ecdh_b163 import public_key, shared_secret

KEY = bytes(range(16))
MAC = "11:22:33:44:55:66"
SERVICES = {0x0000: 0, 0x0082: 0, 0x004B: 0, 0x000D: 0, 0x00A0: 0, 0x003E: 1, 0x004F: 1}


class FakeWatch:
    """The state that survives between connections."""

    def __init__(self, key: bytes = KEY):
        self.key = key
        self.workouts: list[tuple[dt.datetime, bytes, bytes]] = []
        self.songs = {7: "Song A", 9: "Song B"}
        self.free = 1_000_000_000
        self.files: dict[str, tuple[str, bytes]] = {}
        self.partial: dict[int, bytearray] = {}
        self.deleted: list[str] = []
        self.fetch_acks: list[bytes] = []
        self.drop_block: int | None = None  # do not confirm this block, once
        self.repeat = 1  # copies of each notification, as BlueZ does with stale clients
        self.connections = 0
        self.fail_connections = 0
        self.break_waiting = 0  # times the link breaks while the client waits for the Podcast app

    def client(self, device, timeout=0, disconnected_callback=None):
        return FakeBleak(self, device, disconnected_callback)


class FakeBleak:
    mtu_size = 247

    def __init__(self, watch: FakeWatch, device, lost=None):
        self.w, self.device, self.lost = watch, device, lost
        self.handlers, self.enc, self.dec = {}, Encoder(247), Decoder()
        self.upload = None
        self.services = SimpleNamespace(get_characteristic=lambda u: SimpleNamespace(properties=["write-without-response"]))

    async def connect(self):
        self.w.connections += 1
        if self.w.fail_connections:
            self.w.fail_connections -= 1
            raise client.BleakError("not found")

    async def disconnect(self):
        self.handlers.clear()

    async def start_notify(self, uuid, handler):
        self.handlers[uuid] = handler

    async def notify(self, uuid, data: bytes):
        for _ in range(self.w.repeat if uuid == client.UUID_READ else 1):
            r = self.handlers[uuid](None, bytearray(data))
            if hasattr(r, "__await__"):
                await r

    async def reply(self, endpoint: int, data: bytes):
        for c in self.enc.chunks(endpoint, data, bool(SERVICES[endpoint])):
            await self.notify(client.UUID_READ, c)

    async def write_gatt_char(self, uuid, data, response):
        data = bytes(data)
        if uuid == client.UUID_WRITE:
            _ack, message = self.dec.feed(data)
            if message:
                await getattr(self, f"on_{message[0]:04x}")(message[1])
        elif uuid == transfer.UUID_SEND:
            await self.on_block(data)

    async def on_0082(self, p):
        if p[0] == 0x04:
            self.private = os.urandom(23) + b"\x01"
            shared, self.nonce = shared_secret(self.private, p[4:]), os.urandom(16)
            self.session = bytes(shared[8 + i] ^ self.w.key[i] for i in range(16))
            await self.reply(0x0082, b"\x10\x04\x01" + self.nonce + public_key(self.private))
            self.enc.set_encryption(struct.unpack_from("<I", shared)[0], self.session)
            self.dec.session_key = self.session
        else:
            ok = p[1:] == aes_ecb(self.nonce, self.w.key) + aes_ecb(self.nonce, self.session)
            await self.reply(0x0082, b"\x10\x05" + (b"\x01" if ok else b"\x25"))

    async def on_0000(self, _p):
        await self.reply(0x0000, b"\x04" + struct.pack("<H", len(SERVICES)) + b"".join(struct.pack("<HB", *s) for s in SERVICES.items()))

    async def on_004b(self, p):
        if p[0] == 0x01:
            since, kind = fetch.decode_time(p[2:]), p[1]
            item = next((w for w in self.w.workouts if w[0] >= since and (kind == fetch.SUMMARY or w[2])), None)
            self.sending = b"" if item is None else item[1 if kind == fetch.SUMMARY else 2]
            start = fetch.encode_time(since) if item is None else struct.pack("<HBBBBBb", *item[0].timetuple()[:6], 0)
            await self.reply(0x004B, b"\x10\x01\x01" + struct.pack("<I", len(self.sending)) + start)
        elif p[0] == 0x02:
            for n, i in enumerate(range(0, len(self.sending), 243)):
                await self.notify(fetch.UUID_DATA, bytes([n & 0xFF]) + self.sending[i:i + 243])
            await self.reply(0x004B, b"\x10\x02\x01" + struct.pack("<I", zlib.crc32(self.sending)))
        else:
            self.w.fetch_acks.append(p)
            await self.reply(0x004B, b"\x10\x03\x01")

    async def on_000d(self, p):
        if p[0] == 0x01:
            kinds = b"".join(k + b"\0" for k in (b"sport", b"music", b"jsapp", b"screenshot"))
            await self.reply(0x000D, b"\x02\x03" + struct.pack("<HIH", 8192, 8192, 4) + kinds)
        elif p[0] == 0x03:
            url, name, rest = p[2:].split(b"\0", 2)
            length, crc = struct.unpack_from("<II", rest)
            self.upload = (url.decode(), name.decode(), length, crc, self.w.partial.setdefault(crc, bytearray()))
            self.block = bytearray()
            await self.reply(0x000D, bytes([0x04, p[1], 0]) + struct.pack("<I", len(self.upload[4])))

    async def on_block(self, data):
        self.block += data
        n = struct.unpack_from("<H", self.block, 3)[0]
        if len(self.block) < 5 + n:
            return
        flags, index, body, self.block = self.block[1], self.block[2], self.block[5:], bytearray()
        url, name, length, crc, have = self.upload
        have += body
        if self.w.drop_block == index:
            self.w.drop_block = None
            return
        if flags & 2:
            assert len(have) == length and zlib.crc32(have) == crc
            self.w.files[name] = (url, bytes(have))
        await self.notify(transfer.UUID_SEND, bytes([0x13, 0, index, 1]))

    async def on_003e(self, p):
        if p[0] == 0x01:
            await self.reply(0x003E, b"\x02\x02")
        else:
            await self.reply(0x003E, b"\x04\x01\x00" + struct.pack("<IH", self.w.free, 1) + b"jsapp\0" + struct.pack("<I", 5))

    async def on_004f(self, p):
        if p[0] == 0x07:
            last, count = struct.unpack_from("<IH", p, 5)
            page = [(i, t) for i, t in sorted(self.w.songs.items()) if i > last][:1]  # one per page, to exercise paging
            await self.reply(0x004F, b"\x17\x01")
            await self.reply(0x004F, b"\x08\x01" + struct.pack("<IIIH", 0x1000, last, len(self.w.songs), len(page)) + b"".join(
                struct.pack("<IBIIII", i, 1, 0, 0, 0, 0) + t.encode() + b"\0Artist\0\0f.mp3\0" for i, t in page))
        elif p[0] == 0x15:
            for (i,) in struct.iter_unpack("<I", p[3:]):
                self.w.songs.pop(i, None)
            await self.reply(0x004F, b"\x16\x01\x00\x00")

    async def on_00a0(self, p):
        if p == apps._API_LEVEL and self.w.break_waiting:
            self.w.break_waiting -= 1
            self.lost(self)
        elif p == apps._API_LEVEL:  # the person opens the Podcast app right away
            await self.reply(0x00A0, bytes.fromhex("0101010014000000c6dd100000000000c6"))
        elif p == apps._SCREENSHOT:
            image = b"BM" + bytes(range(256)) * 40
            await self.reply(0x000D, b"\x03\x05file://x\0shot.bmp\0" + struct.pack("<II", len(image), zlib.crc32(image)))
            for n, i in enumerate(range(0, len(image), 8192)):
                part = image[i:i + 8192]
                block = bytes([0x12, 2 if i + 8192 >= len(image) else 0, n]) + struct.pack("<H", len(part)) + part
                for j in range(0, len(block), 244):
                    await self.notify(transfer.UUID_RECEIVE, block[j:j + 244])
        elif (m := apps.AppMessage.parse(p)) and m.kind == apps.DATA:
            call = m.json()
            assert call["method"] == "deleteTask"
            self.w.deleted.append(json.dumps(call["params"]["guid"]).strip('"'))
            self.w.free += 1000
