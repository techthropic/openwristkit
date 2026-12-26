# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Pair this computer with the watch, driving bluetoothctl.

The watch refuses the implicit, bond-less pairing BlueZ tries by itself, so this asks for an explicit one. The watch
shows a number: the person accepts it there. The phone keeps its own pairing.
"""

import os
import pty
import re
import select
import time

__all__ = ["pair"]

_ANSI = re.compile(rb"\x1b\[[0-9;]*[A-Za-z]|\x01|\x02")


class _Bluetoothctl:
    def __init__(self):
        pid, self.fd = pty.fork()
        if pid == 0:
            try:
                os.execvp("bluetoothctl", ["bluetoothctl"])
            finally:
                os._exit(127)
        self.pid, self.buf = pid, b""

    def read(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if select.select([self.fd], [], [], 0.2)[0]:
                try:
                    data = os.read(self.fd, 4096)
                except OSError:
                    data = b""
                if not data:
                    raise RuntimeError("bluetoothctl closed: is BlueZ installed and running?")
                self.buf += _ANSI.sub(b"", data)

    def send(self, line: str) -> None:
        os.write(self.fd, line.encode() + b"\n")

    def wait(self, pattern: bytes, seconds: float) -> re.Match | None:
        end = time.monotonic() + seconds
        while True:
            if m := re.search(pattern, self.buf):
                return m
            if time.monotonic() >= end:
                return None
            self.read(0.3)

    def command(self, line: str, answer: bytes) -> None:
        """One at a time: sent in a burst, bluetoothctl loses some."""
        self.buf = b""
        self.send(line)
        if not self.wait(answer, 5):
            raise RuntimeError(f"bluetoothctl did not confirm {line!r}: is Bluetooth on? (rfkill list)")

    def close(self) -> None:
        try:
            self.send("quit")
            time.sleep(0.5)
        except OSError:
            pass
        os.close(self.fd)
        os.waitpid(self.pid, 0)


def pair(mac: str, say=print, numeric: bool = True, again: bool = False) -> None:
    b = _Bluetoothctl()
    try:
        b.read(1)
        b.send(f"info {mac}")
        if b.wait(rb"Bonded: yes", 2) and not again:
            raise RuntimeError("already paired; `owk pair --again` forgets that pairing and makes a new one")
        b.command("pairable on", rb"pairable on succeeded")  # otherwise the pairing leaves no bond
        b.command("agent off", rb"Agent|agent")  # bluetoothctl registers one of its own
        b.command(f"agent {'KeyboardDisplay' if numeric else 'NoInputNoOutput'}", rb"Agent registered")
        b.command("default-agent", rb"Default agent request successful")
        b.send(f"remove {mac}")
        b.read(2)
        b.buf = b""
        say("looking for the watch (Bluetooth off on the phone, or the watch will not show up)")
        b.send("scan le")
        found = b.wait(rb"(NEW|CHG)\] Device " + mac.encode(), 30)
        b.send("scan off")
        b.read(1)
        if not found:
            raise RuntimeError("the watch is not advertising: it is away, or connected to the phone")
        b.buf = b""
        say("asking to pair: accept it on the watch")
        b.send(f"pair {mac}")
        end = time.monotonic() + 60
        while b"Pairing successful" not in b.buf:
            if m := re.search(rb"Confirm passkey (\d+)", b.buf):
                say(f"number: {m[1].decode()}. Accept it on the watch only if it shows the same one")
                b.buf = b.buf.replace(m[0], b"")
                b.send("yes")
            if m := re.search(rb"Failed to pair[^\r\n]*", b.buf):
                raise RuntimeError(m[0].decode())
            if time.monotonic() > end:
                raise RuntimeError("no answer from the watch in 60 seconds")
            b.read(0.5)
        b.send(f"trust {mac}")
        b.read(2)
        b.buf = b""
        b.send(f"info {mac}")
        if not b.wait(rb"Bonded: yes", 5):
            raise RuntimeError("the pairing finished without a bond; try again")
        say("paired")
    finally:
        b.close()
