"""Best-effort decoder for 0x0e flag=1 binary health records (docs/protocol-spec.md §6.2).

These records are NOT protobuf. Two header shapes were observed:

    Shape A (cat 0):        02 00 | 20 <len u24> | <u32 count> | <yr u16LE><mo><dy> | data...
    Shape B (cat 1,2,5,7):  04 00 | 10 <cat> | 20 <u24> | <u32> | <yr u16LE><mo><dy> | data...

Only the *structure* is decoded here (present flag, echoed category, date marker, and the
offset where the data region begins). The per-sample biometric layout is deliberately not
interpreted -- those bytes are health data and are left as an opaque slice for the caller.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class HealthRecordHeader:
    present: bool                 # leading flag byte (0x02/0x04/0x05) indicates a record
    category: Optional[int]       # echoed category (Shape B) or None
    year: Optional[int]
    month: Optional[int]
    day: Optional[int]
    data_offset: Optional[int]    # index just past the date marker (start of data region)
    length: int                   # total record length


def _find_date_marker(buf: bytes) -> Optional[int]:
    """Locate the yr(u16LE)+mo+dy date marker by plausibility (year 2020-2035, valid m/d).

    The spec pins it to off10 (Shape A) / off12 (Shape B); scanning is more robust to the
    header variants and short status records.
    """
    for i in range(0, len(buf) - 4):
        year = buf[i] | (buf[i + 1] << 8)
        month = buf[i + 2]
        day = buf[i + 3]
        if 2020 <= year <= 2035 and 1 <= month <= 12 and 1 <= day <= 31:
            return i
    return None


def parse_health_record_header(payload: bytes) -> HealthRecordHeader:
    """Decode the structural header of a health record; never touches biometric samples."""
    if not payload:
        return HealthRecordHeader(False, None, None, None, None, None, 0)

    present = payload[0] in (0x02, 0x04, 0x05)
    category: Optional[int] = None

    # Shape B echoes the category as `10 <cat>` right after the 2-byte flag.
    if len(payload) >= 4 and payload[0] in (0x04, 0x05) and payload[2] == 0x10:
        category = payload[3]

    marker = _find_date_marker(payload)
    if marker is None:
        return HealthRecordHeader(present, category, None, None, None, None, len(payload))

    year = payload[marker] | (payload[marker + 1] << 8)
    month = payload[marker + 2]
    day = payload[marker + 3]
    return HealthRecordHeader(present, category, year, month, day, marker + 4, len(payload))
