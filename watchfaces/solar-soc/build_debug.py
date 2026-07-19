#!/usr/bin/env python3
"""DEBUG face for the MoYoung MOY-ERJ3 — a binding-map that places EVERY meaningful field type in a
labelled grid so we can see on-glass which render, which corrupt, and test the injectable ones.

Rows (baked label on the left, live field on the right):
  TIME      clock HH:MM        (0x40/41/43/44)  — watch RTC
  DATE      day / month        (0x30 / 0x11)    — watch RTC
  STEPS     step count         (0x62)           — watch sensor (live)
  HR        heart rate         (0x65)           — watch sensor (live)
  KCAL      calories           (0x68)           — watch sensor (live)
  DIST      distance           (0xA2)           — watch sensor (live)
  BATT      battery %          (0xD2)           — watch sensor (live)
  WTEMP*    weather temp       (0xD7)           — INJECTABLE via moyoung.weather (temp)   [known-good]
  GOAL*     step goal          (0x76)           — INJECTABLE via moyoung.set_goal (steps) [known to corrupt]

* = injectable. Push test values (weather temp / set_goal steps) and watch which digits update
cleanly vs corrupt. Uses the PROVEN render config (per-row-x-invariant gradient bg + posterize-8
glyph tiles) so a field that garbles is the FIELD's fault, not the encode. faceNumber 60099.

Writes assets to ./debug-glyphs/ then packs ./solar-debug.bin via dawft.
"""
import math, os, subprocess
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "debug-glyphs")
os.makedirs(OUT, exist_ok=True)
DAWFT = os.environ.get("DAWFT", "/home/jp/Projects/smartwatch/scratch/moy-probe/dawft/dawft")
FONT_DIR = "/usr/share/fonts/truetype/dejavu"
F_BOLD = os.path.join(FONT_DIR, "DejaVuSans-Bold.ttf")
F_LBL = os.path.join(FONT_DIR, "DejaVuSansCondensed-Bold.ttf")

W, H = 240, 284
BG_TOP, BG_BOT = (14, 20, 34), (6, 9, 16)
DIG_RGB, INJ_RGB, LBL_RGB, STAR_RGB = (226, 236, 248), (255, 201, 74), (120, 150, 190), (255, 150, 90)
POSTERIZE = 8

ROW_Y0, ROW_H, ROW_GAP = 8, 34, 4            # 7 rows -> 8 + 7*38 = 274 < 284
DIGW, FIELD_X, DIG_FONT = 28, 104, 30         # BIG digit cells (tiny glyphs mis-decode on ERJ3)

def _clamp(v): return max(0, min(255, int(round(v))))
def bg_col(y):
    t = y / (H - 1)
    return tuple(_clamp(BG_TOP[i] + (BG_BOT[i] - BG_TOP[i]) * t) for i in range(3))

