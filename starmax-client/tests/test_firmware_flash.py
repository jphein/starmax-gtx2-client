"""Firmware-flash SAFETY + transport tests (:mod:`starmax_client.commands.files`, issue #29).

The flasher is DRY-RUN by default and triple-gated: a real transmit needs ``--force-flash`` AND
``RECOVERY_PROVEN`` (#17) AND a CRC-valid image. These tests prove:
  * the default path NEVER transmits (and structurally cannot — no ``_client`` for cli._run);
  * each gate refuses with a distinct exit code;
  * the streaming driver, when reached, sends the ``res.ota`` bulk plane write-WITH-response.

A live flash is NEVER performed — the driver talks only to a fake in-memory client, and
``RECOVERY_PROVEN`` is asserted False so the CLI arm path is gated shut.
"""
from __future__ import annotations

import asyncio
import os
import struct

import pytest

from starmax_client import otafmt
from starmax_client.cli import build_parser
from starmax_client.commands import files
from tests.test_otafmt import build_synth_ota


def _valid_ota() -> bytes:
    return build_synth_ota(b"ZEPHYR-APP-IMAGE-BODY" * 20, trailing_zeros=16)


class FlashFakeClient:
    """Records outbound frames + their response flag. No ``request`` — firmware has no confirm."""

    def __init__(self, mtu: int = 244) -> None:
        self.sent = []
        self.responses = []
        self._mtu_payload = mtu

    async def send_raw(self, frame, response=False):
        self.sent.append(bytes(frame))
        self.responses.append(response)


# =========================================================================== driver mechanics
def test_flash_firmware_streams_res_ota_bulk_plane():
    image = _valid_ota()
    client = FlashFakeClient()
    result = asyncio.run(files.flash_firmware(client, image))
    # order: D3, D1, then all D2, then D4
    assert client.sent[0][0] == 0xD3
    assert client.sent[1][0] == 0xD1
    assert client.sent[-1][0] == 0xD4
    assert all(f[0] == 0xD2 for f in client.sent[2:-1])
    # D1 announces the firmware filename; D4 finalize = crc16/xmodem of the whole image
    assert b"res.ota\x00" in client.sent[1]
    assert struct.unpack_from("<I", client.sent[-1], 3)[0] & 0xFFFF == files.crc16_xmodem(image)
    assert result == {"sent": len(image), "total": len(image), "applied": None}


def test_flash_firmware_uses_write_with_response():
    client = FlashFakeClient()
    asyncio.run(files.flash_firmware(client, _valid_ota()))
    assert client.responses and all(client.responses), \
        "D-plane frames must be sent with response=True (ATT-level pacing, live-proven)"


def test_flash_firmware_refuses_crc_invalid_image():
    b = bytearray(_valid_ota()); b[otafmt.INNER_DATA + 5] ^= 0xFF   # corrupt the inner DATA
    client = FlashFakeClient()
    with pytest.raises(ValueError, match="CRC-invalid"):
        asyncio.run(files.flash_firmware(client, bytes(b)))
    assert client.sent == []                       # refused BEFORE any byte hit the radio


def test_flash_firmware_rejects_non_container():
    client = FlashFakeClient()
    with pytest.raises(otafmt.OtaFormatError):
        asyncio.run(files.flash_firmware(client, b"not an ota image" * 8))
    assert client.sent == []


def test_flash_firmware_guards_fragmenting_mtu():
    client = FlashFakeClient(mtu=100)              # < a full 236-byte D2 frame
    with pytest.raises(RuntimeError, match="fragment"):
        asyncio.run(files.flash_firmware(client, _valid_ota()))
    assert client.sent == []                       # nothing streamed before the guard fired


# =========================================================================== captured-session self-test
# Checkpoints published by lucid-firmware from the captured OTA session
# (captures/fw-complete-20260711-005044-btsnoop_hci.log; docs/firmware-dfu.md §29). They are
# deterministic functions of the PUBLIC stock image — asserting our plan reproduces them proves the
# flasher's D3/D1/D2*/D4 byte-stream is wire-correct with NO watch attached (the offline self-test
# rung). The image lives outside this repo (research tree); skip when it is absent.
_STOCK_OTA = os.path.join(os.path.dirname(__file__), "..", "..", "firmware",
                          "cb05_yhzn01_v1.0.3_20241218_02.ota")
_CAP_D1 = "d100e0c62000e0c620000f7265732e6f746100"      # D1 announce: res.ota, size==field2
_CAP_D4 = "d400000daa0000"                              # D4 finalize: whole-file crc16/xmodem 0xAA0D
_CAP_RUNNING_CRC = {3510: 0xD1F8, 7020: 0xB037, 10530: 0x59BE}  # running CRC at 15/30/45-chunk acks


