#!/usr/bin/env python3
"""Build THREE PG&E-TOU-period variants of solar-hero5 (offline, NO flash).

Each face is IDENTICAL in LAYOUT to solar-hero5 (shifted sun + big live-SoC hero on
WEATHER_TEMP, clock on TIME, date line "WED 07-18", watch-battery top-right) but is
COLOR-THEMED per rate period so the whole face reads as the period at a glance, plus a
baked static LABEL banner in the clear sky band between the hero and the clock.

  solar-offpeak.bin  faceNumber 60002  GREEN   label "OFF-PEAK"   (cheap, relaxed)
  solar-partial.bin  faceNumber 60003  AMBER   label "PART PEAK"  (moderate)
  solar-peak.bin     faceNumber 60004  RED     label "PEAK"       (expensive, conserve)

Unique faceNumbers => the three coexist as distinct display-list slots so HA can store all
three on the watch and switch instantly via set_watch_face when the TOU period changes.

PROVEN RECIPE KEPT ON ALL THREE (from solar-hero5, do not deviate):
  * 18 faceData fields; hero 0xd8 WEATHER_TEMP_CA 24x36 single digits + last-2 double-width
    unit glyphs; clock on TIME; date (DAY_NAME/MONTH_NUM/DAY_NUM) + watch battery (BATT_CA)
    watch-native; preview blob 092 = 140x163; 240x284.
  * ALL value-driven glyph blobs (SoC / battery / date numerics / weekday) compression NONE
    (RLE garbles them); halo-free glyphs composited over each theme's per-row bg.
  * The hero band directly behind the SoC stays FLAT / X-invariant per theme (flat tinted
    sky, glow hard-clipped 6px above the hero band) so the repositioned glyphs composite
    seamlessly at every value.
  * <= 86KB each.

Because the SKY is RE-TINTED per theme, EVERY glyph (hero, clock, battery, date, weekday)
and EVERY uniform blank is REBUILT over the new per-row bg -- we cannot reuse the hero5
seed's glyph blobs. Only watchface.txt (geometry + per-blob compression) is seeded from
build5; we patch just the faceNumber.
"""
import os
import shutil
import subprocess
from PIL import Image, ImageDraw, ImageFont
import build_hero as bh

HERE = os.path.dirname(os.path.abspath(__file__))
SEED = os.path.join(HERE, "build5")          # hero5 build dir -> source of watchface.txt
DAWFT = "/home/jp/Projects/smartwatch/scratch/moy-probe/dawft/dawft"
SHIFT = 18                                    # hero5 sun+hero down-shift

# hero5 field geometry (unchanged across themes; matches build5/watchface.txt)
BATT_X, BATT_Y, BATT_DW, BATT_H, BATT_FONT = 207, 9, 10, 14, 15
DATE_Y = 203
DNUM_DW, DNUM_H, DATE_FONT = 13, 16, 18
MONTH_X, DAY_X = 114, 158
SEP_X0, SEP_X1 = 146, 154
WD_X, WD_W, WD_H, WD_FONT = 54, 40, 16, 15
WEEKDAYS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]  # 0x60 order -> 066..072

# LABEL banner: baked static text in the clear sky band between hero (ends y126) and clock
# (starts y155). NO repositioning glyph lives here except the fixed 0xd6 icon at x11-30, so
# the centred pill (kept well right of x40) never collides with any glyph composite/blank.
LBL_YC = 141                                  # banner vertical centre
LBL_H = 22
LBL_FONT = 17


