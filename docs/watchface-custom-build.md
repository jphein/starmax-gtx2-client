# Custom GTX2 watch-face — build recipe (file-build PoC)

A **repeatable recipe** for producing a valid custom GTX2 dial `.bin`, verified by an actual
proof-of-concept built from a stock dial (2026-07-11). This is the **file-build half only** —
uploading the result over BLE is still blocked on decoding the install/switch opcodes (only the
read-only `0x16` catalog is captured; see `watchface-format.md` §3). The PoC here is structurally
valid and diffs cleanly against a stock dial; **on-watch acceptance is unverified** until the
upload path exists.

Format reference: `watchface-format.md`. In short, a GTX2 dial `.bin` is a **ZIP** of a
`dial.json` manifest + loose assets (**PNG = RGBA8888**, **BMP = RGB565 target**) under a
`firmware/` tree (optionally inside a numeric slot dir).

---

## PoC summary (what was built and proven)

Source: `watchfaces/cw07630401.bin` (stock digital dial). Output: **`watchfaces/custom/cw07_poc.bin`**.

Two visible, structure-preserving edits:
- **Asset path:** recolored the background `firmware/Bg_0565.bmp` (35% purple wash; mean pixel
  delta **21.1/255**). Before/after renders: `scratch/watchface-format/custom-build/bg_{stock,mod}_preview.png`.
- **Manifest path:** edited `firmware/dial.json` **values only** — `name`, one element `color`
  (`#FFFFFF → #00E5FF` on the step data-ring), one element `x` (calling icon `58 → 98`).

Verified (commands in the Validation section):
- Output is a valid ZIP (`PK\x03\x04`), **270,633 B** vs stock 275,374 B (same ballpark).
- **Identical 132-entry file set** vs stock.
- **Only 2 files differ** from stock (the two we touched) — confirmed by full md5 tree diff.
- `dial.json`: top-level keys identical, 21/21 items, **every item key-set identical**, exactly
  **3 value diffs** (our edits), parses straight from the packed `.bin`.
- Asset formats intact: background = 24-bit BMP 466×466; on-watch preview = 256×256 BMP present;
  app preview = 466×466 RGBA PNG present; glyphs = RGBA PNG.

Runnable build script: `scratch/watchface-format/custom-build/build_poc.py`.

---

## Prerequisites

- `unzip` / `zip` (system).
- Python + **Pillow** for the BMP recolor / preview regen. Reuse the tools venv:
  `tools/unpack_clock_res/.venv/bin/python` (has `lz4` + `pillow`).

---

## Recipe

### 1. Unpack a stock dial (template)
```bash
cd /home/jp/Projects/smartwatch
unzip -o watchfaces/cw07630401.bin -d build/          # yields build/2/{app,firmware}/...
```
Pick a template close to your target style (digital: `cw07630401`/`act06120103`; analog with
`pointer` hands: `cwr01g21505`). Note whether it has a numeric **slot dir** (`2/`, `4/`) — you
must preserve it (or its absence).

### 2. Edit assets (`build/<slot>/firmware/`)
- **Background** `*_0565.bmp`: must stay **466×466, 24-bit, uncompressed (BI_RGB), bottom-up BGR,
  4-byte row padding**. Pillow does this automatically when you save an `RGB`-mode image to `.bmp`:
  ```python
  from PIL import Image
  bg = Image.open("build/2/firmware/Bg_0565.bmp").convert("RGB")   # 466x466
  # ...recolor / paste / replace pixels...
  bg.save("build/2/firmware/Bg_0565.bmp")                          # stays 24-bit BMP
  ```
  To swap in a *new* background from a PNG/JPG: open it, `.convert("RGB").resize((466,466))`, save as `.bmp`.
- **Glyphs / icons** `*_8888.png`: keep as **RGBA PNG**. Preserve the numbered naming
  (`Font_0..9`, `Week_0..6`, …) and dimensions the manifest expects.

### 3. Edit the manifest (`firmware/dial.json`) — values only
- Change **values** (`x`,`y`,`w`,`h`,`color` `#RRGGBB`, `align`, `font`, `name`, …). **Do not add
  or remove keys**, and **do not rename** an asset a widget references (`picture`,`font`,`array_img`)
  unless you also rename the file/folder.
- `resolution_ratio` and `platform` must match the device (`466x466`, `ats3085s`).
- If you edit programmatically (`json.load`→edit→`json.dump`) the whitespace normalizes — fine,
  the watch parses JSON regardless. Assert the key set is unchanged (the PoC script does this).

