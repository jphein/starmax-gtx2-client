"""#46: --json export. Offline only (fake client, synthetic records from test_records — no
real biometrics). The schema is asserted, not just "it is JSON"."""
import argparse
import asyncio
import json

import pytest

from starmax_client import cli, export, framing
from starmax_client.commands import files as FL
from starmax_client.commands import settings as ST

from tests import fixtures as F

# One synthetic reply per syncType (the same vectors test_records.py pins the decoders with).
SYNC = {
    0: bytes.fromhex("0300208204010028000000" + "ea07070c" + "020004000000" + "ff00bc59ff006142"),
    1: bytes.fromhex("040010012000000000000000" + "ea07070c0000000008000000"
                     + "ea07070b000000000a000000"),
    2: bytes.fromhex("040010020000000000000000ea07070b0200040000005f60615f"),
    3: bytes.fromhex("040010030000000000000000ea07070b0200030000000d0e03"),
    4: bytes.fromhex("0400100400"),                 # too short for a SportHead: summary None
    5: bytes.fromhex("040010050000000000000000" + "ea07070c" + "0100" + "a2000000" + "00000000"
                     + "00000000" + "8d010000" + "73000000" + "00000000"),
    7: bytes.fromhex("040010072000000000000000" + "ea07070c000000004f000000"
                     + "ea07070b0000000070000000"),
}


def _by_cat(doc):
    return {c["category"]: c for c in doc["categories"]}


def test_document_covers_every_category_with_its_decoded_values():
    doc = export.health_document(SYNC)
    assert doc["schema"] == "starmax.sync-health/1"
    assert [c["category"] for c in doc["categories"]] == [0, 1, 2, 3, 4, 5, 7]   # request order
    c = _by_cat(doc)
    assert all(e["reply"] and "decoded" in e and "error" not in e for e in c.values())
    assert c[0]["decoded"]["daily_curve"] == {"total_slots": 4, "samples": [
        {"slot_index": 1, "bpm": 89}, {"slot_index": 3, "bpm": 66}]}
    assert c[1]["decoded"]["values"] == [{"date": "2026-07-12", "value": 8},
                                         {"date": "2026-07-11", "value": 10}]
    assert c[2]["decoded"] == {"spo2": [95, 96, 97, 95]}
    assert c[3]["decoded"] == {"sleep_samples": [13, 14, 3], "sleep_minutes": 3}
    assert c[4]["decoded"]["summary"] is None and c[4]["decoded"]["trail_points"] == 0
    assert c[5]["decoded"] == {"steps": 162, "distance_m": 115, "calories": 397}
    assert c[7]["decoded"]["values"][0] == {"date": "2026-07-12", "value": 79}
    assert c[2]["date"] == "2026-07-11" and c[2]["present"] is True and c[2]["bytes"] == len(SYNC[2])
    assert c[2]["label"] == "SpO2"


def test_document_is_plain_json_and_carries_no_address_or_raw_by_default():
    text = json.dumps(export.health_document(SYNC))
    assert json.loads(text)["categories"]
    assert "raw" not in text                          # biometric bytes only on --raw
    keys = {k for c in json.loads(text)["categories"] for k in c} | set(json.loads(text))
    assert not keys & {"address", "mac", "device", "name"}   # nothing identifies the watch
    raw = export.health_document(SYNC, raw=True)
    assert _by_cat(raw)[2]["raw"] == SYNC[2].hex()


def test_no_reply_and_a_failing_decoder_do_not_sink_the_document(monkeypatch):
    def boom(*a, **k):
        raise ValueError("bad record")
    monkeypatch.setattr(export.R, "extract_spo2", boom)
    doc = export.health_document({2: SYNC[2], 3: None, 5: SYNC[5]})
    c = _by_cat(doc)
    assert c[2]["error"] == "ValueError: bad record" and "decoded" not in c[2]
    assert c[3] == {"category": 3, "label": "sleep", "reply": False}
    assert c[5]["decoded"]["steps"] == 162


def _reassembled_dial_list():
    r = framing.Reassembler(direction=framing.DIR_WATCH_TO_APP)
    return (r.feed(bytes.fromhex(F.DIAL_LIST_C1)) + r.feed(bytes.fromhex(F.DIAL_LIST_C3)))[0]


