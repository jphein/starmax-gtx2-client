"""Byte-exact tests for the MoYoung control/sync command protocol (offline)."""
from datetime import datetime, timedelta, timezone

import pytest

from moyoung_client import commands as c
from moyoung_client import faceupload as fu


# ------------------------------------------------------------------ framing
def test_build_packet_header_small():
    pkt = c.build_packet(0x74, b"\x00\x00\x00\x09")
    # FE EA | 0x20 (v2, len<256) | 0x09 (total=9) | 0x74 | payload
    assert pkt == bytes.fromhex("feea200974") + b"\x00\x00\x00\x09"


def test_build_packet_matches_faceupload_envelope():
    # face upload's start command is just command 0x74 through the same framing.
    length = 63108
    assert c.build_packet(0x74, length.to_bytes(4, "big")) == fu.face_start(length)


def test_build_packet_length_high_byte_rolls_over_256():
    payload = bytes(252)                 # total = 257 -> high byte 1
    pkt = c.build_packet(0x41, payload)
    assert pkt[2] == 0x21                 # 0x20 + 1
    assert pkt[3] == 0x01                 # 257 & 0xFF
    assert c.parse_packet_length(pkt) == 257


def test_v1_framing_when_mtu_20():
    pkt = c.build_packet(0x31, b"\x01", mtu=20)
    assert pkt[2] == 0x10
    assert pkt[3] == 6


def test_parse_packet_roundtrip():
    pkt = c.build_packet(0x43, b"hello")
    assert c.parse_packet(pkt) == (0x43, b"hello")


def test_parse_packet_rejects_bad_header():
    assert c.parse_packet(b"\x00\x01\x02\x03\x04") is None
    assert c.parse_packet(bytes.fromhex("feea200974") + b"\x00") is None  # length mismatch


# ------------------------------------------------------------------ reassembler
def test_reassembler_across_fragments():
    pkt = c.build_packet(0x6d, bytes(range(30)))   # 35 bytes total
    r = c.PacketReassembler()
    assert r.feed(pkt[:20]) == []                  # first MTU fragment, incomplete
    out = r.feed(pkt[20:])
    assert out == [(0x6d, bytes(range(30)))]


def test_reassembler_two_packets_one_buffer():
    a = c.build_packet(0x01, b"aa")
    b = c.build_packet(0x02, b"bbbb")
    r = c.PacketReassembler()
    assert r.feed(a + b) == [(0x01, b"aa"), (0x02, b"bbbb")]


# ------------------------------------------------------------------ payload builders
def test_time_payload_semantics():
    dt = datetime(2026, 7, 16, 15, 48, 0)
    p = c.time_payload(dt)
    assert len(p) == 5 and p[4] == 8
    epoch = int.from_bytes(p[:4], "big")
    # the epoch, read back in the watch's GMT+8, must equal the wall-clock we asked for
    back = datetime.fromtimestamp(epoch, tz=timezone(timedelta(hours=8))).replace(tzinfo=None)
    assert back == dt


def test_weather_payload_layout_and_negative_temp():
    p = c.weather_today_payload(-5, condition=c.WEATHER_CONDITIONS["snowy"], city="HOME")
    assert len(p) == 19                       # 3 + 8 (lunar) + 8 (city), no pm25
    assert p[0] == 0                          # no pm25
    assert p[1] == 4                           # snowy
    assert p[2] == 0xFB                        # -5 as signed byte
    assert p[3:11] == "    ".encode("utf-16-be")   # default lunar = 4 spaces
    assert p[11:19] == "HOME".encode("utf-16-be")


def test_weather_city_truncated_and_padded_to_four_chars():
    assert c.weather_today_payload(20, city="A")[11:19] == "A   ".encode("utf-16-be")
    assert c.weather_today_payload(20, city="LONGCITY")[11:19] == "LONG".encode("utf-16-be")


def test_weather_rejects_out_of_range_temp():
    with pytest.raises(ValueError):
        c.weather_today_payload(200)


def test_notify_payload():
    assert c.notify_payload("Title:body", ntype=11) == bytes([11]) + b"Title:body"


def test_music_payload_artist_flag():
    assert c.music_payload("Radiohead", True) == b"\x01Radiohead"
    assert c.music_payload("Creep", False) == b"\x00Creep"


def test_goal_steps_big_endian():
    assert c.goal_steps_payload(10000) == (10000).to_bytes(4, "big")


def test_hr_trigger_payload():
    assert c.hr_trigger_payload(True) == b"\x00"
    assert c.hr_trigger_payload(False) == b"\xff"
