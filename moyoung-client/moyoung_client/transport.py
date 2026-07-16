"""BLE transport for MoYoung-v2 / Da Fit watches, built on bleak.

Service ``0xFEEA`` carries the MoYoung command/data protocol. This module handles scanning,
connecting, identity verification, and the three characteristics the face-upload protocol
needs; :mod:`moyoung_client.faceupload` drives the actual transfer sequence through the
:class:`MoyoungClient` (which satisfies the ``faceupload.Uploader`` protocol).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Dict, List, Optional, Tuple

from . import faceupload

log = logging.getLogger("moyoung_client.transport")

# MoYoung command/data service and its characteristics (verified on MOY-ERJ3-2.0.7).
FEEA_SERVICE = "0000feea-0000-1000-8000-00805f9b34fb"
CTRL_CHAR = "0000fee2-0000-1000-8000-00805f9b34fb"    # write-no-resp: start/finish/activate
DATA_CHAR = "0000fee6-0000-1000-8000-00805f9b34fb"    # write-no-resp: image chunks
NOTIFY_CHAR = "0000fee3-0000-1000-8000-00805f9b34fb"  # notify: device acks

# Standard Device Information Service strings we surface in `info`.
DIS = {
    "00002a29-0000-1000-8000-00805f9b34fb": "manufacturer",
    "00002a24-0000-1000-8000-00805f9b34fb": "model",
    "00002a25-0000-1000-8000-00805f9b34fb": "serial",
    "00002a26-0000-1000-8000-00805f9b34fb": "firmware_rev",
    "00002a27-0000-1000-8000-00805f9b34fb": "hardware_rev",
    "00002a28-0000-1000-8000-00805f9b34fb": "software_rev",
}
MANUFACTURER_CHAR = "00002a29-0000-1000-8000-00805f9b34fb"
MOYOUNG_MANUFACTURER = "MOYOUNG-V2"

# BLE write size. These watches negotiate ATT MTU 247 (payload 244), but BlueZ frequently
# reports the default MTU of 23 and rejects larger writes with "Failed to initiate write".
# 244 is safe for the near-universal MTU-247 case; we go higher only if we can confirm the MTU.
SAFE_CHUNK = 244


async def scan(timeout: float = 8.0, feea_only: bool = True
               ) -> List[Tuple[str, str, Optional[int]]]:
    """Scan for advertising watches. Returns [(name, address, rssi), ...].

    MoYoung watches advertise the ``0xFEEA`` service UUID, so ``feea_only`` (default) filters
    to those without needing to connect. Pass ``feea_only=False`` to list every device.
    """
    from bleak import BleakScanner

    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    results: List[Tuple[str, str, Optional[int]]] = []
    for address, (device, adv) in found.items():
        uuids = [u.lower() for u in (adv.service_uuids or [])]
        if feea_only and not any("feea" in u for u in uuids):
            continue
        name = adv.local_name or device.name or ""
        results.append((name, address, getattr(adv, "rssi", None)))
    results.sort(key=lambda r: (r[2] is None, -(r[2] or 0)))
    return results


class MoyoungClient:
    """Async BLE session with a MoYoung-v2 watch.

    Usage::

        async with MoyoungClient(address) as w:
            await w.verify_moyoung()
            await w.upload_face(open("face.bin", "rb").read())
    """

    def __init__(self, address: str, *, connect_timeout: float = 20.0) -> None:
        self.address = address
        self.connect_timeout = connect_timeout
        self._client = None
        self._notifies: "asyncio.Queue[bytes]" = asyncio.Queue()
        self._last_notify = b""
        self._notifying = False

    async def __aenter__(self) -> "MoyoungClient":
        await self.connect()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.disconnect()

    # ---------------------------------------------------------------- lifecycle
    async def connect(self) -> None:
        from bleak import BleakClient

        self._client = BleakClient(self.address, timeout=self.connect_timeout)
        await self._client.connect()
        log.debug("connected to %s", self.address)

    async def disconnect(self) -> None:
        if self._client is not None and self._client.is_connected:
            try:
                if self._notifying:
                    await self._client.stop_notify(NOTIFY_CHAR)
            except Exception:  # noqa: BLE001 — best-effort teardown
                pass
            await self._client.disconnect()

    # ---------------------------------------------------------------- identity / info
    async def read_manufacturer(self) -> str:
        raw = await self._client.read_gatt_char(MANUFACTURER_CHAR)
        return raw.decode("utf-8", "replace").strip("\x00").strip()

    async def verify_moyoung(self) -> str:
        """Raise unless the watch identifies as MOYOUNG-V2. Returns the manufacturer string."""
        man = await self.read_manufacturer()
        if man != MOYOUNG_MANUFACTURER:
            raise RuntimeError(
                f"not a MOYOUNG-V2 device (manufacturer characteristic = {man!r}); "
                "this tool only speaks the MoYoung-v2 protocol")
        return man

    async def read_info(self) -> Dict[str, object]:
        """Read Device Information strings and list GATT service UUIDs."""
        info: Dict[str, object] = {}
        for uuid, key in DIS.items():
            try:
                raw = await self._client.read_gatt_char(uuid)
                info[key] = raw.decode("utf-8", "replace").strip("\x00").strip()
            except Exception:  # noqa: BLE001 — characteristic may be absent
                info[key] = None
        info["services"] = [s.uuid for s in self._client.services]
        return info

    # ---------------------------------------------------------------- notify plumbing
    def _on_notify(self, _char, data: bytearray) -> None:
        b = bytes(data)
        self._last_notify = b
        self._notifies.put_nowait(b)

    async def _ensure_notify(self) -> None:
        if not self._notifying:
            await self._client.start_notify(NOTIFY_CHAR, self._on_notify)
            self._notifying = True

    async def safe_chunk_size(self) -> int:
        """Largest BLE write we can trust. Tries to learn the real MTU; falls back to 244."""
        size = SAFE_CHUNK
        try:
            acquire = getattr(self._client, "_acquire_mtu", None)
            if acquire is not None:
                await acquire()
            mtu = int(getattr(self._client, "mtu_size", 0) or 0)
            if mtu > 23:
                size = max(20, min(mtu - 3, 512))
        except Exception:  # noqa: BLE001 — MTU discovery is best-effort
            pass
        return size

    # ---------------------------------------------------------------- Uploader protocol
    async def write_ctrl(self, data: bytes) -> None:
        await self._client.write_gatt_char(CTRL_CHAR, data, response=False)

    async def write_data(self, data: bytes) -> None:
        await self._client.write_gatt_char(DATA_CHAR, data, response=False)

    async def wait_ack(self, ack: bytes, timeout: float) -> bool:
        """Wait until a notification starting with ``ack`` arrives (or timeout)."""
        if self._last_notify.startswith(ack):
            return True
        loop = asyncio.get_event_loop()
        deadline = loop.time() + timeout
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                return False
            try:
                data = await asyncio.wait_for(self._notifies.get(), remaining)
            except asyncio.TimeoutError:
                return False
            if data.startswith(ack):
                return True

    # ---------------------------------------------------------------- high-level ops
    async def upload_face(self, data: bytes, *, slot: int = faceupload.FACE_SLOT, **kw) -> bool:
        await self._ensure_notify()
        kw.setdefault("chunk_size", await self.safe_chunk_size())
        return await faceupload.upload("face", self, data, slot=slot, **kw)

    async def upload_bg(self, data: bytes, *, slot: int = faceupload.BG_SLOT, **kw) -> bool:
        await self._ensure_notify()
        kw.setdefault("chunk_size", await self.safe_chunk_size())
        return await faceupload.upload("bg", self, data, slot=slot, **kw)