def test_reply_document_named_and_generic():
    dl = _reassembled_dial_list().payload
    d = export.reply_document("dial-list", dl, FL.parse_dial_list_reply(dl))
    assert d["schema"] == "starmax.reply/1" and d["command"] == "dial-list" and d["reply"]
    assert d["fields"]["count"] == 7 and d["fields"]["max_dials"] == 12
    json.dumps(d)
    sr = framing.parse_frame(bytes.fromhex(F.SETTING_REPLY_SEQ82),
                             direction=framing.DIR_WATCH_TO_APP).payload
    g = export.reply_document("alarm-get", sr)            # no named parser -> generic fields
    assert g["fields"] == {"1": 1, "2": 244}
    none = export.reply_document("alarm-get", None)
    assert none["reply"] is False and "payload" not in none and "fields" not in none


# ---- the CLI, end to end, with a fake bound client -------------------------------------------

class _Fr:
    def __init__(self, payload):
        self.payload = payload


class FakeClient:
    def __init__(self, by_cat=None, reply=None):
        self.by_cat, self.reply, self._seq = by_cat or {}, reply, 0
        self.disconnected = False

    def next_seq(self):
        self._seq += 1
        return self._seq

    async def request(self, frame, opcode, timeout=5.0):
        if self.by_cat:
            fr = framing.parse_frame(frame, direction=framing.DIR_APP_TO_WATCH)
            from starmax_client.protobuf import parse as pb
            cat = {f: v for f, _w, v in pb(fr.payload)}.get(2, 0)
            p = self.by_cat.get(cat)
            return _Fr(p) if p is not None else None
        return _Fr(self.reply) if self.reply is not None else None

    async def disconnect(self):
        self.disconnected = True


def _run_sync(monkeypatch, capsys, json_flag, raw=False, by_cat=None):
    fake = FakeClient(by_cat=by_cat or SYNC)

    async def addr(_a):
        return "AA:BB:CC:11:22:33"

    async def bind(_a):
        return fake
    monkeypatch.setattr(cli, "_resolve_address", addr)
    monkeypatch.setattr(cli, "_connect_and_bind", bind)
    args = argparse.Namespace(category=None, raw=raw, json=json_flag)
    rc = asyncio.run(cli.cmd_sync_health(args))
    return rc, capsys.readouterr().out, fake


def test_cli_sync_health_json(monkeypatch, capsys):
    rc, out, fake = _run_sync(monkeypatch, capsys, json_flag=True)
    doc = json.loads(out)                                  # stdout is ONE JSON document
    assert rc == 0 and fake.disconnected
    assert doc["schema"] == "starmax.sync-health/1"
    assert {c["category"] for c in doc["categories"]} == set(SYNC)
    assert "AA:BB:CC" not in out                           # the address never leaks into the export


def test_cli_sync_health_table_is_unchanged(monkeypatch, capsys):
    rc, out, _ = _run_sync(monkeypatch, capsys, json_flag=False)
    lines = out.splitlines()
    assert lines[0] == "CAT  LABEL          DATE         BYTES  PRESENT"
    assert lines[1].split() == ["0", "HR/activity", "2026-07-12", str(len(SYNC[0])), "True"]
    assert "      steps=162  distance=115 m  calories=397" in lines
    assert not out.lstrip().startswith("{")


def test_cli_json_flags_parse():
    p = cli.build_parser()
    for argv in (["sync-health", "--json"], ["dial-list", "--json"], ["alarm-get", "--json"],
                 ["setting-query", "--json"]):
        assert p.parse_args(argv).json is True


def test_setting_query_json_uses_the_named_parser(capsys):
    sr = framing.parse_frame(bytes.fromhex(F.SETTING_REPLY_SEQ82),
                             direction=framing.DIR_WATCH_TO_APP).payload
    h = ST._mk_handler(lambda a: ST.build_setting_query(1, seq=1), ST.OP_SETTING_KV,
                       expect_reply=True, name="setting-query", parse=ST.parse_setting_reply)
    args = argparse.Namespace(dry_run=False, _client=FakeClient(reply=sr), json=True)
    assert asyncio.run(h(args)) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["command"] == "setting-query" and doc["fields"] == ST.parse_setting_reply(sr)
    args = argparse.Namespace(dry_run=False, _client=FakeClient(reply=None), json=True)
    assert asyncio.run(h(args)) == 2
    assert json.loads(capsys.readouterr().out)["reply"] is False