def _tile(text, w, h, y0, font_path, size, color):
    S = 4
    mb = Image.new("L", (w * S, h * S), 0); dm = ImageDraw.Draw(mb)
    bf = ImageFont.truetype(font_path, size * S)
    bb = dm.textbbox((0, 0), text, font=bf)
    dm.text(((w * S - (bb[2] - bb[0])) / 2 - bb[0], (h * S - (bb[3] - bb[1])) / 2 - bb[1]), text, font=bf, fill=255)
    mask = mb.resize((w, h), Image.LANCZOS); mpx = mask.load()
    out = Image.new("RGB", (w, h)); opx = out.load(); step = 255.0 / (POSTERIZE - 1)
    for j in range(h):
        bg = bg_col(y0 + j)
        for i in range(w):
            a = int(round(round(mpx[i, j] / step) * step))
            opx[i, j] = bg if a <= 0 else color if a >= 255 else tuple(bg[k] + (color[k] - bg[k]) * a // 255 for k in range(3))
    return out

# (type, label, glyph_texts, color)  — glyph_texts drives how many blobs + what they render
DIGITS = [str(n) for n in range(10)]
# Trimmed to 7 rows so the digits are BIG (small glyphs render as colored pixels on the ERJ3).
# Covers the two injectables + the main sensors + clock; add DATE/DIST back once these render.
ROWS = [
    ("TIME",   [(0x40, DIGITS), (0x41, DIGITS), (0x43, DIGITS), (0x44, DIGITS)], DIG_RGB, False),
    ("STEPS",  [(0x62, DIGITS)], DIG_RGB, False),
    ("HR",     [(0x65, DIGITS)], DIG_RGB, False),
    ("KCAL",   [(0x68, DIGITS)], DIG_RGB, False),
    ("BATT",   [(0xD2, DIGITS)], DIG_RGB, False),
    ("WTEMP",  [(0xD7, DIGITS + ["-", "°", "°"])], INJ_RGB, True),   # 13 glyphs; injectable
    ("GOAL",   [(0x76, DIGITS)], INJ_RGB, True),                     # injectable (known-corrupt test)
]

def build():
    # --- background with baked labels (left band, field-free -> never overlapped) ---
    bg = Image.new("RGB", (W, H)); px = bg.load()
    for y in range(H):
        c = bg_col(y)
        for x in range(W): px[x, y] = c
    d = ImageDraw.Draw(bg)
    lf = ImageFont.truetype(F_LBL, 15)
    for i, (label, fields, color, inj) in enumerate(ROWS):
        y = ROW_Y0 + i * (ROW_H + ROW_GAP)
        d.text((6, y + ROW_H / 2 - 8), label, font=lf, fill=(STAR_RGB if inj else LBL_RGB))
        if inj: d.text((92, y + ROW_H / 2 - 8), "*", font=lf, fill=STAR_RGB)
        d.line([(4, y + ROW_H + 1), (236, y + ROW_H + 1)], fill=(24, 30, 44))
    # baked clock colon between H2 and M1
    d.text((FIELD_X + 2 * DIGW + 1, ROW_Y0 + ROW_H / 2 - 10), ":", font=ImageFont.truetype(F_BOLD, 20), fill=DIG_RGB)
    bg.save(os.path.join(OUT, "bg000.bmp"))

    # --- glyphs + manifest ---
    blobs = 1  # bg is blob 000
    fi = 0     # field counter -> unique LETTER base per field (dawft increments the trailing NNN)
    face = ["fileType       C", "fileID         0x81", "", "faceNumber     60099", "",
            "#              TYPE  INDEX      X    Y    W    H    FILENAME",
            "faceData       0x01    000      0    0  240  284    bg000.bmp   # BACKGROUND"]
    for i, (label, fields, color, inj) in enumerate(ROWS):
        y = ROW_Y0 + i * (ROW_H + ROW_GAP)
        fx = FIELD_X
        for (ftype, texts) in fields:
            oidx = blobs
            base = "z" + chr(ord('a') + fi)    # za, zb, zc, … (letters only so the NNN counter is clean)
            for k, t in enumerate(texts):
                _tile(t, DIGW, ROW_H, y, F_BOLD, DIG_FONT, color).save(os.path.join(OUT, f"{base}{k:03d}.bmp"))
            face.append(f"faceData       0x{ftype:02x}    {oidx:03d}    {fx:>3}  {y:>3}   {DIGW}   {ROW_H}    {base}000.bmp   # {label}")
            blobs += len(texts)
            fx += DIGW * 2 + 2                 # room for ~2 digits per numeric field in-row
            if ftype == 0x41:                  # after clock H2, jump past the baked colon
                fx += 8
            fi += 1
    face += ["", "#             INDEX  CTYPE"]
    # bg (blob 0) renders fine compressed (titles are clean); the small VALUE glyphs garbled under
    # RLE, so keep those UNCOMPRESSED. Halves the flash size vs all-uncompressed.
    face += [f"blobCompression {j:03d}  {'TRY_RLE' if j == 0 else 'NONE'}" for j in range(blobs)]
    face.insert(3, f"dataCount      {sum(len(f[1]) for f in ROWS) + 0 + 1 - 0}")  # placeholder fixed below
    # recompute dataCount (# faceData lines) + blobCount properly
    face = [l for l in face if not l.startswith("dataCount")]
    ndata = sum(len(fields) for _, fields, _, _ in ROWS) + 1  # +1 background
    face.insert(2, f"dataCount      {ndata}")
    face.insert(3, f"blobCount      {blobs}")
    with open(os.path.join(OUT, "watchface.txt"), "w") as f:
        f.write("\n".join(face) + "\n")

    out_bin = os.path.join(HERE, "solar-debug.bin")
    r = subprocess.run([DAWFT, "create", f"folder={OUT}", "fileType=C", out_bin], capture_output=True, text=True)
    print(r.stdout[-400:] if r.stdout else "", r.stderr[-400:] if r.stderr else "")
    print("blobs:", blobs, "| dataCount:", ndata, "| ->", out_bin, os.path.getsize(out_bin) if os.path.exists(out_bin) else "FAILED")

if __name__ == "__main__":
    build()
