"""Transport-level notification de-duplication (issue #14 dup-delivery fix).

The watch delivers every GATT notification EXACTLY TWICE, back-to-back. Dropping the
duplicate before reassembly stops the "orphan continuation" errors — but must NOT drop
genuine repeat fragments: a large binary health record has runs of byte-identical
fragments (empty samples encode as `ff 00` …), so two DISTINCT consecutive fragments can
be byte-equal (seen live as a run of 6 identical PDUs = 3 real fragments each doubled).
"""
from starmax_client import framing
from starmax_client.transport import _NotifyDedup


def _double(pdus):
    """The real link behaviour: each notification is delivered twice, consecutively."""
    out = []
    for p in pdus:
        out += [p, p]
    return out


def _refragment(frame: bytes, mtu: int, seq: int) -> list:
    pdus = [frame[:mtu]]
    rest, step = frame[mtu:], mtu - 2
    chunks = [rest[i:i + step] for i in range(0, len(rest), step)]
    for i, ch in enumerate(chunks):
        typ = framing.CONT if i == len(chunks) - 1 else framing.MIDDLE
        pdus.append(bytes([typ, seq]) + ch)
    return pdus


# --------------------------------------------------------------- unit: skip-toggle
def test_dedup_plain_pairs():
    d = _NotifyDedup()
    assert [p for p in [b"A", b"A", b"B", b"B"] if d.accept(p)] == [b"A", b"B"]


def test_dedup_preserves_genuine_identical_fragments():
    # THE danger case: N genuine identical consecutive fragments, each doubled (=> 2N PDUs)
    # must yield exactly N — a naive "drop == previous" would collapse them to 1 (data loss).
    d2 = _NotifyDedup()
    assert [p for p in [b"Y"] * 4 if d2.accept(p)] == [b"Y", b"Y"]        # 2 real -> 2
    d3 = _NotifyDedup()
    assert [p for p in [b"X"] * 6 if d3.accept(p)] == [b"X", b"X", b"X"]  # 3 real -> 3 (live run-of-6)


def test_dedup_self_heals_lost_duplicate():
    # B's duplicate lost in transit -> still recovered (mismatch re-arms).
    d = _NotifyDedup()
    assert [p for p in [b"A", b"A", b"B", b"C", b"C"] if d.accept(p)] == [b"A", b"B", b"C"]


def test_dedup_reset():
    d = _NotifyDedup()
    assert d.accept(b"A") is True
    assert d.accept(b"A") is False   # armed -> duplicate dropped
    d.reset()
    assert d.accept(b"A") is True     # fresh session: first copy kept again


# --------------------------------------------------------------- end-to-end vs reassembler
def test_doubled_delivery_orphans_without_dedup_but_reassembles_with_it():
    # A large 0x0e flag=1 binary record with an all-identical body => every continuation
    # fragment is byte-identical (the maximal 'ff 00' empty-sample run). LEN == total.
    total = 900
    hdr = bytes([framing.SOF, 0x82, framing.DIR_WATCH_TO_APP, framing.PROTO_VER,
                 1, framing.OP_HEALTH_SYNC, total & 0xFF, (total >> 8) & 0xFF, 0, 0, 0])
    frame = hdr + bytes(total - len(hdr))          # all-zero body
    assert (frame[6] | (frame[7] << 8)) == total   # LEN == total
    pdus = _refragment(frame, 240, seq=0x82)
    conts = pdus[1:]
    assert any(conts[i] == conts[i + 1] for i in range(len(conts) - 1))  # identical neighbours exist

    # WITHOUT dedup: the doubled stream orphans in the reassembler (reproduces the live bug).
    r_raw = framing.Reassembler(direction=framing.DIR_WATCH_TO_APP)
    orph = 0
    for p in _double(pdus):
        try:
            r_raw.feed(p)
        except framing.FrameError as e:
            if "orphan" in str(e):
                orph += 1
    assert orph > 0

    # WITH dedup: the same doubled stream reassembles to exactly the original frame, no orphan.
    d = _NotifyDedup()
    r = framing.Reassembler(direction=framing.DIR_WATCH_TO_APP)
    done, orph2 = [], 0
    for p in _double(pdus):
        if not d.accept(p):
            continue
        try:
            done += r.feed(p)
        except framing.FrameError:
            orph2 += 1
    assert orph2 == 0
    assert len(done) == 1 and done[0].raw == frame   # byte-exact: no fragment lost
