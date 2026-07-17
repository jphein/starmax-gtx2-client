#!/usr/bin/env python3
"""Generate assets for the "Solar SoC" MoYoung watch face (MOY-ERJ3, 240x280, Type C).

HERO   : big solar-battery State-of-Charge %, injected via the WEATHER_TEMP_CA field
         (0xD8) driven by HA `moyoung.weather` temp. The field's two "unit" glyphs
         (normally degC/degF) are both drawn as "%", so the injected value renders as
         e.g. "78%" regardless of the watch's C/F setting.
CLOCK  : HH:MM from the watch's own TIME fields (kept synced by moyoung.set_time).
DATE   : DAY_NAME + DAY_NUM + MONTH_NAME (the watch's own calendar).

Design constraint that shapes everything:
    dawft alpha/opaque-composites every glyph over the BACKGROUND at build time, but the
    firmware REPOSITIONS value-driven fields at render time (centre-aligned hero shifts with
    2 vs 3 digits; each clock slot is fixed). A pre-baked tile only blends seamlessly if the
    background behind the field is X-INVARIANT. So the background is a purely vertical
    gradient + a horizontal amber "sun-horizon" glow (both functions of Y only) wherever a
    field sits. X-variant decoration (SOLAR caption, clock colon, accent line) is confined to
    gap bands that no shifting field overlaps. Each glyph tile is built on the exact per-row
    background colour, guaranteeing a seamless composite at any X the firmware chooses.

Outputs into ./glyphs/ : background000.bmp, wt000..012 (hero), ta000..009 (clock digits),
dn000..009 (date digits), mo000..011 (months), wd000..006 (weekdays), and watchface.txt.
Also writes ../solar-soc/preview.png : a 3x design mock with sample values.
"""
import os
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "glyphs")
os.makedirs(OUT, exist_ok=True)

W, H = 240, 280

# ---- palette -------------------------------------------------------------
BG_TOP    = (13, 19, 34)     # deep navy (y=0)
BG_BOT    = (5, 8, 15)       # near-black (y=H)
GLOW_RGB  = (255, 170, 62)   # amber sun-horizon
GLOW_Y    = 160              # glow centre (in the gap below the hero)
GLOW_SIG  = 40.0             # glow spread (px)
GLOW_AMP  = 0.34             # peak glow strength
POSTERIZE = 8                # glyph edge alpha levels (fewer = smaller RLE, slightly harder edges)

HERO_RGB  = (255, 201, 74)   # warm solar gold digits
PCT_RGB   = (245, 176, 62)   # slightly deeper amber for the "%" unit
CLOCK_RGB = (238, 244, 251)  # soft white clock
DATE_RGB  = (128, 145, 170)  # muted slate date
CAP_RGB   = (255, 208, 138)  # SOLAR caption: pale gold (reads over the glow)

FONT_DIR = "/usr/share/fonts/truetype/dejavu"
F_BOLD = os.path.join(FONT_DIR, "DejaVuSans-Bold.ttf")
F_COND = os.path.join(FONT_DIR, "DejaVuSansCondensed-Bold.ttf")

# ---- x-invariant background base colour, per row -------------------------
def _clamp(v):
    return max(0, min(255, int(round(v))))

def bg_col(y):
    """Base background colour at row y: vertical gradient + horizontal glow. X-invariant."""
    t = y / (H - 1)
    r = BG_TOP[0] + (BG_BOT[0] - BG_TOP[0]) * t
    g = BG_TOP[1] + (BG_BOT[1] - BG_TOP[1]) * t
    b = BG_TOP[2] + (BG_BOT[2] - BG_TOP[2]) * t
    w = GLOW_AMP * pow(2.718281828, -((y - GLOW_Y) ** 2) / (2 * GLOW_SIG ** 2))
    r += (GLOW_RGB[0] - r) * w
    g += (GLOW_RGB[1] - g) * w
    b += (GLOW_RGB[2] - b) * w
    return (_clamp(r), _clamp(g), _clamp(b))

