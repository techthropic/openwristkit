# SPDX-License-Identifier: AGPL-3.0-or-later
# Python port of ZeppOsAuthenticationService.java from Gadgetbridge (commit ed37d5f).
# Copyright (C) 2025 José Rebelo
# Copyright (C) 2026 Techthropic
"""Zepp OS authentication (endpoint 0x0082), without I/O: it only builds and reads messages."""

import os
import struct

from .chunks import aes_ecb
from .ecdh_b163 import public_key, shared_secret

__all__ = ["ENDPOINT", "Authentication", "WrongKey", "parse_key"]

ENDPOINT = 0x0082
_REPLY, _OK, _BAD_KEY = 0x10, 0x01, 0x25
_CMD_PUBLIC, _CMD_SESSION = 0x04, 0x05


class WrongKey(Exception):
    def __init__(self):
        super().__init__("the watch rejected the auth key: it is from another watch, or this one was reset or paired again")


def parse_key(text: str) -> bytes:
    try:
        key = bytes.fromhex(text.strip().lower().removeprefix("0x"))
    except ValueError:
        key = b""
    if len(key) != 16:
        raise ValueError("the auth key is 16 bytes in hex: 32 characters, with or without 0x")
    return key


class Authentication:
    def __init__(self, auth_key: bytes, private: bytes | None = None):
        self.auth_key = auth_key
        self.private = private or os.urandom(24)
        while (public := public_key(self.private)) is None:
            self.private = os.urandom(24)
        self.public = public
        self.seq = 0
        self.session_key: bytes | None = None

    def first_message(self) -> bytes:
        return bytes([_CMD_PUBLIC, 0x02, 0x00, 0x02]) + self.public

    def feed(self, reply: bytes) -> bytes | None:
        """Handles a reply. Returns the next message to send, or None when done."""
        if len(reply) < 3 or reply[0] != _REPLY:
            raise ValueError("unexpected authentication reply")
        if reply[1] == _CMD_PUBLIC:
            if reply[2] != _OK:
                raise RuntimeError(f"the watch rejected our public key (code {reply[2]:02x})")
            nonce, remote = reply[3:19], reply[19:67]
            shared = shared_secret(self.private, remote)
            if shared is None:
                raise RuntimeError("the watch's public key is not on curve B-163")
            self.seq = struct.unpack_from("<I", shared, 0)[0]
            self.session_key = bytes(shared[8 + i] ^ self.auth_key[i] for i in range(16))
            return bytes([_CMD_SESSION]) + aes_ecb(nonce, self.auth_key) + aes_ecb(nonce, self.session_key)
        if reply[1] == _CMD_SESSION:
            if reply[2] == _BAD_KEY:
                raise WrongKey
            if reply[2] != _OK:
                raise RuntimeError(f"the session key failed (code {reply[2]:02x})")
            return None
        raise ValueError(f"unknown authentication command {reply[1]:02x}")
