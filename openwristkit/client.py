# SPDX-License-Identifier: AGPL-3.0-or-later
# Follows the flow of ZeppOsSupport.java and ZeppOsBtleSupport.java from Gadgetbridge (commit ed37d5f).
# Copyright (C) 2022-2026 Daniel Dakhno, José Rebelo, Oleg Vasilev
# Copyright (C) 2026 Techthropic
"""Bluetooth connection to a Zepp OS watch: connect, authenticate and exchange messages by endpoint.

    async with Watch("AA:BB:CC:DD:EE:FF", key) as watch:
        print(watch.services)
"""

import asyncio
import logging
import struct

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError

from .auth import ENDPOINT as EP_AUTH
from .auth import Authentication
from .chunks import Decoder, Encoder

__all__ = ["EP_SERVICES", "Watch", "WatchUnavailable"]

log = logging.getLogger(__name__)

UUID_WRITE = "00000016-0000-3512-2118-0009af100700"
UUID_READ = "00000017-0000-3512-2118-0009af100700"
EP_SERVICES = 0x0000
HIDDEN = {0x0001}  # requests the watch relays through the phone: they carry the Zepp session token in clear


class WatchUnavailable(Exception):
    """Out of range, switched off, held by the phone, or the link dropped while connecting."""


class Watch:
    """`device` is for other bleak backends. By default it uses the local BlueZ adapter and a watch that is
    already paired, without scanning: a watch that BlueZ holds connected does not advertise."""

    def __init__(self, mac: str, auth_key: bytes, adapter: str = "hci0", device: BLEDevice | None = None,
                 timeout: float = 20, attempts: int = 3):
        self.mac = mac.upper()
        self.auth_key = auth_key
        self.adapter = adapter
        self.device = device
        self.timeout = timeout
        self.attempts = attempts
        self.ble: BleakClient | None = None
        self.services: dict[int, bool | None] = {}
        self._start()

    def _start(self) -> None:
        self.encoder, self.decoder = Encoder(), Decoder()
        self._queues: dict[int, asyncio.Queue] = {}
        self._no_response = False
        self._lost = asyncio.Event()

    async def __aenter__(self):
        for n in range(1, self.attempts + 1):
            self._start()
            try:
                await self.connect()
                return self
            except (BleakError, TimeoutError, EOFError, OSError) as e:
                log.info("connection attempt %d of %d failed: %s: %s", n, self.attempts, type(e).__name__, e)
                await self.disconnect()
                if n == self.attempts:
                    raise WatchUnavailable(f"could not connect to the watch ({type(e).__name__}: {e})") from e
            except BaseException:
                await self.disconnect()
                raise
            await asyncio.sleep(2)

    async def __aexit__(self, *exc):
        await self.disconnect()

    async def connect(self) -> None:
        device = self.device
        if device is None:
            path = f"/org/bluez/{self.adapter}/dev_{self.mac.replace(':', '_')}"
            device = BLEDevice(self.mac, None, {"path": path, "props": {}})
        lost = self._lost  # of this attempt: a late notice from an earlier one must not end this one
        self.ble = BleakClient(device, timeout=self.timeout, disconnected_callback=lambda _c: lost.set())
        await self.ble.connect()
        char = self.ble.services.get_characteristic(UUID_WRITE)
        if char is None or self.ble.services.get_characteristic(UUID_READ) is None:
            raise RuntimeError("this device does not have the Zepp OS message characteristics (0016 and 0017)")
        self._no_response = "write-without-response" in char.properties
        try:
            await self.ble._backend._acquire_mtu()  # BlueZ: without this private call bleak stays at 23
        except Exception as e:  # noqa: BLE001  (other backends, other bleak versions: slower, still works)
            log.info("could not ask for a larger MTU: %s", e)
        self.encoder.mtu = self.ble.mtu_size
        await self.ble.start_notify(UUID_READ, self._on_read)
        await self.ble.start_notify(UUID_WRITE, lambda _c, _d: None)  # acks of our own messages
        await self._authenticate()
        await self._list_services()
        log.info("connected: MTU %d, %d services", self.ble.mtu_size, len(self.services))

    async def _authenticate(self) -> None:
        auth = Authentication(self.auth_key)
        await self.send(EP_AUTH, auth.first_message(), encrypt=False)
        reply = auth.feed(await self.receive(EP_AUTH))
        await self.send(EP_AUTH, reply, encrypt=False)
        # Like Gadgetbridge: encryption is set as soon as the watch's public key arrives, before the final OK
        self.encoder.set_encryption(auth.seq, auth.session_key)
        self.decoder.session_key = auth.session_key
        auth.feed(await self.receive(EP_AUTH))

    async def _list_services(self) -> None:
        await self.send(EP_SERVICES, b"\x03", encrypt=False)
        self.services = parse_services(await self.receive(EP_SERVICES))

    async def disconnect(self) -> None:
        # Always, even if the watch is gone: bleak only closes its D-Bus connection here. If it stays open
        # in a long process, BlueZ repeats every notification to every client.
        if self.ble is None:
            return
        ble, self.ble = self.ble, None
        try:
            await asyncio.wait_for(ble.disconnect(), 20)
        except Exception as e:  # noqa: BLE001  (must not hide the caller's own error)
            log.warning("while disconnecting: %s: %s", type(e).__name__, e)

    def _queue(self, endpoint: int) -> asyncio.Queue:
        return self._queues.setdefault(endpoint, asyncio.Queue())

    def push(self, endpoint: int, payload: bytes) -> None:
        self._queue(endpoint).put_nowait(payload)

    async def _on_read(self, _char, data: bytearray) -> None:
        try:
            needs_ack, message = self.decoder.feed(bytes(data))
        except Exception as e:  # noqa: BLE001
            log.warning("dropped a chunk: %s", e)
            return
        if needs_ack and self.ble is not None:
            await self.ble.write_gatt_char(UUID_READ, self.decoder.ack(), response=False)
        if message:
            endpoint, payload = message
            log.debug("<- %04x: %s", endpoint, "(hidden: session token)" if endpoint in HIDDEN else payload.hex())
            self.push(endpoint, payload)

    def encrypted(self, endpoint: int) -> bool:
        """Whether the watch wants this endpoint encrypted. Raises if it does not have it."""
        if endpoint not in self.services:
            raise RuntimeError(f"this watch does not offer endpoint {endpoint:04x}")
        return bool(self.services[endpoint])

    async def send(self, endpoint: int, data: bytes, encrypt: bool | None = None) -> None:
        if encrypt is None:
            encrypt = self.encrypted(endpoint)
        for chunk in self.encoder.chunks(endpoint, data, encrypt):
            await self.ble.write_gatt_char(UUID_WRITE, chunk, response=not self._no_response)

    async def receive(self, endpoint: int, timeout: float = 10) -> bytes:
        """TimeoutError if nothing arrives; BleakError as soon as the link breaks, however long the timeout is."""
        queue = self._queue(endpoint)
        if not queue.empty():
            return queue.get_nowait()
        message, lost = asyncio.ensure_future(queue.get()), asyncio.ensure_future(self._lost.wait())
        try:
            await asyncio.wait({message, lost}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            if message.done():
                return message.result()
            if lost.done():
                raise BleakError("the watch disconnected")
            raise TimeoutError
        finally:
            message.cancel()
            lost.cancel()


def parse_services(reply: bytes) -> dict[int, bool | None]:
    """{endpoint: encrypted?} from the reply to `03` on endpoint 0x0000."""
    if reply[0] != 0x04:
        raise RuntimeError(f"unexpected service list: {reply[:4].hex()}")
    (n,) = struct.unpack_from("<H", reply, 1)
    out = {}
    for i in range(n):
        endpoint, enc = struct.unpack_from("<HB", reply, 3 + 3 * i)
        out[endpoint] = {0: False, 1: True}.get(enc)
    return out