def make_background():
    im = Image.new("RGB", (W, H))
    px = im.load()
    for y in range(H):
        c = bg_col(y)
        for x in range(W):
            px[x, y] = c
    d = ImageDraw.Draw(im)

    # --- x-variant decoration, ONLY in gap bands (no shifting field overlaps these) ---
    # thin amber accent line under the hero (gap band y~146)
    for i in range(2):
        yy = 146 + i
        d.line([(64, yy), (176, yy)], fill=(210, 138, 52))
    # side ticks flanking the accent (little sun rays)
    for dx in (52, 188 - 24):
        d.line([(dx, 146), (dx + 20, 146)], fill=(150, 96, 40))

    # SOLAR caption, letterspaced, centred (gap band y~152)
    cap_font = ImageFont.truetype(F_COND, 17)
    caption = "S O L A R"
    bb = d.textbbox((0, 0), caption, font=cap_font)
    cw = bb[2] - bb[0]
    d.text(((W - cw) / 2 - bb[0], 152), caption, font=cap_font, fill=CAP_RGB)

    # clock colon ':' baked between the fixed H2/M1 slots (that x-gap never holds a digit)
    col_font = ImageFont.truetype(F_BOLD, 40)
    cb = d.textbbox((0, 0), ":", font=col_font)
    colon_cy = CLOCK_Y + CLOCK_H / 2 - 1
    d.text((COLON_CX - (cb[2] - cb[0]) / 2 - cb[0],
            colon_cy - (cb[3] - cb[1]) / 2 - cb[1]), ":", font=col_font, fill=CLOCK_RGB)

    im.save(os.path.join(OUT, "background000.bmp"))
    return im