THEMES = [
    dict(
        name="offpeak", face="solar-offpeak.bin", facenum=60002, label="OFF-PEAK",
        desc="GREEN off-peak: cool mint sun+glow, green panel glints & accents, bright mint-white SoC hero",
        SKY=(12, 34, 26), GROUND=(6, 18, 14),
        SUN_RGB=(120, 230, 140), SUN_CORE=(200, 255, 205), GLOW_RGB=(70, 200, 110),
        HORIZON=(34, 78, 50),
        PANEL=(28, 70, 60), PANEL_HI=(130, 220, 170), PANEL_FRM=(10, 30, 24), PANEL_GLNT=(150, 230, 175),
        HERO_RGB=(224, 255, 228), PCT_RGB=(150, 235, 165),
        CLOCK_RGB=(232, 248, 238), COLON_RGB=(120, 175, 140),
        DATE_RGB=(206, 232, 214), WD_RGB=(140, 220, 160), SEP_RGB=(120, 165, 140),
        BATT_RGB=(150, 205, 175), BATT_ICON=(110, 165, 135),
        PILL_FILL=(18, 52, 40), PILL_BORDER=(70, 200, 110), LBL_RGB=(170, 245, 185),
    ),
    dict(
        name="partial", face="solar-partial.bin", facenum=60003, label="PART PEAK",
        desc="AMBER partial-peak: warm orange sun+glow, amber panel glints & accents, pale warm-white SoC hero",
        SKY=(38, 28, 12), GROUND=(20, 14, 6),
        SUN_RGB=(255, 176, 60), SUN_CORE=(255, 214, 130), GLOW_RGB=(245, 140, 40),
        HORIZON=(96, 58, 24),
        PANEL=(86, 62, 30), PANEL_HI=(230, 180, 110), PANEL_FRM=(34, 22, 8), PANEL_GLNT=(235, 190, 120),
        HERO_RGB=(255, 244, 220), PCT_RGB=(250, 190, 90),
        CLOCK_RGB=(248, 240, 226), COLON_RGB=(180, 150, 110),
        DATE_RGB=(236, 226, 210), WD_RGB=(240, 190, 110), SEP_RGB=(180, 150, 110),
        BATT_RGB=(215, 190, 150), BATT_ICON=(170, 145, 110),
        PILL_FILL=(56, 40, 18), PILL_BORDER=(245, 140, 40), LBL_RGB=(255, 200, 110),
    ),
    dict(
        name="peak", face="solar-peak.bin", facenum=60004, label="PEAK",
        desc="RED peak: warm red sun+glow, red panel glints & accents, pale warm-white SoC hero (conserve)",
        SKY=(42, 16, 16), GROUND=(22, 8, 8),
        SUN_RGB=(255, 90, 70), SUN_CORE=(255, 160, 130), GLOW_RGB=(235, 70, 50),
        HORIZON=(98, 34, 28),
        PANEL=(92, 40, 40), PANEL_HI=(235, 140, 120), PANEL_FRM=(36, 14, 14), PANEL_GLNT=(240, 150, 130),
        HERO_RGB=(255, 232, 224), PCT_RGB=(255, 130, 105),
        CLOCK_RGB=(250, 234, 230), COLON_RGB=(185, 120, 110),
        DATE_RGB=(240, 222, 218), WD_RGB=(240, 150, 130), SEP_RGB=(185, 120, 110),
        BATT_RGB=(215, 165, 158), BATT_ICON=(170, 120, 115),
        PILL_FILL=(58, 24, 22), PILL_BORDER=(235, 70, 50), LBL_RGB=(255, 150, 130),
    ),
]


def apply_palette(t, build_dir):
    """Push a theme's palette + hero5 geometry into build_hero's module globals."""
    bh.BUILD = build_dir
    # hero5 geometry shift
    bh.SUN_CY = 30 + SHIFT       # 48
    bh.GLOW_YMAX = 66 + SHIFT    # 84 (glow clips 6px above hero band @ 90)
    bh.HERO_Y = 72 + SHIFT       # 90
    # Tighter glow than hero5 (sig 20 -> 14): green/amber tints quantize to more distinct
    # RGB565 values per row, hurting the RLE_LINE bg blob. Concentrating the glow near the
    # sun keeps most of the sky FLAT (1 run/row) so the RLE bg fits the <=86KB budget; the
    # flat tinted sky + sun + panels + label already carry the "whole-face" period colour.
    bh.GLOW_SIG = 13.0
    # palette
    for k in ("SKY", "GROUND", "SUN_RGB", "SUN_CORE", "GLOW_RGB", "HORIZON",
              "PANEL", "PANEL_HI", "PANEL_FRM", "PANEL_GLNT",
              "HERO_RGB", "PCT_RGB", "CLOCK_RGB", "COLON_RGB"):
        setattr(bh, k, t[k])


def build_scene_and_motifs(t):
    """Themed shifted-sun scene + baked motifs (battery outline, date dash, LABEL banner)."""
    bh.make_background()                 # writes <build>/000.bmp (theme sun/glow/panels + colon)
    im = bh.SCENE
    d = ImageDraw.Draw(im)

    # battery outline motif, LEFT of the (centre-aligned) battery digits (digits @188-226)
    bx0, by0, bx1, by1 = 170, BATT_Y + 1, 184, BATT_Y + 11
    d.rectangle([bx0, by0, bx1, by1], outline=t["BATT_ICON"])
    d.rectangle([bx1 + 1, by0 + 3, bx1 + 2, by1 - 3], fill=t["BATT_ICON"])

    # date '-' separator baked in the flat month/day gap (no digit lands at x146-154)
    sep_yc = DATE_Y + DNUM_H // 2
    d.rectangle([SEP_X0, sep_yc - 1, SEP_X1, sep_yc + 1], fill=t["SEP_RGB"])

    # LABEL banner (baked static). Centred at x120; width from text so it never reaches the
    # 0xd6 icon zone (x11-30). Lives in the no-glyph sky band y130-152.
    f = ImageFont.truetype(bh.F_BOLD, LBL_FONT)
    tb = d.textbbox((0, 0), t["label"], font=f)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    pad_x = 16
    pw = tw + pad_x * 2
    px0 = 120 - pw // 2
    px1 = px0 + pw
    py0 = LBL_YC - LBL_H // 2
    py1 = py0 + LBL_H
    d.rounded_rectangle([px0, py0, px1, py1], radius=LBL_H // 2,
                        fill=t["PILL_FILL"], outline=t["PILL_BORDER"], width=1)
    d.text((120 - tw / 2 - tb[0], LBL_YC - th / 2 - tb[1]), t["label"], font=f, fill=t["LBL_RGB"])

    im.save(os.path.join(bh.BUILD, "000.bmp"))
    bh._bg_cache.clear()                 # bg_col samples col-0 (sky) -> unaffected by centred motifs