### 4. Regenerate previews (do not skip)
The previews are **independent images** — they will NOT reflect your asset/manifest edits unless
you regenerate them:
- `firmware/app_preview.png` — **466×466 RGBA PNG** (phone-app preview; this is the file the CDN
  serves as `<name>.png`).
- `firmware/preview_0565.bmp` — **256×256 24-bit BMP** (on-watch dial-picker thumbnail).
Render your final face (or at least composite the new background) into both.

### 5. Repack — **DEFLATE, preserve the tree**
```bash
mkdir -p watchfaces/custom
( cd build && zip -r -X -9 -q ../watchfaces/custom/mydial.bin 2/ )   # zip the SLOT dir
```
Zip **from the parent of the slot dir** so internal paths stay `2/firmware/...`. Keep directory
entries (`zip -r` includes them). Flat dials (no slot dir) → `zip -r ... firmware/`.

---

## Validation checklist (all run for the PoC)
```bash
S=watchfaces/cw07630401.bin ; P=watchfaces/custom/cw07_poc.bin
# a) valid zip + same file set
xxd -l4 "$P"                                   # 50 4b 03 04  (PK)
diff <(zipinfo -1 "$S"|sort) <(zipinfo -1 "$P"|sort)     # empty = identical entry set
# b) minimal diff: only intended files changed
diff <(unzip -p "$S" ...) ...   # or md5 the two unpacked trees; expect only your edits
# c) manifest well-formed: keys preserved, only intended value diffs, parses from the .bin
python -c "import json,zipfile; json.loads(zipfile.ZipFile('$P').read('2/firmware/dial.json'))"
# d) asset formats
unzip -p "$P" 2/firmware/Bg_0565.bmp | file -    # PC bitmap ... 466 x 466 x 24
unzip -l "$P" | grep -E "app_preview.png|preview_0565.bmp"   # previews present
```

---

## Gotchas (learned building the PoC)

1. **Repack with DEFLATE, not store.** `zip -0` (store) bloated the bundle **~4×** (1.1 MB vs
   270 KB) because the 652 KB 24-bit BMPs don't compress. Stock uses deflate. Beware: `file`
   reports `compression method=store` for a stock dial — that only describes the **leading empty
   directory entry**; the real file entries are deflated (`unzip -v` shows it).
2. **Preserve the slot dir and exact internal paths.** Zip from the slot dir's parent. A dial with
   `2/firmware/...` must stay `2/firmware/...`; don't flatten or double-nest.
3. **`_0565.bmp` is authored as a 24-bit BMP**, despite the name. The `0565` is the *on-device
   target* (RGB565); the app/firmware down-samples at pack/transfer time. Do **not** hand it a real
   16-bit BMP — match the stock (24-bit BI_RGB).
4. **Pillow stamps 96 DPI** (`3780 px/m`) into the BMP DIB header; stock leaves it 0. Harmless —
   pixel data, dimensions, bit depth, and `bits offset 54` are unchanged; the watch reads pixels,
   not DPI.
5. **Regenerate both previews** (§4) — they're separate assets. Skipping this leaves the *old*
   artwork showing in the app and the watch picker even though the face changed.
6. **`enable_pic_compress` is asset-level, not ZIP-level.** Our samples are `0` (assets not
   pre-compressed); the ZIP still deflates independently.
7. **Manifest keys are load-bearing.** Change values, not the key set. Renaming a referenced asset
   without renaming the file will break rendering.

---

## Validated vs NOT validated

- **Validated:** the `.bin` is a well-formed GTX2 dial — correct container, identical structure to
  a stock dial, correct asset encodings, parseable manifest, minimal intended diff.
- **NOT validated (needs the BLE upload path / a real device install):**
  - on-watch **rendering** of the edited face;
  - semantics of `size`, `dial_type`, `serial_number`, and how a **custom dial-Id** is assigned
    (SDK says custom range 5001–25000);
  - whether the watch/app **validates a signature or registration** before accepting a dial;
  - whether the app ships the raw `firmware/` ZIP or a **transcoded packed blob** (`watchface-format.md`
    §3.4 — the open question a dial-install capture resolves).

---

## Artifacts
- **PoC dial:** `watchfaces/custom/cw07_poc.bin` (gitignored).
- **Build script (repeatable):** `scratch/watchface-format/custom-build/build_poc.py`.
- **Proof renders:** `scratch/watchface-format/custom-build/bg_stock_preview.png`,
  `bg_mod_preview.png`.
- **Staged tree:** `scratch/watchface-format/custom-build/stage/2/`.
