# SPDX-License-Identifier: AGPL-3.0-or-later
# Python port of Huami2021ChunkedEncoder.java and Huami2021ChunkedDecoder.java from Gadgetbridge (commit ed37d5f).
# Copyright (C) 2022-2024 José Rebelo
# Copyright (C) 2026 Techthropic
"""Chunked messages of the "Huami 2021" protocol (characteristics 0x0016 and 0x0017).

Only the Zepp OS variant, where the extended flags are always on. Format: docs/protocol.md.
"""

import logging
import struct
import zlib

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

log = logging.getLogger(__name__)

__all__ = ["Decoder", "Encoder", "aes_ecb", "aes_ecb_decrypt"]

FIRST, LAST, NEEDS_ACK, ENCRYPTED = 0x01, 0x02, 0x04, 0x08


def aes_ecb(data: bytes, key: bytes) -> bytes:
    c = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return c.update(data) + c.finalize()


def aes_ecb_decrypt(data: bytes, key: bytes) -> bytes:
    c = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    return c.update(data) + c.finalize()


def _encrypted_length(length: int) -> int:
    return -(-(length + 8) // 16) * 16  # payload + sequence (4) + CRC32 (4), rounded up to 16


def max_write(mtu: int) -> int:
    return min(512, max(23, mtu) - 3)  # the MTU minus the 3-byte ATT header


class Encoder:
    """Splits an outgoing message into chunks. Keeps the handle and the sequence number."""

    def __init__(self, mtu: int = 23):
        self.mtu = mtu
        self.handle = 0
        self.seq = 0
        self.session_key: bytes | None = None

    def set_encryption(self, seq: int, session_key: bytes) -> None:
        self.seq, self.session_key = seq, session_key

    def chunks(self, endpoint: int, data: bytes, encrypt: bool) -> list[bytes]:
        if encrypt and self.session_key is None:
            raise RuntimeError("cannot encrypt before authenticating")
        self.handle = (self.handle + 1) & 0xFF
        if encrypt:
            key = bytes(b ^ self.handle for b in self.session_key)
            plain = data + struct.pack("<I", self.seq & 0xFFFFFFFF)
            self.seq += 1
            plain += struct.pack("<I", zlib.crc32(plain))
            body = aes_ecb(plain.ljust(_encrypted_length(len(data)), b"\0"), key)
        else:
            body = data

        out, pos, count, header = [], 0, 0, 11
        while pos < len(body):
            n = min(len(body) - pos, max_write(self.mtu) - header)
            flags, extra = ENCRYPTED if encrypt else 0, b""
            if count == 0:
                flags |= FIRST
                extra = struct.pack("<IH", len(data), endpoint)
            if pos + n >= len(body):
                flags |= LAST | NEEDS_ACK
            out.append(bytes([0x03, flags, 0x00, self.handle, count & 0xFF]) + extra + body[pos:pos + n])
            pos += n
            count += 1
            header = 5
        return out


class Decoder:
    """Reassembles incoming messages.

    A chunk identical to the previous one is a copy and is dropped: BlueZ repeats each notification once
    per D-Bus client that is still subscribed. A message that cannot be reassembled raises, and the decoder
    is ready for the next one."""

    def __init__(self):
        self.session_key: bytes | None = None
        self.last_handle = 0
        self.last_count = 0
        self._previous = b""
        self._previous_ack = False
        self._reset()

    def _reset(self) -> None:
        self._handle: int | None = None
        self._endpoint = self._length = self._next = 0
        self._buf = bytearray()

    def ack(self) -> bytes:
        """The ack for the last chunk. It is written to 0x0017, the characteristic we READ from."""
        return bytes([0x04, 0x00, self.last_handle, 0x01, self.last_count])

    def feed(self, chunk: bytes) -> tuple[bool, tuple[int, bytes] | None]:
        """Returns (needs ack, (endpoint, payload) if a message was completed)."""
        if chunk[0] != 0x03:
            raise ValueError(f"not a 2021 chunk: type {chunk[0]:02x}")
        if chunk == self._previous:
            return self._previous_ack, None  # the watch may not have received our ack: repeat it
        if self._handle is not None and chunk[3] != self._handle:
            if not chunk[1] & FIRST:
                return False, None  # Gadgetbridge ignores it too
            log.warning("message %d never finished; continuing with %d", self._handle, chunk[3])
            self._reset()
        self._previous, self._previous_ack = chunk, False
        try:
            needs_ack, message = self._assemble(chunk)
        except Exception:
            self._reset()
            raise
        self._previous_ack = needs_ack
        return needs_ack, message

    def _assemble(self, chunk: bytes) -> tuple[bool, tuple[int, bytes] | None]:
        flags, handle, count = chunk[1], chunk[3], chunk[4]
        self.last_handle, self.last_count = handle, count
        i = 5
        if flags & FIRST:
            self._length, self._endpoint = struct.unpack_from("<IH", chunk, i)
            i += 6
            self._handle, self._next, self._buf = handle, count, bytearray()
        elif self._handle is None:
            raise ValueError(f"chunk {count} of message {handle} arrived without its first chunk")
        if count != self._next:
            raise ValueError(f"got chunk {count} of message {handle}, expected {self._next}")
        self._next = (count + 1) & 0xFF
        self._buf += chunk[i:]
        message = None
        if flags & LAST:
            data = bytes(self._buf)
            if flags & ENCRYPTED:
                if self.session_key is None:
                    raise RuntimeError("got an encrypted message before authenticating")
                data = aes_ecb_decrypt(data, bytes(b ^ handle for b in self.session_key))[:self._length]
            message = (self._endpoint, data)
            self._reset()
        return bool(flags & NEEDS_ACK), message
