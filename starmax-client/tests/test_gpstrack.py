"""Tests for workout GPS-track decode + GPX export (issue #12).

Offline, no BLE. All coordinates are SYNTHETIC (a made-up San-Francisco-ish path chosen only to
exercise negative-lng / western-hemisphere decoding) — never a real recorded track. The wire
opcode + coordinate scale are [SCHEMA] pending a live capture; these tests lock the *decode math*
(E7 scaling, signed int32, time accumulation, GPX shape) which is transport-independent.
"""
from __future__ import annotations

from starmax_client import framing, gpstrack
from starmax_client.protobuf import ProtobufWriter

MASK64 = (1 << 64) - 1


def _ele(interval, height, lng_e7, lat_e7):
    # Notify.GpsSyncEle {1:interval, 2:height, 3:lng int32, 4:lat int32}. Mask negatives to the
    # protobuf int32 sign-extended form (what the watch/varint encoder emits).
    return (ProtobufWriter().varint(1, interval).varint(2, height & MASK64)
            .varint(3, lng_e7 & MASK64).varint(4, lat_e7 & MASK64).to_bytes())


def _content(eles, *, has_next=False, status=0, not_valid=False):
    w = ProtobufWriter().varint(1, status)
    for e in eles:
        w.message(2, e)
    w.bool(3, has_next).bool(4, not_valid)
    return w.to_bytes()


def test_signed32_recovers_negative_int32():
    assert gpstrack._signed32(377749000) == 377749000
    assert gpstrack._signed32((-1224194000) & MASK64) == -1224194000


def test_decode_scales_e7_and_accumulates_time():
    payload = _content([
        _ele(0, 10, -1224194000, 377749000),   # 37.7749, -122.4194 (western hemisphere)
        _ele(5, 12, -1224195000, 377750000),   # 5s later, +elevation
        _ele(5, 12, -1224196000, 377751000),   # another 5s
    ])
    pts = gpstrack.decode_gps_track(payload)
    assert len(pts) == 3
    assert abs(pts[0].lat - 37.7749) < 1e-9 and abs(pts[0].lng - (-122.4194)) < 1e-9
    assert pts[0].height_m == 10 and pts[0].t_s == 0
    assert pts[1].t_s == 5 and pts[2].t_s == 10          # cumulative from intervals
    assert pts[2].lng < 0                                 # stays western-hemisphere


def test_decode_e6_scale_option():
    payload = _content([_ele(0, 0, -122419400, 37774900)])  # same coords in E6
    pts = gpstrack.decode_gps_track(payload, scale=1e6)
    assert abs(pts[0].lat - 37.7749) < 1e-6 and abs(pts[0].lng - (-122.4194)) < 1e-6


def test_drops_null_island_padding():
    payload = _content([_ele(0, 5, -1224194000, 377749000), _ele(1, 0, 0, 0)])
    pts = gpstrack.decode_gps_track(payload)
    assert len(pts) == 1                                  # the (0,0) tail point is dropped
    # ...but its interval still advances time for the kept points before it (none here)
    assert gpstrack.decode_gps_track(payload, drop_null_island=False).__len__() == 2


def test_has_next_flag():
    assert gpstrack.track_has_next(_content([_ele(0, 0, 1, 1)], has_next=True)) is True
    assert gpstrack.track_has_next(_content([_ele(0, 0, 1, 1)], has_next=False)) is False


def test_to_gpx_is_wellformed():
    pts = gpstrack.decode_gps_track(_content([
        _ele(0, 10, -1224194000, 377749000), _ele(5, 12, -1224195000, 377750000)]))
    gpx = gpstrack.to_gpx(pts, name="run", start_epoch=1_700_000_000)
    assert gpx.startswith("<?xml") and "<gpx" in gpx and "</gpx>" in gpx
    assert 'lat="37.7749000"' in gpx and 'lon="-122.4194000"' in gpx
    assert gpx.count("<trkpt") == 2 and "<time>" in gpx  # start_epoch -> per-point timestamps
    # parses as XML
    import xml.dom.minidom as _m
    _m.parseString(gpx)


def test_to_gpx_without_epoch_omits_time():
    pts = gpstrack.decode_gps_track(_content([_ele(0, 0, 1, 1)]))
    assert "<time>" not in gpstrack.to_gpx(pts)


def test_sport_history_request_is_valid_unverified_frame():
    fr = framing.parse_frame(gpstrack.build_sport_history_request(resend=True),
                             direction=framing.DIR_APP_TO_WATCH)
    assert fr.opcode == gpstrack.SDK_OP_SPORT_HISTORY == 0x61
    assert fr.length_field == len(fr.raw)
    # [SCHEMA/UNRESOLVED] — 0x61 is an SDK REV value, NOT a capture-confirmed wire opcode
    # (the [CAP] set is 0x01-0x22; 0x61 is well outside it).
    assert gpstrack.SDK_OP_SPORT_HISTORY not in {0x01, 0x02, 0x03, 0x04, 0x05, 0x07, 0x0E,
                                                 0x10, 0x11, 0x12, 0x13, 0x16, 0x18, 0x22}
