#!/usr/bin/env python3
"""DEBUG / binding-map face for the MoYoung MOY-ERJ3 — places EVERY value-bearing field type in a
labelled grid so we can see on-glass which render, which corrupt, and test the injectable ones.

Small digits are fine on this firmware — the earlier "titles clean, values = colored pixels" was
RLE COMPRESSION mis-decoding the glyph tiles, not glyph size. So: ALL blobs UNCOMPRESSED, small
glyphs, and as many distinct field types as fit.

Rows (baked label left, live field right):
  TIME    HH:MM              0x40/41/43/44   RTC
  AM/PM   indicators         0x45 / 0x46     RTC (12h)
  D/M/Y   day·month·year     0x30/0x11/0x12  RTC
  DOW     weekday name       0x60            RTC (7 glyphs SUN..SAT)
  MONTH   month name         0x10            RTC (12 glyphs JAN..DEC)
  STEPS   step count         0x62            sensor
  HR      heart rate         0x65            sensor
  KCAL    calories           0x68            sensor
  DIST    distance           0xA2            sensor
  BATT    battery %          0xD2            sensor
  WTEMP*  weather temp       0xD7            INJECTABLE (moyoung.weather temp)
  GOAL*   step goal          0x76            INJECTABLE (moyoung.set_goal steps)

* = injectable. faceNumber 60099. Writes ./debug-glyphs/ then packs ./solar-debug.bin via dawft.
"""
import os, subprocess, shutil
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "debug-glyphs")
os.makedirs(OUT, exist_ok=True)
DAWFT = os.environ.get("DAWFT", "/home/jp/Projects/smartwatch/scratch/moy-probe/dawft/dawft")
FDIR = "/usr/share/fonts/truetype/dejavu"
F_BOLD = os.path.join(FDIR, "DejaVuSans-Bold.ttf")
F_LBL = os.path.join(FDIR, "DejaVuSansCondensed-Bold.ttf")

W, H = 240, 284
# PLAIN BLACK background (no scene/gradient) per JP — a clean probe substrate. Everything stays
# uncompressed (NONE). Solid black is stride-safe at 240px wide and renders clean.
BG_TOP, BG_BOT = (0, 0, 0), (0, 0, 0)
DIG, INJ, LBL, STAR = (226, 236, 248), (255, 201, 74), (120, 150, 190), (255, 150, 90)
POSTERIZE = 8
ROW_Y0, ROW_H, ROW_GAP = 6, 20, 2      # 12 rows -> 6 + 12*22 = 270 < 284
DIGW, NAMEW, FIELD_X, FONT = 15, 46, 92, 17

def _cl(v): return max(0, min(255, int(round(v))))
def bg_col(y):
    t = y / (H - 1)
    return tuple(_cl(BG_TOP[i] + (BG_BOT[i] - BG_TOP[i]) * t) for i in range(3))

def tile(text, w, h, y0, color, size=FONT):
    S = 4
    mb = Image.new("L", (w * S, h * S), 0); dm = ImageDraw.Draw(mb)
    bf = ImageFont.truetype(F_BOLD, size * S)
    bb = dm.textbbox((0, 0), text, font=bf)
    dm.text(((w * S - (bb[2] - bb[0])) / 2 - bb[0], (h * S - (bb[3] - bb[1])) / 2 - bb[1]), text, font=bf, fill=255)
    mask = mb.resize((w, h), Image.LANCZOS); mpx = mask.load()
    # CRISP 2-color uncompressed SIGIL: hard threshold, no anti-aliasing / posterise blend. Solid
    # `color` on the (black) background — an image/icon field (e.g. 0xd6) blits this cleanly, whereas
    # soft multi-colour glyphs came out as garbled pixels.
    out = Image.new("RGB", (w, h)); opx = out.load()
    for j in range(h):
        bg = bg_col(y0 + j)
        for i in range(w):
            opx[i, j] = color if mpx[i, j] >= 110 else bg
    return out

