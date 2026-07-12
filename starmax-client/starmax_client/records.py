"""Decoder for the 0x0e flag=1 binary health records (docs/protocol-spec.md §6.2/§6.3).

These records are NOT protobuf and carry NO CRC. Two header shapes were observed; both embed a
`yr:u16LE mo:u8 dy:u8` date at a fixed offset that anchors the record:

    Shape A (cat 0):        02 00 | 20 <len u24> | <u32 count> | <DATE @off10> | data...
    Shape B (cat 1,2,5,7):  04 00 | 10 <cat> | 20 <u24> | <u32> | <DATE @off12> | data...
    status reply (subop=1): 04 00 08 01 10 <cat>  /  02 00 08 01   (no date, no data)

The structural header + date + category decode reliably. Per-sample biometric extraction
(`extract_heart_rates` / `extract_spo2` / `extract_sleep_samples`) is a **byte-faithful port of the
Gadgetbridge coordinator** (`StarmaxHealthRecord.kt`) and is **PROVISIONAL**: the intraday per-sample
*stride/timing* is UNRESOLVED (spec §6.3, §10.3). Only the *values* are trusted; callers must treat
timing as unknown.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

# Health categories (spec §6.3). RESOLVED where noted.
CAT_DAILY_ACTIVITY = 0  # steps/cal/dist + intraday HR   [RESOLVED]
CAT_SPO2 = 2            # blood oxygen                    [RESOLVED]
CAT_SLEEP = 5          # sleep                            [RESOLVED]

_FLAG_SHAPE_A = 0x02   # category 0
_FLAG_SHAPE_B = 0x04   # categories 1,2,5,7 (0x05 = a fuller record variant)
_MARKER_STATUS = 0x08
_MARKER_CATEGORY = 0x10

# Date validity window — matches the GB coordinator (StarmaxHealthRecord.parse).
_YEAR_MIN, _YEAR_MAX = 2000, 2100


@dataclass
class HealthRecordHeader:
    present: bool                 # leading flag byte (0x02/0x04/0x05) indicates a record
    category: Optional[int]       # 0 (shape A) or the echoed category (shape B); None if unknown
    year: Optional[int]
    month: Optional[int]
    day: Optional[int]
    data_offset: Optional[int]    # index just past the date marker (start of the data region)
    length: int                   # total record length
    is_status: bool = False       # True for a read-status reply (no date, no samples)
    data: bytes = field(default=b"")  # region after the date marker (empty for status/dateless)


def _u32le(d: bytes, off: int) -> int:
    if off + 4 > len(d):
        return -1
    return d[off] | (d[off + 1] << 8) | (d[off + 2] << 16) | (d[off + 3] << 24)


def _valid_date(year: int, month: int, day: int) -> bool:
    return _YEAR_MIN <= year <= _YEAR_MAX and 1 <= month <= 12 and 1 <= day <= 31


def _read_date(payload: bytes, off: int):
    return (payload[off] | (payload[off + 1] << 8), payload[off + 2], payload[off + 3])


def _scan_date_marker(payload: bytes) -> Optional[int]:
    """FALLBACK date locator (G4): scan for the first plausible `yr mo dy`.

    The fixed per-shape offset (off10 A / off12 B) is the PRIMARY locator and matches the GB
    coordinator; this plausibility scan is used only when the fixed offset yields an invalid date
    (robustness against header-shape variants / short records). It can mis-locate if a leading
    counter byte-pair coincidentally looks like a date, so it is deliberately the fallback.
    """
    for i in range(0, len(payload) - 3):
        year, month, day = _read_date(payload, i)
        if _valid_date(year, month, day):
            return i
    return None


def parse_health_record_header(payload: bytes) -> HealthRecordHeader:
    """Decode a record's structural header (never touches biometric samples).

    Mirrors the GB coordinator's `StarmaxHealthRecord.parse`: shape/category detection, status-reply
    short-circuit, and the date marker at the fixed per-shape offset (G4 primary) with the
    plausibility scan as fallback.
    """
    if not payload:
        return HealthRecordHeader(False, None, None, None, None, None, 0)

    flag = payload[0]
    present = flag in (_FLAG_SHAPE_A, _FLAG_SHAPE_B, 0x05)
    shape_a = flag == _FLAG_SHAPE_A
    marker = payload[2] if len(payload) > 2 else -1
    is_status = marker == _MARKER_STATUS

    # Category: shape A is always cat 0; shape B echoes it as `10 <cat>`; status shape B is
    # `04 00 08 01 10 <cat>`.
    if shape_a:
        category: Optional[int] = CAT_DAILY_ACTIVITY
    elif marker == _MARKER_CATEGORY and len(payload) > 3:
        category = payload[3]
    elif is_status and len(payload) > 5 and payload[4] == _MARKER_CATEGORY:
        category = payload[5]
    else:
        category = None

    if is_status:
        return HealthRecordHeader(present, category, None, None, None, None, len(payload),
                                  is_status=True, data=b"")

    # G4: fixed offset per shape is PRIMARY (off10 A / off12 B); scan only as fallback.
    date_off = 10 if shape_a else 12
    marker_off: Optional[int] = None
    if len(payload) >= date_off + 4:
        y, m, d = _read_date(payload, date_off)
        if _valid_date(y, m, d):
            marker_off = date_off
    if marker_off is None:
        marker_off = _scan_date_marker(payload)

    if marker_off is None:
        return HealthRecordHeader(present, category, None, None, None, None, len(payload),
                                  is_status=False, data=b"")

    year, month, day = _read_date(payload, marker_off)
    data = payload[marker_off + 4:]
    return HealthRecordHeader(present, category, year, month, day, marker_off + 4, len(payload),
                              is_status=False, data=data)


# --------------------------------------------------------------------------- biometric extraction
# Byte-faithful ports of Gadgetbridge's StarmaxHealthRecord.{extractHeartRates,extractSpo2,
# extractSleepSamples}. All operate on the record's `data` region (payload past the date marker,
# i.e. HealthRecordHeader.data). PROVISIONAL — see module docstring: values are trusted, intraday
# timing is UNRESOLVED.
def _index_of_subheader(d: bytes) -> int:
    """Index of the first `02 00` sub-header in `d`, or -1."""
    for i in range(len(d) - 1):
        if d[i] == 0x02 and d[i + 1] == 0x00:
            return i
    return -1


def extract_heart_rates(data: bytes, min_bpm: int = 30, max_bpm: int = 220) -> List[int]:
    """G1: best-effort intraday HR from a category-0 record's data region (spec §6.3).

    HR lives in the record TAIL: a run of `0xff` no-sample markers, then one byte per sample in bpm.
    We skip to the first `0xff` that is part of a RUN — another `0xff` within a 4-byte window — so a
    lone `0xff` inside the leading step/cal/dist counters cannot false-trigger the tail; then keep
    bytes in a plausible bpm range (which also drops the `0xff`/`0x00` markers).

    PROVISIONAL: the per-sample stride/timing is UNRESOLVED (spec §6.3); only the bpm *values* are
    confirmed. Callers must treat timing as unknown.
    """
    tail_start = -1
    for i in range(len(data)):
        if data[i] != 0xFF:
            continue
        window_end = min(i + 4, len(data))
        if any(data[j] == 0xFF for j in range(i + 1, window_end)):
            tail_start = i
            break
    if tail_start < 0:
        return []
    return [b for b in data[tail_start:] if min_bpm <= b <= max_bpm]


def extract_spo2(data: bytes, min_pct: int = 70, max_pct: int = 100) -> List[int]:
    """G2: best-effort SpO2 from a category-2 record's data region (spec §6.3, cat 2 RESOLVED).

    Samples follow a `02 00 <u32 nsamp LE>` sub-header; we locate it and read EXACTLY nsamp bytes so
    the count is never mistaken for a reading, keeping only physiological values. If the sub-header is
    absent we decline rather than guess. Intraday timing remains PROVISIONAL.
    """
    hdr = _index_of_subheader(data)
    if hdr < 0 or hdr + 6 > len(data):
        return []
    nsamp = _u32le(data, hdr + 2)
    start = hdr + 6
    if nsamp <= 0 or start >= len(data):
        return []
    end = min(start + nsamp, len(data))
    return [b for b in data[start:end] if min_pct <= b <= max_pct]


def extract_sleep_samples(data: bytes) -> List[int]:
    """G3: raw sleep samples from a category-5 record's data region (spec §6.3).

    Like SpO2, samples follow a `02 00 <u32 nsamp>` sub-header; returns the nsamp bytes after it.

    PROVISIONAL — deliberately NOT persisted (mirrors the GB coordinator): across every capture the
    cat-5 record is a near-empty stub (the watch was never worn for a real sleep session), so the
    stage-code -> stage mapping, per-sample cadence/timestamp, and durations cannot be derived from
    bytes. Guessing a layout would violate the capture-derived (clean-room) rule. Returns the raw
    bytes for logging and for finishing the decode once a populated sleep capture exists.
    """
    hdr = _index_of_subheader(data)
    if hdr < 0 or hdr + 6 > len(data):
        return []
    nsamp = _u32le(data, hdr + 2)
    start = hdr + 6
    if nsamp <= 0 or start >= len(data):
        return []
    end = min(start + nsamp, len(data))
    return list(data[start:end])
