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

from . import commands, facefmt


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


# ----------------------------------------------------------------- control / sync
async def _run_on_watch(args, fn) -> int:
    from .transport import MoyoungClient
    address = await _resolve_address(args)
    if not address:
        return 1
    async with MoyoungClient(address) as w:
        await w.verify_moyoung()
        return await fn(w)


async def cmd_set_time(args) -> int:
    async def go(w):
        await w.set_time()
        print("Watch clock set to local now.")
        return 0
    return await _run_on_watch(args, go)


async def cmd_notify(args) -> int:
    text = f"{args.text}:{args.body}" if args.body else args.text
    async def go(w):
        await w.notify(text, ntype=args.type)
        print(f"Sent notification: {text!r}")
        return 0
    return await _run_on_watch(args, go)


async def cmd_weather(args) -> int:
    async def go(w):
        await w.set_weather(args.temp, condition=args.condition, city=args.city)
        print(f"Pushed weather {args.temp}° ({args.condition}) — "
              f"shows on any WEATHER_TEMP field on the active face.")
        return 0
    return await _run_on_watch(args, go)


async def cmd_music(args) -> int:
    if args.track is None and args.artist is None:
        print("Give --track and/or --artist.")
        return 1
    async def go(w):
        await w.set_music(track=args.track, artist=args.artist)
        print("Pushed now-playing info.")
        return 0
    return await _run_on_watch(args, go)


async def cmd_find(args) -> int:
    async def go(w):
        await w.find_watch()
        print("Buzzing the watch.")
        return 0
    return await _run_on_watch(args, go)


async def cmd_set_goal(args) -> int:
    async def go(w):
        await w.set_goal_steps(args.steps)
        print(f"Daily step goal set to {args.steps}.")
        return 0
    return await _run_on_watch(args, go)


async def cmd_measure_hr(args) -> int:
    async def go(w):
        print("Measuring heart rate (hold still, up to 30s) ...")
        bpm = await w.measure_hr(timeout=args.timeout)
        print(f"Heart rate: {bpm} bpm" if bpm else "No reading (timed out).")
        return 0 if bpm else 2
    return await _run_on_watch(args, go)


async def cmd_steps(args) -> int:
    async def go(w):
        s = await w.read_steps()
        print(f"steps {s.get('steps')}  distance {s.get('distance')}  "
              f"calories {s.get('calories')}" if "steps" in s else f"raw: {s.get('raw')}")
        return 0
    return await _run_on_watch(args, go)


async def cmd_battery(args) -> int:
    async def go(w):
        print(f"Battery: {await w.read_battery()}%")
        return 0
    return await _run_on_watch(args, go)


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

    # -- control / injection --
    sp = sub.add_parser("set-time", help="set the watch clock to local now")
    sp.set_defaults(func=cmd_set_time, is_async=True)

    sp = sub.add_parser("notify", help="push a screen notification (injects arbitrary text)")
    sp.add_argument("text", help="notification title (or use --body for a title/body split)")
    sp.add_argument("--body", help="notification body")
    sp.add_argument("--type", type=int, default=commands.NOTIFY_OTHER,
                    help="notification type id (default 11=other, 0=call)")
    sp.set_defaults(func=cmd_notify, is_async=True)

    sp = sub.add_parser("weather", help="push weather; temp shows on any WEATHER_TEMP face field")
    sp.add_argument("--temp", type=int, required=True, help="temperature, signed (-128..127)")
    sp.add_argument("--condition", default="sunny", choices=list(commands.WEATHER_CONDITIONS),
                    help="condition icon (default sunny)")
    sp.add_argument("--city", default="", help="city label, <=4 chars")
    sp.set_defaults(func=cmd_weather, is_async=True)

    sp = sub.add_parser("music", help="push now-playing text (injects arbitrary text)")
    sp.add_argument("--track", help="track title")
    sp.add_argument("--artist", help="artist name")
    sp.set_defaults(func=cmd_music, is_async=True)

    sp = sub.add_parser("find", help="buzz/ring the watch")
    sp.set_defaults(func=cmd_find, is_async=True)

    sp = sub.add_parser("set-goal", help="set the daily step goal")
    sp.add_argument("steps", type=int, help="step goal")
    sp.set_defaults(func=cmd_set_goal, is_async=True)

    sp = sub.add_parser("measure-hr", help="trigger a live heart-rate measurement")
    sp.add_argument("--timeout", type=float, default=30.0, help="wait seconds (default 30)")
    sp.set_defaults(func=cmd_measure_hr, is_async=True)

    sp = sub.add_parser("steps", help="read the live pedometer (distance/steps/calories)")
    sp.set_defaults(func=cmd_steps, is_async=True)

    sp = sub.add_parser("battery", help="read the battery level")
    sp.set_defaults(func=cmd_battery, is_async=True)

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