D = [str(n) for n in range(10)]
WT = D + ["-", "°", "°"]               # WEATHER_TEMP glyph set (0-9, minus, 2 unit slots)
WEEK = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
# (label, [(type, box_w, glyph_texts)], color, injectable)
# PAGE A — core value fields (all confirmed to render clean, uncompressed).
ROWS_A = [
    ("TIME",  [(0x40, DIGW, D), (0x41, DIGW, D), (0x43, DIGW, D), (0x44, DIGW, D)], DIG, False),
    ("AM/PM", [(0x45, 34, ["AM"]), (0x46, 34, ["PM"])], DIG, False),
    ("D/M/Y", [(0x30, DIGW, D), (0x11, DIGW, D), (0x12, DIGW, D)], DIG, False),
    ("DOW",   [(0x60, NAMEW, WEEK)], DIG, False),
    ("MONTH", [(0x10, NAMEW, MONTHS)], DIG, False),
    ("STEPS", [(0x62, DIGW, D)], DIG, False),
    ("HR",    [(0x65, DIGW, D)], DIG, False),
    ("KCAL",  [(0x68, DIGW, D)], DIG, False),
    ("DIST",  [(0xA2, DIGW, D)], DIG, False),
    ("BATT",  [(0xD2, DIGW, D)], DIG, False),
    ("WTEMP", [(0xD7, DIGW, WT)], INJ, True),
    ("GOAL",  [(0x76, DIGW, D)], INJ, True),
]
# PAGE B — the OTHER text/glyph field types (alignment variants CA/RA, alt-glyph B sets, alt
# date glyphs, units, separator, weather-temp variants). No bespoke art needed. faceNumber 60098.
ROWS_B = [
    ("SEP",     [(0xF0, DIGW, [":"])], DIG, False),          # static separator
    ("MONNUM_B",[(0x6B, DIGW, D)], DIG, False),              # MONTH_NUM_B (alt glyphs)
    ("DAYNUM_B",[(0x6C, DIGW, D)], DIG, False),              # DAY_NUM_B
    ("YEAR",    [(0x12, DIGW, D)], DIG, False),              # (already in A, re-confirm here for CA/RA context)
    ("STEP_CA", [(0x63, DIGW, D)], DIG, False),              # STEPS centre-aligned
    ("STEP_RA", [(0x64, DIGW, D)], DIG, False),              # STEPS right-aligned
    ("STEP_B",  [(0x72, DIGW, D)], DIG, False),              # STEPS_B (alt glyph)
    ("HR_CA",   [(0x66, DIGW, D)], DIG, False),
    ("HR_RA",   [(0x67, DIGW, D)], DIG, False),
    ("KCAL_B",  [(0x92, DIGW, D)], DIG, False),
    ("DIST_CA", [(0xA3, DIGW, D)], DIG, False),
    ("DIST_RA", [(0xA4, DIGW, D)], DIG, False),
    ("DIST_KM", [(0xA5, 34, ["KM"])], DIG, False),           # unit glyph
    ("DIST_MI", [(0xA6, 34, ["MI"])], DIG, False),           # unit glyph
    ("BATT_CA", [(0xD3, DIGW, D)], DIG, False),
    ("BATT_RA", [(0xD4, DIGW, D)], DIG, False),
    ("WT_CA*",  [(0xD8, DIGW, WT)], INJ, True),              # WEATHER_TEMP_CA (injectable)
    ("WT_RA*",  [(0xD9, DIGW, WT)], INJ, True),              # WEATHER_TEMP_RA (injectable)
]
# PAGE C — PROBE: is 0xd6 a conditionId-driven, BLE-injectable WEATHER CONDITION ICON? Give it 8
# frames = big digits 0..7; flash, then fire moyoung.weather condition=<0-7> and read which digit
# lights (frame index == conditionId ⇒ 0xd6 is an 8-state injectable graphic). WTEMP+GOAL alongside
# are the known-injectable sanity controls. faceNumber 60097. (condition map: cloudy0 foggy1
# overcast2 rainy3 snowy4 sunny5 wind6 haze7)
D8 = [str(n) for n in range(8)]
ROWS_C = [
    ("WICON", [(0xd6, 40, D8)], INJ, True),                  # 0xd6 weather condition icon, 8 frames
    ("WTEMP", [(0xd7, DIGW, WT)], INJ, True),                # known injectable (weather temp)
    ("GOAL",  [(0x76, DIGW, D)], INJ, True),                 # known injectable (set_goal)
]
# PAGE D — SWEEP for MORE injectables. dawft's field list is INCOMPLETE (we already found 0xd6,
# 0x47, 0x48 beyond it), and our weather command ALREADY transmits city + lunar (and can send pm2.5
# + a 7-day forecast). So there are likely fields for those we haven't found. Probe the unknown
# codes near the weather/batt cluster; each gets a 10-digit strip. Inject DISTINCT values so a
# rendered field reveals its source: temp=41, goal=72, city="63", lunar="54", condition=sunny(5).
# faceNumber 60096.
# SWEEP for digit-type injectables. WTEMP = sanity (shows 41). 0xd5 confirmed real (showed 0);
# add a couple more unknown codes. DROP the 0xd6 icon field — it's an image slot (needs 19x19 art,
# not digit tiles) so it always garbles here; it's already confirmed as the condition injectable.
SWEEP = [0xd5, 0xdb, 0xe0]
ROWS_D = [("WTEMP", [(0xd7, DIGW, WT)], INJ, True)]              # sanity: shows 41
ROWS_D += [(f"c{code:02x}", [(code, DIGW, D)], STAR, True) for code in SWEEP]
import sys
PAGE = (sys.argv[1] if len(sys.argv) > 1 else "A").upper()
ROWS = {"A": ROWS_A, "B": ROWS_B, "C": ROWS_C, "D": ROWS_D}[PAGE]
FACENUM = {"A": 60099, "B": 60098, "C": 60097, "D": 60096}[PAGE]
OUT_BIN = os.path.join(HERE, {"A": "solar-debug.bin", "B": "solar-debug-b.bin", "C": "solar-probe-c.bin", "D": "solar-probe-d.bin"}[PAGE])

