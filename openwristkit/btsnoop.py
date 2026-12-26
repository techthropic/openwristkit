# SPDX-License-Identifier: AGPL-3.0-or-later
# Bluetooth Classic framing from ZeppOsBtbrSupport.java in Gadgetbridge (commit ed37d5f).
# Copyright (C) 2025-2026 José Rebelo
# Copyright (C) 2026 Techthropic
"""Read what the Zepp app and the watch say to each other, from an Android Bluetooth log (btsnoop_hci.log).

This is how new features are found: do something in Zepp, note the time, and look at what went over the air.
How to record one: docs/adding-features.md. Zepp talks to the watch over Bluetooth Classic (RFCOMM), in frames
`55 cmd seq length payload crc aa`; command 07 carries the same messages this library sends over BLE.
"""

import datetime as dt
import re
import struct
import zlib
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

from .chunks import ENCRYPTED, FIRST, LAST
from .client import HIDDEN

__all__ = ["Message", "files", "messages"]

_EPOCH = 0x00DCDDB30F2F8000  # microseconds from year 0, where btsnoop starts, to 1970


@dataclass
class Message:
    time: dt.datetime
    from_watch: bool
    endpoint: int
    length: int
    encrypted: bool
    data: bytes = field(repr=False)

    def show(self, full: bool = False) -> str:
        if self.endpoint in HIDDEN:
            body = "(hidden: it can carry your Zepp session)"
        elif self.encrypted:
            body = "(encrypted)"
        else:
            body = self.data.hex() if full else self.data[:48].hex()
        return (f"{self.time:%H:%M:%S.%f}"[:12] + f"  {'<-' if self.from_watch else '->'}  {self.endpoint:04x}  "
                f"{self.length:6d} B  {body}")


def _l2cap(log: bytes) -> Iterator[tuple[float, bool, bytes]]:
    """(time, from the watch?, whole L2CAP frame)."""
    if log[:8] != b"btsnoop\0":
        raise ValueError("this is not a btsnoop file")
    i, open_ = 16, {}
    while i + 24 <= len(log):
        _original, n, flags, _drops, ts = struct.unpack_from(">IIIIq", log, i)
        packet = log[i + 24:i + 24 + n]
        i += 24 + n
        if packet[:1] != b"\x02" or len(packet) < 5:  # only ACL data
            continue
        handle, length = struct.unpack_from("<HH", packet, 1)
        key, body = (handle & 0x0FFF, bool(flags & 1)), packet[5:5 + length]
        if (handle >> 12) & 3 in (0, 2):  # first fragment
            if key in open_:
                yield open_[key][0], key[1], bytes(open_[key][1])
            open_[key] = ((ts - _EPOCH) / 1e6, bytearray(body))
        elif key in open_:
            open_[key][1].extend(body)
    for key, (ts, body) in open_.items():
        yield ts, key[1], bytes(body)


def _rfcomm(frame: bytes) -> bytes:
    """L2CAP (length, channel), RFCOMM (address, control, length of 1 or 2 bytes, credits if control is ff), data."""
    if len(frame) < 9:
        return b""
    i = 6
    if frame[i] & 1:
        n, i = frame[i] >> 1, i + 1
    else:
        n, i = (frame[i] >> 1) | (frame[i + 1] << 7), i + 2
    if frame[5] == 0xFF:
        i += 1
    return frame[i:i + n]


def _payloads(log: bytes) -> Iterator[tuple[float, bool, int, bytes]]:
    """(time, from the watch?, Zepp channel, bytes) of every command 07."""
    frames = [(ts, inc, f[2:4], data) for ts, inc, f in _l2cap(log) if (data := _rfcomm(f))]
    starts = Counter((inc, cid) for _, inc, cid, data in frames if data[:1] == b"\x55")
    buffers: dict = {}
    for ts, inc, cid, data in sorted((f for f in frames if starts[f[1], f[2]] >= 1), key=lambda f: f[0]):
        buf = buffers.setdefault((inc, cid), bytearray())
        buf += data
        while (i := buf.find(b"\x55")) >= 0:
            del buf[:i]
            if len(buf) < 8:
                break
            end = 5 + struct.unpack_from("<H", buf, 3)[0]
            if len(buf) < end + 3:
                break
            if buf[end + 2] != 0xAA:
                del buf[:1]
                continue
            if buf[1] == 0x07 and end - 5 >= 5:
                yield ts, inc, struct.unpack_from("<H", buf, 6)[0], bytes(buf[9:end])
            del buf[:end + 3]


def messages(log: bytes) -> Iterator[Message]:
    """Every message, in both directions. Encrypted ones cannot be read: the key only lived in the phone. Their
    endpoint, size and time still say a lot."""
    open_: dict = {}
    for ts, inc, channel, chunk in _payloads(log):
        if chunk[0] != 0x03 or len(chunk) < 5:
            continue
        flags, handle, key = chunk[1], chunk[3], (inc, channel)
        if flags & FIRST and len(chunk) >= 11:
            length, endpoint = struct.unpack_from("<IH", chunk, 5)
            # Android writes local time without saying so
            when = dt.datetime.fromtimestamp(ts, dt.UTC).replace(tzinfo=None)
            open_[key] = (handle, Message(when, inc, endpoint, length, bool(flags & ENCRYPTED), b""), bytearray(chunk[11:]))
        elif key in open_ and open_[key][0] == handle:
            open_[key][2].extend(chunk[5:])
        else:
            continue
        if flags & LAST:
            _handle, m, body = open_.pop(key)
            m.data = bytes(body) if m.encrypted else bytes(body[:m.length])
            yield m


def files(log: bytes) -> Iterator[tuple[str, str, bytes | None]]:
    """(address, file name, contents) of what the phone uploaded: templates, songs, episodes. The contents are None
    if the log does not have all of it or the checksum does not match. The account number is removed."""
    waiting, channel, stream = None, None, bytearray()

    def finish():
        address, name, length, crc = waiting
        out, i = bytearray(), 0
        while i + 5 <= len(stream) and stream[i] == 0x12:
            n = struct.unpack_from("<H", stream, i + 3)[0]
            out += stream[i + 5:i + 5 + n]
            i += 5 + n
        ok = len(out) == length and zlib.crc32(out) == crc
        return re.sub(r"^(sport://\S*?appId=)\d+", r"\1<account>", address), name, bytes(out) if ok else None

    for _ts, inc, ch, data in _payloads(log):
        if inc:
            continue
        # The request can come in a chunk of its own: 11 bytes of header, then `03 session address\0 name\0 length crc`
        m = re.match(rb"\x03.\x00..(?s:.{6})\x03.([a-z_]+://[^\x00]+)\x00([^\x00]*)\x00(.{4})(.{4})", data, re.S)
        if m:
            if waiting:
                yield finish()
            waiting = (m[1].decode(errors="replace"), m[2].decode(errors="replace"), *struct.unpack("<II", m[3] + m[4]))
            channel, stream = None, bytearray()
        elif waiting and (ch == channel or (channel is None and data[0] == 0x12)):
            channel = ch
            stream += data
    if waiting:
        yield finish()
