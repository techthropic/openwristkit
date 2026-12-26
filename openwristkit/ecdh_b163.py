# SPDX-License-Identifier: AGPL-3.0-or-later
# Python port of ECDH_B163.java from Gadgetbridge (commit ed37d5f), itself a port of tiny-ECDH-c by kokke (Unlicense).
# Copyright (C) 2022-2024 Andreas Shimokawa
# Copyright (C) 2026 Techthropic
"""ECDH over the binary curve NIST B-163, in the byte layout a Zepp OS watch expects.

Each coordinate is 24 bytes: six 32-bit little-endian words, that is, one little-endian integer.
The public key and the shared secret are the whole point, x || y (48 bytes).

The `cryptography` package dropped binary curves, so elements of GF(2^163) are Python integers here.
This is not constant time. It only protects a session with a watch at arm's length.
"""

__all__ = ["public_key", "shared_secret"]

_DEGREE = 163
_POLY = (1 << 163) | 0xC9  # x^163 + x^7 + x^6 + x^3 + 1
_B = 0x20A601907B8C953CA1481EB10512F78744A3205FD
_GX = 0x3F0EBA16286A2D57EA0991168D4994637E8343E36
_GY = 0x0D51FBC6C71A0094FA2CDD545B11C5C0C797324F1
_ORDER = 0x40000000000000000000292FE77E70C12A4234C33
_BYTES = 24


def _mul(x: int, y: int) -> int:
    z = 0
    while y:
        if y & 1:
            z ^= x
        y >>= 1
        x <<= 1
        if x >> _DEGREE:
            x ^= _POLY
    return z


def _inv(x: int) -> int:
    # Extended Euclid in GF(2)[x], same as gf2field_inv
    u, v, g, z = x, _POLY, 0, 1
    while u != 1:
        i = u.bit_length() - v.bit_length()
        if i < 0:
            u, v, g, z = v, u, z, g
            i = -i
        u ^= v << i
        z ^= g << i
    return z


def _double(x: int, y: int) -> tuple[int, int]:
    if x == 0:
        return 0, 0
    slope = _mul(_inv(x), y) ^ x
    y2 = _mul(x, x)
    x2 = _mul(slope, slope) ^ slope ^ 1
    return x2, y2 ^ _mul(slope ^ 1, x2)


def _add(x1: int, y1: int, x2: int, y2: int) -> tuple[int, int]:
    if x2 == 0 and y2 == 0:
        return x1, y1
    if x1 == 0 and y1 == 0:
        return x2, y2
    if x1 == x2:
        return _double(x1, y1) if y1 == y2 else (0, 0)
    a, b = y1 ^ y2, x1 ^ x2
    c = _mul(_inv(b), a)
    d = _mul(c, c) ^ c ^ b ^ 1
    return d, y1 ^ _mul(x1 ^ d, c) ^ d


def _multiply(x: int, y: int, k: int) -> tuple[int, int]:
    rx, ry = 0, 0
    for i in range(k.bit_length() - 1, -1, -1):
        rx, ry = _double(rx, ry)
        if (k >> i) & 1:
            rx, ry = _add(rx, ry, x, y)
    return rx, ry


def _on_curve(x: int, y: int) -> bool:
    # y^2 + xy = x^3 + x^2 + b
    if x == 0 and y == 0:
        return False
    x2 = _mul(x, x)
    return _mul(x2, x) ^ x2 ^ _B ^ _mul(y, y) == _mul(x, y)


def _scalar(private: bytes) -> int:
    # As the Java does: clear every bit from (degree of the order - 1) up
    return int.from_bytes(private, "little") & ((1 << (_ORDER.bit_length() - 1)) - 1)


def _to_bytes(x: int, y: int) -> bytes:
    return x.to_bytes(_BYTES, "little") + y.to_bytes(_BYTES, "little")


def public_key(private: bytes) -> bytes | None:
    """The 48-byte public key, or None if the private key is too small (as the Java does)."""
    if len(private) != _BYTES:
        raise ValueError("the private key is 24 bytes")
    if int.from_bytes(private, "little").bit_length() < _DEGREE // 2:
        return None
    return _to_bytes(*_multiply(_GX, _GY, _scalar(private)))


def shared_secret(private: bytes, remote_public: bytes) -> bytes | None:
    """The shared point x || y (48 bytes), or None if the remote public key is not on the curve."""
    if len(remote_public) != 2 * _BYTES:
        raise ValueError("the public key is 48 bytes")
    x = int.from_bytes(remote_public[:_BYTES], "little")
    y = int.from_bytes(remote_public[_BYTES:], "little")
    if not _on_curve(x, y):
        return None
    return _to_bytes(*_multiply(x, y, _scalar(private)))
