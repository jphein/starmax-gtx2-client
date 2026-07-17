#!/usr/bin/env python3
"""Build the big-SoC-hero MoYoung face by ADAPTING the proven reference structure.

The saga's lesson: a face renders on this MOY-ERJ3 only with (a) 240x284 resolution,
(b) the reference's full 18-field structure, and (c) a UNIQUE faceNumber (not a cached
store-dial id). So we template from the real CDN face `erj3_ref_20078` and change only what
we need — keeping every field/blob that makes it render:

  - blob 000  BACKGROUND  -> our dithered 240x284 solar gradient       (issue 4: RGB565 banding)
  - blob 092  PREVIEW     -> a 140x163 solar thumbnail                 (issue 2: carousel image)
  - WEATHER_TEMP_CA (0xd8, blobs 053-065): ENLARGE to the hero SoC%, glyphs rendered over OUR
    background so their edges blend (issue 3: no mountain-bg AA haloes)
  - TIME (blobs 011-020): our clock digits, same halo-free technique
  - faceNumber 20078 -> 60002 (unique)
  - everything else (UNKNOWN fields, HR/KCAL/STEPS/BATT, DAY_NAME, DAY_NUM/MONTH, AM/PM) kept
    from the reference so the structure still renders. (Trim/redesign in later iterations.)

Dithering is Y-only (x-invariant) so the centre-aligned hero + clock digits, composited over
the per-row bg colour, stay seamless when the firmware repositions them.
"""
import math, os, shutil, subprocess
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
REF_DUMP = os.path.join(HERE, "..", "..", "scratch", "moy-ref", "erj3_ref_20078_dump")
WORK = os.path.join(HERE, "..", "..", "scratch", "moy-ref", "hero_work")
OUT_BIN = os.path.join(HERE, "..", "..", "scratch", "moy-ref", "solar-hero.bin")
DAWFT = os.path.join(HERE, "..", "..", "scratch", "moy-probe", "dawft", "dawft")

W, H = 240, 284
BG_TOP, BG_BOT = (13, 19, 34), (5, 8, 15)
GLOW_RGB, GLOW_Y, GLOW_SIG, GLOW_AMP = (255, 170, 62), 150, 46.0, 0.30
HERO_RGB, PCT_RGB, CLOCK_RGB = (255, 201, 74), (245, 176, 62), (238, 244, 251)
POSTERIZE = 6
F_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
F_COND = "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf"
BAYER4 = [0, 2, 3, 1]   # ordered dither pattern (Y only -> x-invariant)

def _clamp(v): return max(0, min(255, int(round(v))))

def _q565(v, step, y):
    """Quantize channel value v to its RGB565 grid step, with an ordered Y-dither so adjacent
    rows straddle the grid and the gradient's banding breaks up. x-invariant (depends on y only)."""
    t = (BAYER4[y % 4] + 0.5) / 4.0 - 0.5   # -0.5 .. +0.5
    return _clamp(round(v / step + t) * step)

def bg_col(y, dither=True):
    """x-invariant background colour at row y (vertical gradient + amber sun-horizon).
    dither=True (bg image): ordered Y-dither to break RGB565 banding.
    dither=False (glyph-tile backings): smooth — dithered backings destroy RLE (the noisy
    per-row values don't compress), so glyphs are composited over the smooth bg and drawn over
    the dithered bg; the tiny dark-navy margin difference is imperceptible."""
    t = y / (H - 1)
    r = BG_TOP[0] + (BG_BOT[0]-BG_TOP[0])*t; g = BG_TOP[1] + (BG_BOT[1]-BG_TOP[1])*t; b = BG_TOP[2] + (BG_BOT[2]-BG_TOP[2])*t
    w = GLOW_AMP * math.exp(-((y - GLOW_Y) ** 2) / (2 * GLOW_SIG ** 2))
    r += (GLOW_RGB[0]-r)*w; g += (GLOW_RGB[1]-g)*w; b += (GLOW_RGB[2]-b)*w
    if dither:
        return (_q565(r, 8, y), _q565(g, 4, y), _q565(b, 8, y))   # RGB565 steps: R/B=8, G=4
    return (_clamp(r), _clamp(g), _clamp(b))

def make_bg():
    im = Image.new("RGB", (W, H)); px = im.load()
    for y in range(H):
        c = bg_col(y)
        for x in range(W): px[x, y] = c
    return im

