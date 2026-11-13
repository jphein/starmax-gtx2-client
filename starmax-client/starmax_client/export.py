"""Machine-readable exports (#46): one JSON document per sync, a stable contract for scripts and HA.

Data ownership is the point of this client, and stdout tables are for humans. Everything here is
pure (no BLE): the CLI fetches the raw replies, these functions turn them into plain dicts that
``json.dumps`` accepts. The decoders are the same GB-parity ones the table and the HA bridge use,
so the JSON never knows more, or less, than the rest of the client.

Privacy: no device address is ever written (a MAC is PII). Raw record bytes appear only when the
caller asks (``raw=True``, the CLI's ``--raw``), exactly like the table.
"""
from __future__ import annotations

import dataclasses
import datetime as _dt
from typing import Dict, Iterable, Optional

from . import records as R
from . import workout as W
from .protobuf import parse as pb_parse

SYNC_HEALTH_SCHEMA = "starmax.sync-health/1"
REPLY_SCHEMA = "starmax.reply/1"

# AUTHORITATIVE syncType labels — the same table cmd_sync_health prints.
CATEGORY_LABELS = {0: "HR/activity", 1: "stress", 2: "SpO2", 3: "sleep",
                   4: "workout", 5: "activity/steps", 7: "HRV"}


def jsonable(obj):
    """Plain JSON types only: dataclasses -> dicts, datetimes -> ISO-8601, bytes -> hex."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: jsonable(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, (_dt.datetime, _dt.date)):
        return obj.isoformat()
    if isinstance(obj, (bytes, bytearray)):
        return bytes(obj).hex()
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [jsonable(v) for v in obj]
    return obj


def _dated(values: Iterable[R.DatedValue]) -> list:
    return [{"date": f"{v.year:04d}-{v.month:02d}-{v.day:02d}", "value": int(v.value)}
            for v in values]


def decode_category(cat: int, payload: bytes, header: R.HealthRecordHeader) -> dict:
    """The decoded content of one 0x0e history record, by category. Keys are stable per category;
    an empty list / None means "the record held none", not "not decoded"."""
    data = header.data
    if cat == R.CAT_DAILY_ACTIVITY:                                    # 0 — heart rate
        curve = R.extract_daily_heart_rates(data)
        return {"heart_rates": R.extract_heart_rates(data),
                "daily_curve": jsonable(curve) if curve is not None else None}
    if cat == R.CAT_STRESS:                                             # 1
        return {"values": _dated(R.extract_dated_values(payload, 8, 0, 255))}
    if cat == R.CAT_SPO2:                                               # 2
        return {"spo2": R.extract_spo2(data)}
    if cat == R.CAT_SLEEP:                                              # 3
        samples = R.extract_sleep_samples(data)
        return {"sleep_samples": samples, "sleep_minutes": len(samples)}   # 1 sample ~ 1 min
    if cat == R.CAT_WORKOUT:                                            # 4
        w = W.parse_workout_klv(payload)
        return {"summary": jsonable(w.head) if w.head is not None else None,
                "trail_points": len(w.trail), "clean": w.clean}
    if cat == R.CAT_ACTIVITY:                                           # 5 — daily totals
        act = R.extract_activity(payload)
        return ({"steps": act.steps, "distance_m": act.distance_m, "calories": act.calories}
                if act is not None else {"steps": None, "distance_m": None, "calories": None})
    if cat == R.CAT_HRV:                                                # 7
        return {"values": _dated(R.extract_dated_values(payload, 8, 0, 255))}
    return {}


def health_document(replies: Dict[int, Optional[bytes]], *, raw: bool = False,
                    now: Optional[_dt.datetime] = None) -> dict:
    """One JSON-ready document for one ``sync-health`` run.

    ``replies`` maps each requested category to its reply payload (None = no reply). Categories
    keep the order they were requested in. A category whose decoder raises gets an ``error``
    string instead of ``decoded``, so one bad record never sinks the document."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    cats = []
    for cat, payload in replies.items():
        entry = {"category": cat, "label": CATEGORY_LABELS.get(cat, "?"),
                 "reply": payload is not None}
        if payload is not None:
            h = R.parse_health_record_header(payload)
            entry.update(
                date=(f"{h.year:04d}-{h.month:02d}-{h.day:02d}" if h.year else None),
                bytes=h.length, present=h.present)
            try:
                entry["decoded"] = decode_category(cat, payload, h)
            except Exception as err:  # noqa: BLE001 — one bad record must not sink the rest
                entry["error"] = f"{type(err).__name__}: {err}"
            if raw:
                entry["raw"] = payload.hex()          # biometric bytes: only on explicit --raw
        cats.append(entry)
    return {"schema": SYNC_HEALTH_SCHEMA, "generated_at": now.isoformat(), "categories": cats}


def generic_fields(payload: bytes) -> dict:
    """A reply's top-level protobuf fields as {field: value}, for replies with no named parser.
    Varints stay ints; length-delimited values are hex (their meaning is not asserted)."""
    out: dict = {}
    for field, _wire, val in pb_parse(payload):
        v = bytes(val).hex() if isinstance(val, (bytes, bytearray)) else val
        out.setdefault(str(field), []).append(v)
    return {k: (v[0] if len(v) == 1 else v) for k, v in out.items()}


def reply_document(command: str, payload: Optional[bytes], parsed: Optional[dict] = None,
                   *, now: Optional[_dt.datetime] = None) -> dict:
    """One JSON-ready document for a single request/reply command (alarm-get, setting-query,
    dial-list): the reply's hex, plus named fields when the client has a parser for it, else
    the generic protobuf fields."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    doc = {"schema": REPLY_SCHEMA, "command": command, "generated_at": now.isoformat(),
           "reply": payload is not None}
    if payload is not None:
        doc["payload"] = payload.hex()
        doc["fields"] = jsonable(parsed) if parsed is not None else generic_fields(payload)
    return doc