# ---- glyph tile: glyph composited over the EXACT per-row bg base (x-invariant) --------
def glyph_tile(text, box_w, box_h, y0, font, color, dy=0, levels=POSTERIZE):
    """Return an RGB tile (box_w x box_h) whose backing == the exact background at absolute
    rows y0..y0+box_h (so it composites seamlessly at any X the firmware repositions it to),
    with `text` drawn centred (nudged by dy).

    The glyph is rendered as a supersampled ALPHA MASK, downsampled for smooth edges, then the
    mask's alpha is posterized to `levels` steps and composited over the exact per-row bg
    colour. Posterizing the *mask* (not the RGB) keeps every alpha=0 pixel byte-identical to
    the real background (no tile seams) while collapsing anti-aliased edges to a few colours
    per row -> long RLE_LINE runs -> a much smaller .bin. bg colour is sampled at the exact
    1x output row, matching make_background()."""
    S = 4
    mask_big = Image.new("L", (box_w * S, box_h * S), 0)
    dm = ImageDraw.Draw(mask_big)
    bf = ImageFont.truetype(font.path, font.size * S)
    bb = dm.textbbox((0, 0), text, font=bf)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    tx = (box_w * S - tw) / 2 - bb[0]
    ty = (box_h * S - th) / 2 - bb[1] + dy * S
    dm.text((tx, ty), text, font=bf, fill=255)
    mask = mask_big.resize((box_w, box_h), Image.LANCZOS)
    mpx = mask.load()

    out = Image.new("RGB", (box_w, box_h))
    opx = out.load()
    step = 255.0 / (levels - 1)
    for j in range(box_h):
        bg = bg_col(y0 + j)
        for i in range(box_w):
            a = int(round(round(mpx[i, j] / step) * step))  # posterize alpha to `levels`
            if a <= 0:
                opx[i, j] = bg
            elif a >= 255:
                opx[i, j] = color
            else:
                opx[i, j] = (bg[0] + (color[0] - bg[0]) * a // 255,
                             bg[1] + (color[1] - bg[1]) * a // 255,
                             bg[2] + (color[2] - bg[2]) * a // 255)
    return out

class F:
    def __init__(self, path, size):
        self.path = path; self.size = size

def save(im, name):
    im.save(os.path.join(OUT, name))

# ---- geometry (must match watchface.txt) ---------------------------------
# Sizes are kept modest so the compressed .bin stays small (fewer 244B BLE chunks =
# faster, more reliable proxy upload). The hero stays dominant; the clock is secondary.
HERO_Y, HERO_H, HERO_DW, HERO_PW = 54, 80, 46, 62
CLOCK_Y, CLOCK_H, CLOCK_DW = 190, 46, 28
CLOCK_X = [52, 82, 128, 158]     # H1, H2, M1, M2 (colon baked between H2 and M1)
COLON_CX = 119
DATE_Y, DATE_H = 24, 22
DN_W, MO_W, WD_W = 13, 40, 42

def build_glyphs():
    hero_f = F(F_BOLD, 72)
    pct_f  = F(F_BOLD, 58)
    for n in range(10):
        save(glyph_tile(str(n), HERO_DW, HERO_H, HERO_Y, hero_f, HERO_RGB), f"wt{n:03d}.bmp")
    save(glyph_tile("-", HERO_DW, HERO_H, HERO_Y, hero_f, HERO_RGB), "wt010.bmp")   # minus (unused for SoC)
    save(glyph_tile("%", HERO_PW, HERO_H, HERO_Y, pct_f, PCT_RGB), "wt011.bmp")     # unit glyph A (degC slot)
    save(glyph_tile("%", HERO_PW, HERO_H, HERO_Y, pct_f, PCT_RGB), "wt012.bmp")     # unit glyph B (degF slot)

    clock_f = F(F_BOLD, 42)
    for n in range(10):
        save(glyph_tile(str(n), CLOCK_DW, CLOCK_H, CLOCK_Y, clock_f, CLOCK_RGB), f"ta{n:03d}.bmp")

    dn_f = F(F_BOLD, 20)
    for n in range(10):
        save(glyph_tile(str(n), DN_W, DATE_H, DATE_Y, dn_f, DATE_RGB), f"dn{n:03d}.bmp")

    mo_f = F(F_COND, 19)
    months = ["JAN","FEB","MAR","APR","MAY","JUN","JUL","AUG","SEP","OCT","NOV","DEC"]
    for i, m in enumerate(months):
        save(glyph_tile(m, MO_W, DATE_H, DATE_Y, mo_f, DATE_RGB), f"mo{i:03d}.bmp")

    wd_f = F(F_COND, 19)
    days = ["SUN","MON","TUE","WED","THU","FRI","SAT"]
    for i, w in enumerate(days):
        save(glyph_tile(w, WD_W, DATE_H, DATE_Y, wd_f, DATE_RGB), f"wd{i:03d}.bmp")

# ---- watchface.txt -------------------------------------------------------
def write_watchface_txt():
    # blob index layout
    lines = []
    lines.append("fileType       C")
    lines.append("fileID         0x81")
    lines.append("dataCount      9")
    lines.append("blobCount      83")
    lines.append("faceNumber     60001")
    lines.append("")
    lines.append("#              TYPE  INDEX      X    Y    W    H    FILENAME")
    lines.append(f"faceData       0x01    000      0    0  240  280    background000.bmp   # BACKGROUND")
    lines.append(f"faceData       0xD8    001    120   {HERO_Y}   {HERO_DW}   {HERO_H}    wt000.bmp           # SoC%% hero (WEATHER_TEMP_CA)")
    lines.append(f"faceData       0x40    014    {CLOCK_X[0]:>3}  {CLOCK_Y}   {CLOCK_DW}   {CLOCK_H}    ta000.bmp           # TIME_H1")
    lines.append(f"faceData       0x41    024    {CLOCK_X[1]:>3}  {CLOCK_Y}   {CLOCK_DW}   {CLOCK_H}    ta000.bmp           # TIME_H2")
    lines.append(f"faceData       0x43    034    {CLOCK_X[2]:>3}  {CLOCK_Y}   {CLOCK_DW}   {CLOCK_H}    ta000.bmp           # TIME_M1")
    lines.append(f"faceData       0x44    044    {CLOCK_X[3]:>3}  {CLOCK_Y}   {CLOCK_DW}   {CLOCK_H}    ta000.bmp           # TIME_M2")
    lines.append(f"faceData       0x30    054    105   {DATE_Y}   {DN_W}   {DATE_H}    dn000.bmp           # DAY_NUM")
    lines.append(f"faceData       0x10    064    143   {DATE_Y}   {MO_W}   {DATE_H}    mo000.bmp           # MONTH_NAME")
    lines.append(f"faceData       0x60    076     57   {DATE_Y}   {WD_W}   {DATE_H}    wd000.bmp           # DAY_NAME")
    lines.append("")
    lines.append("# Compress every blob. dawft's C initializer only sets blob 0, so all others")
    lines.append("# default to NONE unless we ask. Our glyph tiles are an x-invariant gradient")
    lines.append("# with a solid-colour glyph -> long per-row runs -> RLE_LINE shrinks them hugely.")
    lines.append("#             INDEX  CTYPE")
    for i in range(83):
        lines.append(f"blobCompression {i:03d}  TRY_RLE")
    lines.append("")
    with open(os.path.join(OUT, "watchface.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")

# ---- design preview (independent of dawft) -------------------------------
def make_preview(bg):
    im = bg.copy()
    def paste_word(word, cx, y0, box_h, font, color, box_w=None):
        # centre a word around cx at rows y0..y0+box_h using bg-matched tile
        if box_w is None:
            tmp = ImageDraw.Draw(Image.new("RGB", (10, 10)))
            bf = ImageFont.truetype(font.path, font.size)
            bb = tmp.textbbox((0, 0), word, font=bf)
            box_w = bb[2] - bb[0] + 8
        t = glyph_tile(word, box_w, box_h, y0, font, color)
        im.paste(t, (int(cx - box_w / 2), y0))
    # hero "78%" centred on x=120
    dig = F(F_BOLD, 72); pf = F(F_BOLD, 58)
    parts = [("7", HERO_DW, dig, HERO_RGB), ("8", HERO_DW, dig, HERO_RGB), ("%", HERO_PW, pf, PCT_RGB)]
    total = sum(p[1] for p in parts) + 2 * (len(parts) - 1)
    x = int(120 - total / 2)
    for txt, bw, fnt, col in parts:
        im.paste(glyph_tile(txt, bw, HERO_H, HERO_Y, fnt, col), (x, HERO_Y)); x += bw + 2
    # clock 14:32 at fixed slots
    cf = F(F_BOLD, 42)
    for txt, cx in zip(["1", "4", "3", "2"], CLOCK_X):
        im.paste(glyph_tile(txt, CLOCK_DW, CLOCK_H, CLOCK_Y, cf, CLOCK_RGB), (cx, CLOCK_Y))
    # date WED 16 JUL
    im.paste(glyph_tile("WED", WD_W, DATE_H, DATE_Y, F(F_COND, 19), DATE_RGB), (57, DATE_Y))
    im.paste(glyph_tile("1", DN_W, DATE_H, DATE_Y, F(F_BOLD, 20), DATE_RGB), (105, DATE_Y))
    im.paste(glyph_tile("6", DN_W, DATE_H, DATE_Y, F(F_BOLD, 20), DATE_RGB), (105 + DN_W + 2, DATE_Y))
    im.paste(glyph_tile("JUL", MO_W, DATE_H, DATE_Y, F(F_COND, 19), DATE_RGB), (143, DATE_Y))
    im.resize((W * 3, H * 3), Image.NEAREST).save(os.path.join(HERE, "preview.png"))

if __name__ == "__main__":
    bg = make_background()
    build_glyphs()
    write_watchface_txt()
    make_preview(bg)
    print("assets written to", OUT)