def glyph_tile(text, box_w, box_h, y0, font_path, size, color, levels=POSTERIZE):
    """Glyph composited over the exact per-row (dithered) bg -> seamless + halo-free."""
    S = 4
    mask = Image.new("L", (box_w*S, box_h*S), 0); dm = ImageDraw.Draw(mask)
    bf = ImageFont.truetype(font_path, size*S); bb = dm.textbbox((0, 0), text, font=bf)
    dm.text(((box_w*S-(bb[2]-bb[0]))/2 - bb[0], (box_h*S-(bb[3]-bb[1]))/2 - bb[1]), text, font=bf, fill=255)
    mask = mask.resize((box_w, box_h), Image.LANCZOS); mpx = mask.load()
    out = Image.new("RGB", (box_w, box_h)); opx = out.load(); step = 255.0/(levels-1)
    for j in range(box_h):
        bg = bg_col(y0 + j, dither=False)   # smooth backing -> compact RLE (see bg_col docstring)
        for i in range(box_w):
            a = int(round(round(mpx[i, j]/step)*step))
            opx[i, j] = bg if a <= 0 else color if a >= 255 else (
                bg[0]+(color[0]-bg[0])*a//255, bg[1]+(color[1]-bg[1])*a//255, bg[2]+(color[2]-bg[2])*a//255)
    return out

# ---- hero + clock geometry (in the reference's 240x284 canvas) ----
HERO_Y, HERO_DW, HERO_PW, HERO_H = 40, 50, 64, 84    # SoC% hero, centred at x=120
HERO_FONT, PCT_FONT = 74, 58
CLOCK_Y, CLOCK_DW, CLOCK_H = 155, 33, 44             # keep reference TIME slot y/size
CLOCK_FONT = 40

def build():
    shutil.rmtree(WORK, ignore_errors=True); shutil.copytree(REF_DUMP, WORK)
    bg = make_bg()                                                            # issue 4: dithered bg
    # bake the clock ":" separator into the gap between TIME H2 (ends x87) and M1 (x117);
    # our solar bg lacks the reference's separator. Sits where no digit draws.
    dsep = ImageDraw.Draw(bg); sf = ImageFont.truetype(F_BOLD, 40)
    sb = dsep.textbbox((0, 0), ":", font=sf)
    dsep.text((102 - (sb[2]-sb[0])/2 - sb[0], CLOCK_Y + CLOCK_H/2 - (sb[3]+sb[1])/2), ":", font=sf, fill=CLOCK_RGB)
    bg.save(os.path.join(WORK, "000.bmp"))

    # HERO SoC% — WEATHER_TEMP_CA blobs 053..065 (0-9, minus(blank), %, %)
    for n in range(10):
        glyph_tile(str(n), HERO_DW, HERO_H, HERO_Y, F_BOLD, HERO_FONT, HERO_RGB).save(os.path.join(WORK, f"{53+n:03d}.bmp"))
    glyph_tile(" ", HERO_DW, HERO_H, HERO_Y, F_BOLD, HERO_FONT, HERO_RGB).save(os.path.join(WORK, "063.bmp"))  # minus: blank
    glyph_tile("%", HERO_PW, HERO_H, HERO_Y, F_BOLD, PCT_FONT, PCT_RGB).save(os.path.join(WORK, "064.bmp"))
    glyph_tile("%", HERO_PW, HERO_H, HERO_Y, F_BOLD, PCT_FONT, PCT_RGB).save(os.path.join(WORK, "065.bmp"))

    # CLOCK — TIME blobs 011..020 (digits 0-9), halo-free over our bg
    for n in range(10):
        glyph_tile(str(n), CLOCK_DW, CLOCK_H, CLOCK_Y, F_BOLD, CLOCK_FONT, CLOCK_RGB).save(os.path.join(WORK, f"{11+n:03d}.bmp"))

    # PREVIEW thumbnail 140x163 (issue 2): scaled solar bg + a bold "%" motif
    prev = make_bg().resize((140, 163), Image.LANCZOS); d = ImageDraw.Draw(prev)
    pf = ImageFont.truetype(F_BOLD, 64); tb = d.textbbox((0, 0), "%", font=pf)
    d.text((70-(tb[2]-tb[0])/2-tb[0], 82-(tb[3]-tb[1])/2-tb[1]), "%", font=pf, fill=HERO_RGB)
    prev.save(os.path.join(WORK, "092.bmp"))

    # rewrite watchface.txt: unique faceNumber + enlarge WEATHER_TEMP_CA to the hero
    wf = os.path.join(WORK, "watchface.txt"); lines = open(wf).read().splitlines()
    out = []
    for ln in lines:
        if ln.startswith("faceNumber"):
            out.append("faceNumber      60002")
        elif "0xd8" in ln and "WEATHER_TEMP_CA" in ln:
            out.append(f"faceData        0xd8    053    120   {HERO_Y}   {HERO_DW}   {HERO_H}          # WEATHER_TEMP_CA (SoC%% hero)")
        elif ln.startswith("blobCompression"):
            # the reference stored WEATHER_TEMP blobs 053-065 as NONE (its glyphs were tiny);
            # our enlarged hero glyphs must be RLE'd or they bloat to raw (8.4KB each).
            idx = int(ln.split()[1])
            out.append(f"blobCompression {idx:03d}  TRY_RLE" if 53 <= idx <= 65 else ln)
        else:
            out.append(ln)
    open(wf, "w").write("\n".join(out) + "\n")

    # subprocess with arg-list (not os.system) — no shell, no injection surface
    with open("/tmp/hero.log", "w") as log:
        subprocess.run([DAWFT, "create", f"folder={WORK}", "fileType=C", OUT_BIN],
                       stdout=log, stderr=subprocess.STDOUT, check=False)
    print("built", OUT_BIN)

if __name__ == "__main__":
    build()