# The watch REQUIRES a 0x01 background field or it won't activate the face ("didn't flash"). So use
# a PLAIN BLACK background (visually "no background") — uncompressed (NONE), like every other blob.
def build():
    shutil.rmtree(OUT, ignore_errors=True); os.makedirs(OUT)   # WIPE stale glyphs — dawft globs the
    # folder, so leftovers from prior builds corrupt blob assembly (empty/garbled blobs). MUST clean.
    bg = Image.new("RGB", (W, H))          # solid black (BG_TOP/BG_BOT are black)
    d = ImageDraw.Draw(bg); lf = ImageFont.truetype(F_LBL, 12)
    for i, (label, fields, color, inj) in enumerate(ROWS):     # tiny labels so the probe is readable
        y = ROW_Y0 + i * (ROW_H + ROW_GAP)
        d.text((4, y + ROW_H / 2 - 7), label, font=lf, fill=(STAR if inj else LBL))
    bg.save(os.path.join(OUT, "000.bmp"))      # bg = blob 000, INDEX-named

    # INDEX-based blobs + faceData WITHOUT per-field filenames (like the seed / build_tou). dawft
    # then packs blob N from {N}.bmp regardless of field type — so UNKNOWN codes get ALL their frames
    # (the filename+auto-increment mode only packed frame 0 for unknown codes -> empty blobs -> garble).
    blobs = 1
    face = ["fileType       C", "fileID         0x81", "", f"faceNumber     {FACENUM}", "",
            "#              TYPE  INDEX      X    Y    W    H",
            "faceData       0x01    000      0    0  240  284          # BACKGROUND (plain black)"]
    for i, (label, fields, color, inj) in enumerate(ROWS):
        y = ROW_Y0 + i * (ROW_H + ROW_GAP)
        fx = FIELD_X
        for (ftype, bw, texts) in fields:
            oidx = blobs
            for t in texts:
                tile(t, bw, ROW_H, y, color).save(os.path.join(OUT, f"{blobs:03d}.bmp"))   # INDEX-named
                blobs += 1
            face.append(f"faceData       0x{ftype:02x}    {oidx:03d}    {fx:>3}  {y:>3}   {bw}   {ROW_H}          # {label}")
            fx += bw + 3
    face += ["", "#             INDEX  CTYPE"]
    face += [f"blobCompression {j:03d}  NONE" for j in range(blobs)]   # ALL uncompressed (incl. black bg)
    ndata = sum(len(f[1]) for f in ROWS) + 1   # +1 for the 0x01 background field
    face.insert(2, f"dataCount      {ndata}")
    face.insert(3, f"blobCount      {blobs}")
    with open(os.path.join(OUT, "watchface.txt"), "w") as f:
        f.write("\n".join(face) + "\n")

    out_bin = OUT_BIN
    r = subprocess.run([DAWFT, "create", f"folder={OUT}", "fileType=C", out_bin], capture_output=True, text=True)
    if r.stderr.strip(): print(r.stderr[-300:])
    print("fields:", ndata - 1, "| blobs:", blobs, "| ->", os.path.getsize(out_bin) if os.path.exists(out_bin) else "FAILED", "bytes")

if __name__ == "__main__":
    build()
