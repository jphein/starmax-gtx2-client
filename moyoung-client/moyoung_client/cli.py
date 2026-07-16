"""Command-line interface for moyoung_client.

Offline commands (no watch needed): ``list-fields``, ``inspect``.
On-watch commands: ``scan``, ``info``, ``upload-face``, ``upload-bg``.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from typing import Optional

from . import facefmt


# ----------------------------------------------------------------- address helper
async def _resolve_address(args) -> Optional[str]:
    from .transport import scan
    if args.address:
        return args.address
    print("No --address given; scanning for MoYoung (0xFEEA) watches ...", file=sys.stderr)
    found = await scan(timeout=args.scan_timeout)
    if not found:
        print("No MoYoung watch found. Is it awake and out of the Da Fit app?", file=sys.stderr)
        return None
    name, address, rssi = found[0]
    print(f"Using {name or '(no name)'} [{address}] rssi={rssi}", file=sys.stderr)
    return address


# ----------------------------------------------------------------- on-watch commands
async def cmd_scan(args) -> int:
    from .transport import scan
    found = await scan(timeout=args.scan_timeout, feea_only=not args.all)
    if not found:
        print("No matching devices.")
        return 1
    for name, address, rssi in found:
        print(f"{(name or '(no name)'):<24} {address:<20} {rssi if rssi is not None else '?'}")
    return 0


async def cmd_info(args) -> int:
    from .transport import MoyoungClient
    address = await _resolve_address(args)
    if not address:
        return 1
    async with MoyoungClient(address) as w:
        info = await w.read_info()
        for key in ("manufacturer", "model", "serial",
                    "firmware_rev", "hardware_rev", "software_rev"):
            print(f"{key:<14}: {info.get(key)}")
        print("services      :")
        for s in info.get("services", []):
            print(f"  {s}")
    return 0


def _print_progress(done: int, total: int) -> None:
    bar = int(28 * done / total) if total else 0
    sys.stderr.write(f"\r  [{'#' * bar}{'.' * (28 - bar)}] {done}/{total} chunks")
    sys.stderr.flush()
    if done == total:
        sys.stderr.write("\n")


async def _do_upload(args, kind: str) -> int:
    from .transport import MoyoungClient
    data = open(args.file, "rb").read()
    print(f"{args.file}: {len(data)} bytes")
    if kind == "face":
        try:
            face = facefmt.parse_header(data)
            print(f"  fileType {face.file_type}, faceNumber {face.face_number}, "
                  f"{face.data_count} fields: {', '.join(face.field_names())}")
        except ValueError as e:
            print(f"  (not a recognised face header: {e}) — uploading raw anyway")
    address = await _resolve_address(args)
    if not address:
        return 1
    async with MoyoungClient(address) as w:
        man = await w.verify_moyoung()
        print(f"Connected to {man} watch; uploading {kind} ...")
        upload = w.upload_face if kind == "face" else w.upload_bg
        kwargs = {"on_progress": _print_progress}
        if args.slot is not None:
            kwargs["slot"] = args.slot
        if getattr(args, "chunk_size", None):
            kwargs["chunk_size"] = args.chunk_size
        acked = await upload(data, **kwargs)
    print("Transfer complete." if acked else
          "Chunks sent, but no completion ack (activation still attempted).")
    return 0 if acked else 2


async def cmd_upload_face(args) -> int:
    return await _do_upload(args, "face")


async def cmd_upload_bg(args) -> int:
    return await _do_upload(args, "bg")


# ----------------------------------------------------------------- offline commands
def cmd_list_fields(args) -> int:
    print("Embeddable watch-face fields (MoYoung / Da Fit format)\n")
    grouped = facefmt.fields_by_group()
    for group in facefmt.GROUP_ORDER:
        fts = grouped.get(group) or []
        if not fts:
            continue
        print(f"== {group} ==")
        for ft in fts:
            print(f"  0x{ft.code:02x}  {ft.name:<16} x{ft.count:<2}  {ft.desc}")
        print()
    print(f"{len(facefmt.FIELDS)} field types total.")
    return 0


def cmd_inspect(args) -> int:
    data = open(args.file, "rb").read()
    face = facefmt.parse_header(data)
    print(f"file        : {args.file} ({len(data)} bytes)")
    print(f"fileID      : 0x{face.file_id:02x}  (Type {face.file_type})")
    print(f"faceNumber  : {face.face_number}")
    print(f"dataCount   : {face.data_count}   blobCount: {face.blob_count}")
    print("fields      :")
    for e in face.entries:
        f = e.field
        label = f.name if f else f"UNKNOWN(0x{e.code:02x})"
        print(f"  0x{e.code:02x}  {label:<16} @({e.x},{e.y}) {e.w}x{e.h}  blob#{e.oidx}")
    return 0


# ----------------------------------------------------------------- arg parsing
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="moyoung",
                                description="BLE client for MoYoung-v2 / Da Fit watches.")
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    p.add_argument("--address", help="watch BLE address (skip scan)")
    p.add_argument("--scan-timeout", type=float, default=8.0, help="scan seconds (default 8)")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("scan", help="scan for advertising MoYoung watches")
    sp.add_argument("--all", action="store_true", help="list every BLE device, not just 0xFEEA")
    sp.set_defaults(func=cmd_scan, is_async=True)

    sp = sub.add_parser("info", help="connect and print device info + GATT services")
    sp.set_defaults(func=cmd_info, is_async=True)

    sp = sub.add_parser("list-fields", help="print every embeddable face field (offline)")
    sp.set_defaults(func=cmd_list_fields, is_async=False)

    sp = sub.add_parser("inspect", help="parse a face .bin and list its embedded fields (offline)")
    sp.add_argument("file", help="path to a MoYoung face .bin")
    sp.set_defaults(func=cmd_inspect, is_async=False)

    sp = sub.add_parser("upload-face", help="flash a watch-face .bin to the watch")
    sp.add_argument("file", help="path to a MoYoung face .bin")
    sp.add_argument("--slot", type=int, default=None, help="face slot 1..6 (default 6)")
    sp.add_argument("--chunk-size", type=int, default=None,
                    help="BLE write size override (default: auto from MTU, ~244)")
    sp.set_defaults(func=cmd_upload_face, is_async=True)

    sp = sub.add_parser("upload-bg", help="flash a background image .bin to the watch")
    sp.add_argument("file", help="path to a MoYoung background .bin")
    sp.add_argument("--slot", type=int, default=None, help="background slot 1..6 (default 1)")
    sp.add_argument("--chunk-size", type=int, default=None,
                    help="BLE write size override (default: auto from MTU, ~244)")
    sp.set_defaults(func=cmd_upload_bg, is_async=True)

    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(name)s %(levelname)s %(message)s")
    if getattr(args, "is_async", False):
        return asyncio.run(args.func(args))
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
