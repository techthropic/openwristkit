# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Free space (endpoint 0x003e) and music library (0x004f) of the watch.

Formats learned from the Zepp app and then checked against the watch: docs/protocol.md says which is which.
Command `05` of 0x003e erases a whole kind of data. It is not implemented, on purpose.
"""

import struct
from dataclasses import dataclass

from .client import Watch

__all__ = ["Library", "Song"]

EP_STORAGE, EP_MUSIC = 0x003E, 0x004F
ALL_MUSIC = 0x1000


@dataclass
class Song:
    id: int
    title: str
    artist: str
    album: str
    file: str


def _text(b: bytes, i: int) -> tuple[str, int]:
    end = b.index(0, i)
    return b[i:end].decode(errors="replace"), end + 1


def parse_storage(r: bytes, version: int) -> tuple[int, dict[str, int]]:
    """(free bytes, {kind: bytes used})."""
    if r[0] != 0x04 or r[1] != 1 or (version >= 2 and r[2] != 0):
        raise RuntimeError(f"unexpected storage reply: {r[:3].hex()}")
    i = 3 if version >= 2 else 2
    free, n = struct.unpack_from("<IH", r, i)
    i += 6
    kinds = {}
    for _ in range(n):
        name, i = _text(r, i)
        kinds[name] = struct.unpack_from("<I", r, i)[0]
        i += 4
    return free, kinds


def page_request(last_id: int = 0, count: int = 50, playlist: int = ALL_MUSIC) -> bytes:
    return b"\x07" + struct.pack("<IIH", playlist, last_id, count)


def parse_page(r: bytes) -> tuple[int, list[Song]]:
    """(total, songs of this page)."""
    if r[0] != 0x08 or r[1] != 1:
        raise RuntimeError(f"unexpected music reply: {r[:2].hex()}")
    _list, _last, total, n = struct.unpack_from("<IIIH", r, 2)
    i, songs = 16, []
    for _ in range(n):
        (song_id,) = struct.unpack_from("<I", r, i)
        i += 21  # id, codec, duration, size and two dates; the watch leaves duration and size at 0
        texts = []
        for _ in range(4):
            text, i = _text(r, i)
            texts.append(text)
        songs.append(Song(song_id, *texts))
    return total, songs


def delete_request(ids: list[int]) -> bytes:
    return b"\x15" + struct.pack("<H", len(ids)) + b"".join(struct.pack("<I", x) for x in ids)


class Library:
    def __init__(self, watch: Watch):
        self.w = watch
        self._storage_version: int | None = None

    async def _ask(self, endpoint: int, data: bytes, expected: int, timeout: float = 15) -> bytes:
        await self.w.send(endpoint, data)
        while True:  # 0x17, "the library changed", can arrive at any time
            r = await self.w.receive(endpoint, timeout)
            if r[0] == expected:
                return r

    async def storage(self) -> tuple[int, dict[str, int]]:
        if self._storage_version is None:
            self._storage_version = (await self._ask(EP_STORAGE, b"\x01", 0x02))[1]
        return parse_storage(await self._ask(EP_STORAGE, b"\x03", 0x04), self._storage_version)

    async def songs(self) -> list[Song]:
        out: list[Song] = []
        while True:
            total, page = parse_page(await self._ask(EP_MUSIC, page_request(out[-1].id if out else 0), 0x08))
            out += page
            if not page or len(out) >= total:
                return out

    async def delete(self, ids: list[int]) -> None:
        """The reply carries no detail: read `songs` again to know what is really gone."""
        await self._ask(EP_MUSIC, delete_request(ids), 0x16, timeout=30)
