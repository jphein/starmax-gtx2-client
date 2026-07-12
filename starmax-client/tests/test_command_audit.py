"""Regression lock for the CLI command audit (issue #6, see docs/command-audit.md).

Pins every catalog command to its wire opcode and asserts each `--dry-run` yields a structurally
valid app->watch 0xC1 frame. If a command's opcode drifts, a new command lands, or a wrong-layer
opcode is added/fixed, these tests fail loudly so the audit doc is kept honest. Offline, no BLE.
"""
from __future__ import annotations

import pytest

from starmax_client import commands, framing

# --- ground truth: capture-confirmed wire opcodes (docs/command-audit.md) --------------------
CAP_OPCODES = {0x01, 0x02, 0x03, 0x04, 0x05, 0x07, 0x0E, 0x10, 0x11, 0x12, 0x13, 0x16, 0x18, 0x22}

# --- pinned command -> wire opcode (as audited 2026-07) --------------------------------------
EXPECTED_OPCODE = {
    ("dials", "dial-activate"): 0x16,
    ("files", "dial-list"): 0x16,
    ("files", "dial-switch"): 0x16,
    ("files", "nfc-list"): 0x1C,
    ("files", "sport-control"): 0x1A,
    ("health", "female-health-set"): 0x0E,
    ("health", "health-interval"): 0x0E,
    ("health", "health-switch-read"): 0x0E,
    ("health", "health-switch-write"): 0x0E,
    ("health", "history-status"): 0x0E,
    ("health", "history-sync"): 0x0E,
    ("health", "hr-config"): 0x0E,
    ("health", "hr-history"): 0x0E,
    ("health", "realtime-measure"): 0x0E,
    ("health", "realtime-open"): 0x0E,
    ("health", "sleep-history"): 0x0E,
    ("health", "spo2-history"): 0x0E,
    ("notify", "call"): 0x14,
    ("notify", "camera"): 0x04,
    ("notify", "music"): 0x15,
    ("notify", "notify-detailed"): 0x11,
    ("notify", "notify-summary"): 0x13,
    ("settings", "alarm-get"): 0x07,
    ("settings", "alarm-set"): 0x07,
    ("settings", "aod"): 0x22,
    ("settings", "date-format"): 0x22,
    ("settings", "device-state"): 0x82,
    ("settings", "dnd"): 0xB4,
    ("settings", "drink-water"): 0xB7,
    ("settings", "event-reminders"): 0xBB,
    ("settings", "feature-bitmap"): 0x04,
    ("settings", "sedentary"): 0xB6,
    ("settings", "setting-query"): 0x22,
    ("settings", "sport-goals"): 0x8A,
    ("settings", "user-profile"): 0x03,
    ("settings", "world-clock"): 0x22,
    ("settings", "wrist-raise"): 0x82,
    ("weather", "weather"): 0x12,
}

# Commands whose WIRE opcode is NOT capture-confirmed (SDK REV / placeholder / guess). Kept
# explicit so adding a new one — or hardening an existing one off a bad opcode — fails CI and
# forces a docs/command-audit.md update.
KNOWN_NON_CAP = {
    ("files", "nfc-list"), ("files", "sport-control"),
    ("notify", "call"), ("notify", "music"),
    ("settings", "device-state"), ("settings", "wrist-raise"), ("settings", "sport-goals"),
    ("settings", "dnd"), ("settings", "sedentary"), ("settings", "drink-water"),
    ("settings", "event-reminders"),
}


def _catalog():
    cat = commands.command_catalog()
    return [(g, n, b) for g, cmds in cat.items() for n, b in cmds.items()]


def _build(group, name, builder):
    import importlib
    mod = importlib.import_module(f"starmax_client.commands.{group}")
    override = getattr(mod, "SMOKE_ARGS", {}).get(name, {})
    res = commands.invoke_builder(builder, override)
    frames = res if isinstance(res, (list, tuple)) else [res]
    return bytes(frames[0])


@pytest.mark.parametrize("group,name,builder", _catalog(),
                         ids=[f"{g}:{n}" for g, n, _ in _catalog()])
def test_dry_run_yields_valid_c1_frame(group, name, builder):
    raw = _build(group, name, builder)
    assert raw and raw[0] == framing.SOF, f"{group}:{name} not a 0xC1 frame"
    fr = framing.parse_frame(raw, direction=framing.DIR_APP_TO_WATCH)
    assert fr.length_field == len(raw), f"{group}:{name} LEN {fr.length_field} != {len(raw)}"
    assert 0 <= fr.opcode <= 0xFF


def test_opcodes_match_pinned_audit():
    """Every command's wire opcode matches the audited value; new/renamed commands must be added."""
    live = {(g, n): framing.parse_frame(_build(g, n, b),
                                        direction=framing.DIR_APP_TO_WATCH).opcode
            for g, n, b in _catalog()}
    assert live == EXPECTED_OPCODE, (
        "command->opcode drift; reconcile with docs/command-audit.md. "
        f"added/changed={set(live) ^ set(EXPECTED_OPCODE) or {k for k in live if live[k]!=EXPECTED_OPCODE.get(k)}}")


def test_non_cap_command_set_is_locked():
    """The set of commands on non-[CAP] wire opcodes is exactly the known wrong-layer set."""
    live_non_cap = {(g, n) for g, n, b in _catalog()
                    if framing.parse_frame(_build(g, n, b),
                                           direction=framing.DIR_APP_TO_WATCH).opcode not in CAP_OPCODES}
    assert live_non_cap == KNOWN_NON_CAP, (
        "wrong-layer command set changed — update KNOWN_NON_CAP + docs/command-audit.md")


def test_camera_opcode_collision_is_tracked():
    """KNOWN BUG (docs/command-audit.md 🔴): notify `camera` reuses 0x04, the real [CAP]
    feature-bitmap opcode — a live `camera` writes a feature bitmap. This asserts the collision so
    it's tracked; when `camera` is re-opcoded/removed, update this test + the audit."""
    from starmax_client.commands.settings import OP_FEATURE_BITMAP
    assert EXPECTED_OPCODE[("notify", "camera")] == OP_FEATURE_BITMAP == 0x04
