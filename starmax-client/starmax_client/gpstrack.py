"""Workout GPS-track decode + GPX export  (issue #12).

The GTX2 records a GPS **route** during a workout and stores it for **post-workout sync** — it is
NOT streamed in realtime (there is no GPS bit in the realtime plane; the watch logs a track and
the app pulls it afterwards). The stored route is delivered as ``Notify.GpsSyncContent`` messages.

Provenance / confidence
-----------------------
* **[SCHEMA]** — the GPS track + sport-history sync were **never observed in any capture**
  (protocol-spec §10.1: proven absent from C1, the bulk plane, and 0x0e history). So both the
  **wire opcode** of the fetch and the **coordinate scale** are schema/convention, to be
  CONFIRMED against a live pull.
* Fetch model (SDK, docs/runmefit-sdk-opcodes.md): ``readSportModeHistory`` names
  ST_History_Sport ``0x61`` / REV_History_Sport ``0xE1`` — but that is the **Java SDK, which
  implements the LEGACY 0xDA protocol, NOT the GTX2 creek 0xC1 wire** (the same wrong layer that
  produced 0x70/0x0d for realtime). So ``0x61`` is almost certainly NOT the real fetch opcode; the
  creek sport-history/GPS-fetch opcode is **TBD from nebula's blutter §9 table**. The GPS track
  itself rides ``Notify.GpsSyncContent`` regardless of how it's fetched — so the decoder below is
  unaffected; only :func:`build_sport_history_request` (a labeled, ``--force``-gated placeholder)
  needs the real opcode swapped in.
* Coordinate format (docs/apk-protobuf-schema.md): ``Notify.GpsSyncEle {1:interval, 2:height,
  3:lng:int32, 4:lat:int32}``. lat/lng are **scaled int32**; scale is ``1e7`` (the standard "E7"
  compact form, degrees × 10^7). CONFIRM on a live track: a lat int ~3.7e8 → 37.x° (E7); ~3.7e7 →
  E6. Change ``scale`` if the live magnitudes say E6.

This module decodes a ``GpsSyncContent`` payload into a route (lat/lng in degrees + elevation +
per-point time) and exports GPX. It reuses the capture-schema protobuf parser
:func:`starmax_client.commands.files.parse_gps_sync`. PII: coordinates are location data — tests
use synthetic coords only; never commit a real track.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from starmax_client import framing
from starmax_client.commands.files import parse_gps_sync

# Degrees = int32 / LATLNG_SCALE. 1e7 = "E7" (deg×10^7), the common compact GPS form; confirm live.
LATLNG_SCALE = 1e7


def _signed32(v: int) -> int:
    """Interpret a protobuf ``int32`` value as signed.

    The schema types lat/lng as ``int32``; protobuf sign-extends a negative int32 to 64 bits, so
    the raw varint comes back as a huge unsigned int. Western/southern-hemisphere coordinates are
    negative, so this correction is REQUIRED — without it any track in the Americas decodes wrong.
    """
    v &= (1 << 64) - 1
    return v - (1 << 64) if v >= (1 << 63) else v

# [SCHEMA / WRONG-LAYER] ST_History_Sport from the JAVA SDK — which implements the LEGACY 0xDA
# protocol, NOT the GTX2's "creek" 0xC1 wire (same trap that gave 0x70/0x0d for realtime; nebula
# proved the Java SDK ≠ the wire). So 0x61 is almost certainly NOT the real fetch opcode. The
# creek sport-history/GPS-fetch opcode is TBD from nebula's blutter §9 table — swap this when it
# lands. Kept only as a labeled placeholder; --force-gated and DO NOT fire live until swapped.
SDK_OP_SPORT_HISTORY = 0x61


@dataclass
class TrackPoint:
    """One GPS sample: degrees, elevation (m), seconds since the previous point, and cumulative
    seconds from the track start."""
    lat: float
    lng: float
    height_m: int
    interval_s: int
    t_s: int


def decode_gps_track(payload: bytes, *, scale: float = LATLNG_SCALE,
                     drop_null_island: bool = True) -> List[TrackPoint]:
    """Decode a ``Notify.GpsSyncContent`` payload into an ordered list of :class:`TrackPoint`.

    ``scale`` divides the raw int32 lat/lng into degrees (default E7). ``interval`` is accumulated
    into ``t_s`` (seconds from track start). ``drop_null_island`` skips (0,0) padding points that
    some firmwares emit at the tail of a page.
    """
    parsed = parse_gps_sync(payload)
    points: List[TrackPoint] = []
    t = 0
    for e in parsed.get("points", []):
        lat_raw = _signed32(e.get("lat") or 0)
        lng_raw = _signed32(e.get("lng") or 0)
        interval = int(e.get("interval") or 0)
        t += interval
        if drop_null_island and lat_raw == 0 and lng_raw == 0:
            continue
        points.append(TrackPoint(
            lat=lat_raw / scale, lng=lng_raw / scale,
            height_m=int(e.get("height") or 0), interval_s=interval, t_s=t))
    return points


def track_has_next(payload: bytes) -> bool:
    """True if the watch signals more track pages follow (``GpsSyncContent.hasNext``)."""
    return bool(parse_gps_sync(payload).get("has_next"))


def _iso(epoch: int) -> str:
    # UTC ISO-8601 without importing tz data; epoch is seconds. Kept dependency-free + deterministic.
    import datetime as _dt
    return _dt.datetime.fromtimestamp(epoch, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_gpx(points: List[TrackPoint], *, name: str = "GTX2 workout",
           start_epoch: Optional[int] = None) -> str:
    """Render points as a GPX 1.1 ``<trk>``. If ``start_epoch`` is given, each point gets a
    ``<time>`` = start + its ``t_s`` (so a player can animate the route)."""
    esc = name.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<gpx version="1.1" creator="starmax-client" xmlns="http://www.topografix.com/GPX/1/1">',
           f"  <trk><name>{esc}</name><trkseg>"]
    for p in points:
        t = f'<time>{_iso(start_epoch + p.t_s)}</time>' if start_epoch is not None else ""
        out.append(f'    <trkpt lat="{p.lat:.7f}" lon="{p.lng:.7f}">'
                   f'<ele>{p.height_m}</ele>{t}</trkpt>')
    out += ["  </trkseg></trk>", "</gpx>"]
    return "\n".join(out)


def build_sport_history_request(resend: bool = False, *, seq: int = 0) -> bytes:
    """[SCHEMA / WRONG-LAYER — placeholder] Request the stored workout/sport history (carries the
    GPS track).

    ⚠️ The opcode ``0x61`` is the **Java-SDK / legacy 0xDA-protocol** ``ST_History_Sport`` — NOT
    the GTX2 creek ``0xC1`` wire opcode (same wrong layer as the 0x70/0x0d realtime mistake). It is
    almost certainly wrong on the wire; the real creek fetch opcode is TBD from nebula's blutter §9
    table. This builder exists only as a labeled placeholder — **do not fire live until the opcode
    is swapped.** Payload ``{1: resend}`` (1 = re-send from start, 0 = continue). The *decoder*
    (:func:`decode_gps_track`) is transport-independent and unaffected by this.
    """
    from starmax_client.protobuf import ProtobufWriter
    payload = ProtobufWriter().varint(1, 1 if resend else 0).to_bytes()
    return framing.build_command(SDK_OP_SPORT_HISTORY, payload, flag=0, seq=seq)
