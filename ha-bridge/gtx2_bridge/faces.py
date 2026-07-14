"""Notification-face renderer: arbitrary text/icon -> a minimal 466x466 round watch-face -> the
native dial container the watch installs.

This is the heart of the "notification system": instead of a classic-BT notification (blocked
on an LE-only host, docs/notifications.md), we bake the message straight into a custom
watch-face image and push it with ``dial-push``. The watch shows it as the active face.

Minimal-by-design for a FAST push
----------------------------------
A ``dial-push`` streams every byte over the D-plane write-with-response, so blob size == push
time. We keep the blob tiny:

  * everything (title/body/footer/icon) is **baked into a single background image** — no live
    digit-glyph fonts (those add ~10 PNG assets each);
  * the background is a **solid dark fill** (mostly one colour) encoded as **RGB565** (2 B/px,
    not RGBA's 4) and then **LZ4-compressed** — long runs of the fill colour crush to almost
    nothing. A typical notification face is ~10-15 KB vs a ~231 KB stock dial (≈17x smaller).

Reuse, don't reinvent: the image→native-asset codec (:func:`starmax_client.dialtranscode.encode_image`,
RGB565 + LZ4, byte-exact from a captured install) and the container assembler
(:func:`starmax_client.dialfmt.build_blob`) are the verified library primitives. This module only
renders pixels and lays out the manifest.

Requires Pillow (+ lz4, via the transcoder). Both ship in the starmax-client ``[transcode]`` extra.
"""
from __future__ import annotations

import io
import json
import os
from dataclasses import dataclass
from typing import List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

from starmax_client import dialfmt, dialtranscode

W = H = 466                      # GTX2 screen (docs/watchface-format.md)
PREVIEW = 256                    # on-watch dial-picker thumbnail
CENTER = (W // 2, H // 2)
SAFE_RADIUS = 210                # keep text inside the round bezel

# Bold + regular TTF candidates (same set dial_create.py uses).
_TTF_BOLD = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]
_TTF_REG = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]

_MANIFEST_NAME_MAX = 29          # dialfmt name field is 30 B, NUL-terminated


class FaceError(ValueError):
    """Raised when a notification face cannot be rendered/packed."""


# --------------------------------------------------------------------------- text helpers
def _load_font(size: int, *, bold: bool = False):
    for path in (_TTF_BOLD if bold else _TTF_REG):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                pass
    # last-resort: Pillow's bundled bitmap font (fixed size); tests still pass, just plainer.
    try:
        return ImageFont.load_default(size=size)   # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()


def _text_w(draw: ImageDraw.ImageDraw, s: str, font) -> float:
    return draw.textlength(s, font=font)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> List[str]:
    """Greedy word-wrap ``text`` to lines no wider than ``max_w`` px. Respects existing \\n."""
    lines: List[str] = []
    for para in text.replace("\r", "").split("\n"):
        if not para:
            lines.append("")
            continue
        words = para.split(" ")
        cur = ""
        for word in words:
            trial = word if not cur else f"{cur} {word}"
            if _text_w(draw, trial, font) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
    return lines