def build_batt(t):
    for n in range(10):
        bh.save_blob(bh.glyph_tile(str(n), BATT_DW, BATT_H, BATT_Y, bh.F_BOLD, BATT_FONT, t["BATT_RGB"]), 43 + n)


def build_datenums(t):
    for n in range(10):                  # shared DAY_NUM(0x30)+MONTH_NUM(0x11) digits 073..082
        bh.save_blob(bh.glyph_tile(str(n), DNUM_DW, DNUM_H, DATE_Y, bh.F_BOLD, DATE_FONT, t["DATE_RGB"]), 73 + n)


def build_weekdays(t):
    for i, wd in enumerate(WEEKDAYS):    # 066..072
        bh.save_blob(bh.glyph_tile(wd, WD_W, WD_H, DATE_Y, bh.F_BOLD, WD_FONT, t["WD_RGB"]), 66 + i)


def build_preview_flat(t):
    """Carousel preview (blob 092) MUST be 140x163. FLAT (solid sun, solid panels) so RLE_LINE
    crushes it; themed + small label so the thumbnail reads as the period."""
    import math  # noqa: F401 (kept parallel to build_hero; unused solid draw)
    pw, ph = 140, 163
    im = Image.new("RGB", (pw, ph))
    px = im.load()
    hy = 122
    for y in range(ph):
        c = t["SKY"] if y < hy else t["GROUND"]
        for x in range(pw):
            px[x, y] = c
    d = ImageDraw.Draw(im)
    scx = pw // 2
    d.ellipse([scx - 15, 34, scx + 15, 64], fill=t["SUN_RGB"])   # SOLID sun (RLE-friendly, no core)
    for ci in range(5):
        x0 = 24 + ci * 19
        d.rectangle([x0, hy + 8, x0 + 15, hy + 26], fill=t["PANEL"], outline=t["PANEL_FRM"])
    f = ImageFont.truetype(bh.F_BOLD, 30)
    tb = d.textbbox((0, 0), "78%", font=f)
    d.text((scx - (tb[2] - tb[0]) / 2 - tb[0], 74), "78%", font=f, fill=t["HERO_RGB"])
    # small label under the number
    lf = ImageFont.truetype(bh.F_BOLD, 13)
    lb = d.textbbox((0, 0), t["label"], font=lf)
    d.text((scx - (lb[2] - lb[0]) / 2 - lb[0], 112 - (lb[3] - lb[1]) / 2 - lb[1]),
           t["label"], font=lf, fill=t["LBL_RGB"])
    im.save(os.path.join(bh.BUILD, "092.bmp"))


def patch_facenumber(build_dir, facenum):
    p = os.path.join(build_dir, "watchface.txt")
    out = []
    for ln in open(p).read().splitlines():
        toks = ln.split()
        if len(toks) >= 2 and toks[0] == "faceNumber":
            out.append(f"faceNumber     {facenum}")
        else:
            out.append(ln)
    open(p, "w").write("\n".join(out) + "\n")


def build_theme(t):
    build_dir = os.path.join(HERE, f"build_{t['name']}")
    if os.path.exists(build_dir):
        shutil.rmtree(build_dir)
    shutil.copytree(SEED, build_dir)     # seed watchface.txt (geometry + compression); bmps overwritten below
    apply_palette(t, build_dir)

    build_scene_and_motifs(t)            # 000 (theme scene + motifs + label)
    bh.build_blanks()                    # 001-052,066-091 blanks over new bg (some overwritten next)
    bh.build_hero()                      # 053-065 hero glyphs (HERO_Y=90)
    bh.build_clock()                     # 011-020 clock glyphs
    build_batt(t)                        # 043-052 battery digits
    build_datenums(t)                    # 073-082 date digits
    build_weekdays(t)                    # 066-072 weekday
    build_preview_flat(t)                # 092 preview
    patch_facenumber(build_dir, t["facenum"])

    out_bin = os.path.join(HERE, t["face"])
    if os.path.exists(out_bin):
        os.remove(out_bin)
    r = subprocess.run([DAWFT, "create", f"folder={build_dir}", out_bin],
                       capture_output=True, text=True)
    tail = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr.strip()
    sz = os.path.getsize(out_bin)
    print(f"[{t['name']}] {t['face']} facenum={t['facenum']} size={sz}  ({tail})")
    return out_bin


if __name__ == "__main__":
    for t in THEMES:
        build_theme(t)
    print("done")
