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
import os, subprocess
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "debug-glyphs")
os.makedirs(OUT, exist_ok=True)
DAWFT = os.environ.get("DAWFT", "/home/jp/Projects/smartwatch/scratch/moy-probe/dawft/dawft")
FDIR = "/usr/share/fonts/truetype/dejavu"
F_BOLD = os.path.join(FDIR, "DejaVuSans-Bold.ttf")
F_LBL = os.path.join(FDIR, "DejaVuSansCondensed-Bold.ttf")

W, H = 240, 284
BG_TOP, BG_BOT = (14, 20, 34), (6, 9, 16)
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
    out = Image.new("RGB", (w, h)); opx = out.load(); step = 255.0 / (POSTERIZE - 1)
    for j in range(h):
        bg = bg_col(y0 + j)
        for i in range(w):
            a = int(round(round(mpx[i, j] / step) * step))
            opx[i, j] = bg if a <= 0 else color if a >= 255 else tuple(bg[k] + (color[k] - bg[k]) * a // 255 for k in range(3))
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
import sys
PAGE = (sys.argv[1] if len(sys.argv) > 1 else "A").upper()
ROWS = {"A": ROWS_A, "B": ROWS_B, "C": ROWS_C}[PAGE]
FACENUM = {"A": 60099, "B": 60098, "C": 60097}[PAGE]
OUT_BIN = os.path.join(HERE, {"A": "solar-debug.bin", "B": "solar-debug-b.bin", "C": "solar-probe-c.bin"}[PAGE])

def build():
    bg = Image.new("RGB", (W, H)); px = bg.load()
    for y in range(H):
        c = bg_col(y)
        for x in range(W): px[x, y] = c
    d = ImageDraw.Draw(bg); lf = ImageFont.truetype(F_LBL, 13)
    for i, (label, fields, color, inj) in enumerate(ROWS):
        y = ROW_Y0 + i * (ROW_H + ROW_GAP)
        d.text((5, y + ROW_H / 2 - 7), label, font=lf, fill=(STAR if inj else LBL))
        if inj: d.text((80, y + ROW_H / 2 - 7), "*", font=lf, fill=STAR)
    d.text((FIELD_X + 2 * DIGW, ROW_Y0 + ROW_H / 2 - 8), ":", font=ImageFont.truetype(F_BOLD, 15), fill=DIG)  # clock colon
    bg.save(os.path.join(OUT, "bg000.bmp"))

    blobs, fi = 1, 0
    face = ["fileType       C", "fileID         0x81", "", f"faceNumber     {FACENUM}", "",
            "#              TYPE  INDEX      X    Y    W    H    FILENAME",
            "faceData       0x01    000      0    0  240  284    bg000.bmp   # BACKGROUND"]
    for i, (label, fields, color, inj) in enumerate(ROWS):
        y = ROW_Y0 + i * (ROW_H + ROW_GAP)
        fx = FIELD_X
        for (ftype, bw, texts) in fields:
            oidx = blobs
            base = "z" + chr(ord('a') + fi) + chr(ord('a') + fi)   # zaa, zbb, … clean letter base
            for k, t in enumerate(texts):
                tile(t, bw, ROW_H, y, color).save(os.path.join(OUT, f"{base}{k:03d}.bmp"))
            face.append(f"faceData       0x{ftype:02x}    {oidx:03d}    {fx:>3}  {y:>3}   {bw}   {ROW_H}    {base}000.bmp   # {label}")
            blobs += len(texts); fx += bw + 3
            if ftype == 0x41: fx += 8            # gap for the baked clock colon
            fi += 1
    face += ["", "#             INDEX  CTYPE"]
    face += [f"blobCompression {j:03d}  NONE" for j in range(blobs)]   # ALL uncompressed
    ndata = sum(len(f[1]) for f in ROWS) + 1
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