def _draw_block(draw, lines, font, cy, fill, line_gap=6) -> int:
    """Draw ``lines`` centred horizontally, vertically centred on ``cy``. Returns bottom y."""
    asc, desc = font.getmetrics()
    lh = asc + desc + line_gap
    total = lh * len(lines)
    y = cy - total // 2
    for ln in lines:
        draw.text((W // 2, y + lh // 2), ln, font=font, fill=fill, anchor="mm")
        y += lh
    return y


def _hex_rgb(s: str) -> Tuple[int, int, int]:
    s = s.lstrip("#")
    if len(s) != 6:
        raise FaceError(f"colour must be #RRGGBB, got {s!r}")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


# --------------------------------------------------------------------------- render
@dataclass
class NotificationFace:
    """A notification to render. All text fields optional except ``title``."""
    title: str
    body: str = ""
    footer: str = ""                     # small dim line at the bottom (e.g. a timestamp)
    icon: Optional[str] = None           # path to a PNG/JPG to composite at the top
    bg: str = "#000000"
    fg: str = "#FFFFFF"
    accent: str = "#00E5FF"              # title colour / divider
    name: str = "NOTIFY"                 # dial internal name (<=29 ASCII)


def render_image(face: NotificationFace) -> Image.Image:
    """Render ``face`` to a 466x466 RGB image (solid bg + baked text/icon)."""
    bg = _hex_rgb(face.bg)
    fg = _hex_rgb(face.fg)
    accent = _hex_rgb(face.accent)
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)

    max_w = int(SAFE_RADIUS * 1.9)
    cy = CENTER[1]
    top = 90

    if face.icon:
        try:
            ic = Image.open(face.icon).convert("RGBA").resize((96, 96))
            img.paste(ic, (W // 2 - 48, top), ic)
            top += 110
        except (OSError, ValueError) as e:  # bad path/format shouldn't kill the notification
            raise FaceError(f"cannot load icon {face.icon!r}: {e}") from e

    # Title (bold, accent) near the top; body centred; footer dim at the bottom.
    title_font = _load_font(46, bold=True)
    body_font = _load_font(30)
    footer_font = _load_font(22)

    title_lines = _wrap(d, face.title, title_font, max_w)
    title_bottom = _draw_block(d, title_lines, title_font,
                               top + 40 if not face.icon else top, accent)

    if face.body:
        body_lines = _wrap(d, face.body, body_font, max_w)
        # centre the body in the gap between the title and the footer
        body_cy = max(cy, title_bottom + 60)
        _draw_block(d, body_lines, body_font, body_cy, fg)

    if face.footer:
        footer_lines = _wrap(d, face.footer, footer_font, max_w)
        _draw_block(d, footer_lines, footer_font, H - 70, tuple(int(c * 0.6) for c in fg))

    return img


# --------------------------------------------------------------------------- pack -> native blob
def _safe_name(name: str) -> str:
    ascii_name = "".join(c for c in name if 32 <= ord(c) < 127) or "NOTIFY"
    return ascii_name[:_MANIFEST_NAME_MAX]


def _manifest(name: str) -> dict:
    """A minimal, valid dial.json: one full-screen background item (no live fields).

    Mirrors scripts/dial_create.py's vocabulary (466x466, ats3085s, dial_version 2). ``app_preview``
    is referenced but never shipped — the transcoder drops it (phone-only asset), matching the
    captured install.
    """
    bg_item = {"widget": "icon", "type": "background", "x": 0, "y": 0,
               "w": W, "h": H, "picture": "BG_0565.bmp"}
    return {
        "frame_version": 1, "dial_version": 2, "name": name, "preview": "preview_0565.bmp",
        "dial_type": 1, "resolution_ratio": f"{W}x{H}", "platform": "ats3085s",
        "size": 256, "enable_pic_compress": 0, "app_preview": "app_preview.png",
        "item": [bg_item], "fade_item": [dict(bg_item)],
    }


def _bmp_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="BMP")
    return buf.getvalue()


def image_to_blob(img: Image.Image, *, name: str = "NOTIFY") -> bytes:
    """Pack a rendered 466x466 image into the native dial container (RGB565 + LZ4 background).

    Assets: ``dial.json`` + ``file.json`` (verbatim) + ``BG_0565.bmp`` + ``preview_0565.bmp``
    (both RGB565/LZ4 via the verified :func:`dialtranscode.encode_image`). Returns bytes that
    :func:`starmax_client.dialfmt.parse_blob` accepts and ``dial-push`` streams.
    """
    if img.size != (W, H):
        img = img.resize((W, H))
    name = _safe_name(name)
    bg_bytes = _bmp_bytes(img)
    preview_bytes = _bmp_bytes(img.resize((PREVIEW, PREVIEW)))
    assets = [
        ("dial.json", json.dumps(_manifest(name), separators=(",", ":")).encode("utf-8")),
        ("file.json", json.dumps({"item": [], "fade_item": []},
                                 separators=(",", ":")).encode("utf-8")),
        ("BG_0565.bmp", dialtranscode.encode_image("BG_0565.bmp", bg_bytes)),
        ("preview_0565.bmp", dialtranscode.encode_image("preview_0565.bmp", preview_bytes)),
    ]
    blob = dialfmt.build_blob(name, assets)
    dialfmt.parse_blob(blob)   # fail fast: never hand a malformed container to the radio
    return blob


def build_notification_blob(title: str, body: str = "", footer: str = "", *,
                            icon: Optional[str] = None, bg: str = "#000000",
                            fg: str = "#FFFFFF", accent: str = "#00E5FF",
                            name: str = "NOTIFY") -> bytes:
    """Render a notification and pack it into a native dial blob (one call)."""
    face = NotificationFace(title=title, body=body, footer=footer, icon=icon,
                            bg=bg, fg=fg, accent=accent, name=name)
    return image_to_blob(render_image(face), name=name)