@pytest.mark.skipif(not os.path.isfile(_STOCK_OTA), reason="stock OTA image not present locally")
def test_wire_stream_matches_captured_fw_session():
    image = open(_STOCK_OTA, "rb").read()
    assert otafmt.parse_ota_image(image).valid              # both CRC-32s + section magic verify
    d3, d1, *d2s, d4 = files.plan_bulk_transfer(files.FILE_FIRMWARE, image)
    assert d3 == files.build_d3_query()
    assert d1.hex() == _CAP_D1                              # exact D1 announce from the capture
    assert d2s[0][:2].hex() == "d200"                       # D2 chunk#0 header (ctr 0)
    assert d2s[0][2:].hex().startswith("faeeebde23bbe6e6")  # ...carries the image from offset 0
    assert d4.hex() == _CAP_D4                              # exact D4 finalize from the capture
    # running CRC-16/XMODEM at the watch's 15-chunk ack windows == the capture's ack CRCs
    for off, want in _CAP_RUNNING_CRC.items():
        assert files.crc16_xmodem(image[:off]) == want, f"running CRC diverges at offset {off}"
    assert sum(len(f) - 2 for f in d2s) == len(image)       # the D2 chunks tile the whole image


# =========================================================================== the hard gates
def test_recovery_proven_is_false_by_default():
    """Guard against an accidental RECOVERY_PROVEN=True landing in a commit before #17."""
    assert files.RECOVERY_PROVEN is False


def _flash_ns(tmp_path, *extra, data=None):
    p = tmp_path / "fw.ota"
    p.write_bytes(_valid_ota() if data is None else data)
    return build_parser().parse_args(["flash-firmware", str(p), *extra])


def test_cli_flash_firmware_has_no_client_default(tmp_path):
    """No ``_client`` attr => cli._run's needs_client is False => the default path NEVER connects."""
    ns = _flash_ns(tmp_path)
    assert not hasattr(ns, "_client")
    assert ns.force_flash is False                 # dry-run by default


def test_cli_flash_firmware_default_is_dry_run(tmp_path, capsys):
    ns = _flash_ns(tmp_path)
    rc = asyncio.run(ns.func(ns))
    out = capsys.readouterr().out
    assert rc == 0
    assert "VALID" in out and "flash plan" in out and "DRY-RUN" in out
    assert "res.ota" in out                        # the plan names the firmware transfer


def test_cli_flash_firmware_force_flash_refused_until_recovery(tmp_path, capsys):
    ns = _flash_ns(tmp_path, "--force-flash")
    rc = asyncio.run(ns.func(ns))
    err = capsys.readouterr().err
    assert rc == 3                                 # recovery-not-proven exit code
    assert "#17" in err and "NOT yet proven" in err


def test_cli_flash_firmware_force_flash_refuses_crc_invalid(tmp_path, capsys):
    b = bytearray(_valid_ota()); b[otafmt.INNER_DATA + 7] ^= 0xFF
    ns = _flash_ns(tmp_path, "--force-flash", data=bytes(b))
    rc = asyncio.run(ns.func(ns))
    err = capsys.readouterr().err
    assert rc == 2                                 # CRC gate fires before the recovery gate
    assert "CRC-invalid" in err


def test_cli_flash_firmware_bad_path_errors():
    ns = build_parser().parse_args(["flash-firmware", "/no/such/file.ota"])
    assert asyncio.run(ns.func(ns)) == 1


def test_cli_flash_firmware_non_container_errors(tmp_path):
    p = tmp_path / "junk.ota"
    p.write_bytes(b"PK\x03\x04 this is a zip, not an ota" * 4)
    ns = build_parser().parse_args(["flash-firmware", str(p)])
    assert asyncio.run(ns.func(ns)) == 1


def test_cli_flash_firmware_arms_when_recovery_proven(tmp_path, monkeypatch, capsys):
    """With #17 gated open AND a connected client injected, the CLI streams the real plan.

    Exercises the arm path end-to-end WITHOUT hardware: RECOVERY_PROVEN is monkeypatched True and a
    fake client is injected as args._client (so the handler uses it and never opens a real link)."""
    monkeypatch.setattr(files, "RECOVERY_PROVEN", True)
    ns = _flash_ns(tmp_path, "--force-flash")
    ns._client = FlashFakeClient()                 # injected 'connected' client -> no real connect
    rc = asyncio.run(ns.func(ns))
    out = capsys.readouterr().out
    assert rc == 0
    assert ns._client.sent[0][0] == 0xD3 and ns._client.sent[-1][0] == 0xD4
    assert all(ns._client.responses)               # streamed write-WITH-response
    assert "reboots" in out and "IMPLICIT" in out  # implicit apply/reboot, no activate frame
