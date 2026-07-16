"""The notification-face renderer must emit a VALID, MINIMAL native dial blob."""
from __future__ import annotations

import pytest

from starmax_client import dialfmt, dialtranscode

from gtx2_bridge import faces


def test_build_notification_blob_parses_as_a_valid_dial():
    blob = faces.build_notification_blob("Front Door", "Motion detected", footer="14:32")
    parsed = dialfmt.parse_blob(blob)                 # raises DialFormatError if malformed
    assert parsed.name == "NOTIFY"
    # minimal asset set: manifest + file table + background + preview (no live glyph fonts)
    assert parsed.asset_names == ["dial.json", "file.json", "BG_0565.bmp", "preview_0565.bmp"]


def test_background_is_rgb565_and_full_screen():
    blob = faces.build_notification_blob("Hi")
    parsed = dialfmt.parse_blob(blob)
    atype, w, h, raw = dialtranscode.decode_image(parsed.get("BG_0565.bmp"))
    assert atype == dialtranscode.ASSET_RGB565     # 2 B/px, not RGBA — the small-blob choice
    assert (w, h) == (faces.W, faces.H) == (466, 466)
    assert len(raw) == 466 * 466 * 2               # decodes back to full RGB565


def test_blob_is_small_relative_to_a_full_dial():
    """A solid-bg notification (LZ4-crushed) must be far smaller than a ~231 KB stock dial."""
    blob = faces.build_notification_blob("Alarm", "Garage door left open for 20 minutes")
    assert len(blob) < 60_000, f"blob {len(blob)}B is not minimal — push would be slow"


def test_manifest_is_valid_json_and_names_the_background():
    import json
    blob = faces.build_notification_blob("Hi", name="TESTFACE")
    parsed = dialfmt.parse_blob(blob)
    manifest = json.loads(parsed.get("dial.json"))
    assert manifest["name"] == "TESTFACE"
    assert manifest["resolution_ratio"] == "466x466" and manifest["platform"] == "ats3085s"
    bg = manifest["item"][0]
    assert bg["type"] == "background" and bg["picture"] == "BG_0565.bmp"


def test_long_body_wraps_without_error():
    body = "This is a very long notification body that must wrap across multiple lines " * 3
    blob = faces.build_notification_blob("Long", body)
    assert dialfmt.parse_blob(blob).name == "NOTIFY"


def test_dial_name_is_sanitised_to_ascii_and_length():
    blob = faces.build_notification_blob("Hi", name="a-name-with-émojis-🚨-and-way-too-many-chars")
    parsed = dialfmt.parse_blob(blob)
    assert parsed.name.isascii() and 0 < len(parsed.name) <= 29


def test_missing_icon_raises_faceerror():
    with pytest.raises(faces.FaceError):
        faces.build_notification_blob("Hi", icon="/no/such/icon.png")


def test_bad_colour_raises_faceerror():
    with pytest.raises(faces.FaceError):
        faces.build_notification_blob("Hi", bg="not-a-colour")


# --------------------------------------------------------------------------- grid-watts gauge face
def test_grid_face_parses_with_live_widgets():
    import json
    blob = faces.build_grid_face_blob(1185, max_w=6000)
    parsed = dialfmt.parse_blob(blob, verify_crc=True)   # == the watch's header CRC-32 check
    dj = json.loads(parsed.get("dial.json"))
    bound = {(it["widget"], it["type"]) for it in dj["item"]}
    # baked bg + the five live native bindings the showcase face overlays
    assert ("icon", "background") in bound
    for t in ("hour", "min", "date", "heart", "step", "battery"):
        assert ("text", t) in bound, f"missing live widget {t}"


def test_grid_face_shares_one_stat_font():
    """heart/step/battery share the 'Stat' glyph font (leanness) — not three folders."""
    import json
    blob = faces.build_grid_face_blob(1185)
    fonts = {e["name"] for e in json.loads(dialfmt.parse_blob(blob).get("file.json"))["item"]}
    assert fonts == {"Clock", "Date", "Stat"}, fonts   # exactly three digit fonts


@pytest.mark.parametrize("watts,expect_col", [
    (1185, faces._GRID_IMPORT),    # normal draw -> import colour
    (-3200, faces._GRID_IMPORT),   # magnitude-only v1: sign ignored on the face -> still import colour
    (5, faces._GRID_IDLE),         # ~zero -> neutral idle
])
def test_grid_gauge_magnitude_only_colour(watts, expect_col):
    """v1 is magnitude-only: |watts| picks import vs idle; the sign never selects export (no green)."""
    img = faces.render_grid_gauge(watts, max_w=12000).convert("RGB")
    cols = {c for _, c in img.getcolors(maxcolors=100000)}
    assert expect_col in cols
    assert faces._GRID_EXPORT not in cols   # export colour never rendered in v1


# ---------------------------------------------------------------- flat STATIC grid face (< 8 KB)
@pytest.mark.parametrize("watts", [0, 8, 934, 1158, 2500, 6000, 11800, 15000])
def test_grid_static_blob_under_8kb_and_valid(watts):
    """The shipping /local/ face MUST stay < 8 KB (12 KB OOMs the ESP32-C3 mbedTLS+BLE heap)."""
    blob = faces.build_grid_static_blob(watts)
    assert dialfmt.parse_blob(blob).name == "GRIDWATTS"    # valid native container
    assert len(blob) <= 8192, f"{watts} W -> {len(blob)} B exceeds the 8 KB node-safe ceiling"


def test_grid_static_blob_is_bg_only_no_live_widgets():
    """Static face: no glyph-font folders / live-widget items (that's the byte lever + the reason
    it fits < 8 KB). Values are baked; 'live' is a re-push, not a native binding."""
    import json
    parsed = dialfmt.parse_blob(faces.build_grid_static_blob(1158))
    assert json.loads(parsed.get("file.json"))["item"] == []          # zero font folders
    items = json.loads(parsed.get("dial.json"))["item"]
    assert [it.get("type") for it in items] == ["background"]          # bg-only


def test_grid_static_blob_is_deterministic():
    """Watts-only (no clock/time/random) → pure watts-in/bytes-out, so the VM-local component can
    cache/executor it safely and re-push only on value change."""
    assert faces.build_grid_static_blob(1158) == faces.build_grid_static_blob(1158)
