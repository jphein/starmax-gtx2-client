# FA EE EB DE OTA container — byte-map & repack spec

**Agent:** Nebula · **Date:** 2026-07-11 · **Mode:** read-only (file analysed with Python; nothing flashed/modified)
**Sample:** `firmware/cb05_yhzn01_v1.0.3_20241218_02.ota` — size **2,148,064 = 0x20C6E0** (single sample; formulae marked `[1-sample]` need a 2nd image to lock)
**Method:** `scratch/firmware-research/{crc_probe,inner_probe,word2c_probe}.py` (re-runnable). All multi-byte fields **little-endian**.
**Legend:** `[C]` CONFIRMED (CRC brute-reproduced / arithmetic-exact) · `[E]` empirical single-sample · `[?]` unresolved

## TL;DR for repack
- **Outer integrity gate:** `crc32@0x04 = zlib.crc32(file[0x2C:EOF])` → reproduces stored `0xE6E6BB23`. **[C]**
- **Inner image gate:** `crc32@0x38 = zlib.crc32(file[0x6C : 0x6C+0x20A1F4])` → reproduces stored `0xE78749BE`. **[C]**
- Both are stock **CRC-32/ISO-HDLC (zlib)**. **No signature, no hash, no encryption at any layer** — repack needs no key.
- One residual 32-bit field (`word@0x2C = 0xA578875A`) has undetermined coverage — see §4. It does **not** gate whether the format is signed (it isn't); it's a checksum/ID to reproduce or test-around.

---

## 1. Layering overview
```
OUTER "FA EE EB DE" container (44-byte header @0x00, one TOC entry "zephyr.bin" = whole payload)
 └─ payload [0x2C .. EOF]  (opaque to outer; CRC32 @0x04 covers ALL of it)
     └─ INNER vendor multi-section image (its own mini-directory):
         ├─ section 0: "firmware/zephyr.bin"  desc@0x2C (64B) + data@0x6C..0x20A260  (the whole RTOS: mbrec+recovery+app+…)
         └─ section 1: "sdfs.bin"             dir-entry@0x20A260 (32B) + data (~9 KB tail)
```
Outer `file_count=1`; the multi-section structure lives one layer down. `app.bin` (the Zephyr app) is a sub-region **inside section 0's data** (token scan located `mbrec`/`app.bin`/`recovery` within `0x6C..0x20A260`).

## 2. OUTER container header — bytes `0x00–0x2B` (44 bytes)
| Off | Sz | Field | Value (this image) | Meaning / status |
|----|----|-------|--------------------|------------------|
| 0x00 | 4 | `magic` | `FA EE EB DE` (LE `0xDEEBEEFA`) | container magic **[C]** |
| 0x04 | 4 | `payload_crc32` | `0xE6E6BB23` | **zlib.crc32(file[0x2C:EOF])** — reproduced exactly **[C]** |
| 0x08 | 4 | `total_size` | `0x0020C70C` | `= filesize + 0x2C` (`= off@0x24 + len@0x28 + 0x2C`). Size field, not a CRC **[E,1-sample]** |
| 0x0C | 4 | `file_count` | `0x00000001` | # of outer TOC entries **[E]** |
| 0x10 | 4 | `version/flags` | `0x00000FD9` | not a CRC (4057); likely version/build/flags — indexes into code region, not a checksum **[E]** |
| 0x14 | 16 | `name[16]` | `"zephyr.bin"` (NUL-padded) | TOC entry-0 name **[C]** |
| 0x24 | 4 | `offset` | `0x0000002C` (44) | payload start = end of this header **[C]** |
| 0x28 | 4 | `length` | `0x0020C6B4` (2,148,020) | payload length; `off+len = 0x20C6E0 = EOF` **[C]** |

`crc32@0x04` covers the payload **including** its 56 trailing zero bytes (declared length runs to EOF). Content’s last non-zero byte is at `0x20C6A7`.

## 3. INNER section 0 header — "firmware/zephyr.bin", bytes `0x2C–0x6B` (64 bytes)
| Off | Sz | Field | Value | Meaning / status |
|----|----|-------|-------|------------------|
| 0x2C | 4 | `checksum_A` | `0xA578875A` | **UNRESOLVED** coverage (see §4) `[?]` |
| 0x30 | 8 | `reserved` | `0` | zero |
| 0x38 | 4 | `data_crc32` | `0xE78749BE` | **zlib.crc32(file[0x6C : 0x6C+0x20A1F4])** — reproduced exactly **[C]** |
| 0x3C | 4 | `data_len` | `0x0020A1F4` (2,138,612) | inner image length **[C]** |
| 0x40 | 4 | `data_len_2` | `0x0020A1F4` | duplicate length (orig/load size) **[E]** |
| 0x44 | ~8 | `pad` | `00 CC CC CC CC CC CC CC` | `0x00` then `0xCC` filler **[E]** |
| 0x4C | 20 | `name` | `"firmware/zephyr.bin"` + NUL | section name (NUL/zero-padded to 0x6C) **[C]** |
| 0x6C | — | **DATA** | — | inner image begins here **[C]** |

## 4. Unresolved field `word@0x2C = 0xA578875A`  `[?]`
Ruled out (none reproduce it): zlib-CRC32 **and** Actions additive-sum (`sum(u32)` and `0xFFFFFFFF-sum`) over — inner data `[0x6C:IDE]`, `[0x6C:content_end]`, `[0x6C:EOF]`; the 64-B descriptor `[0x2C:0x6C]` / `[0x30:0x6C]`; descriptor+data `[0x2C:IDE]`; data+descriptor; self-zeroed descriptor+data (0x2C and/or 0x38 fields zeroed); and simple transforms of `data_crc32` (`~`, `^0xFFFFFFFF`). It is a distinct value, so it covers a range/data I haven't hit.
Most likely a secondary section checksum or build ID. **Not** a signature (32-bit; format is otherwise all-CRC). Close it by: (a) a device-accept test with only `@0x38`+`@0x04` updated, or (b) more offline RE across a 2nd firmware sample.

## 5. INNER section 1 — "sdfs.bin", 32-byte dir-entry @`0x20A260`
`name[12]="sdfs.bin"` · `+0x0C=0x00000002` (type?) · `+0x10=0x00002480` (size≈9 KB tail) · `+0x14=0` · `+0x18=0x49DE21BB` · `+0x1C=0x99C13D1A` (checksum-ish). **Different descriptor shape than section 0** (name-first, 32 B) — vendor quirk; resembles Actions `ota_dir_entry`. Not app-relevant; documented for completeness.

## 6. Repack recipe (modify app.bin → valid FA EE EB DE image)
`app.bin` is inside section-0 data (`0x6C..0x20A260`). After editing those bytes:
1. **Keep the total size identical** if possible (patch in place / re-pad) so offsets/lengths don’t shift. If size changes, update `data_len@0x3C`+`@0x40`, section-1 offset, `length@0x28`, and `total_size@0x08`.
2. Recompute **inner** `data_crc32@0x38 = zlib.crc32(file[0x6C : 0x6C+data_len])`; write LE.
3. Resolve/repro **`checksum_A@0x2C`** (§4) — or test whether the device ignores it.
4. Recompute **outer** `payload_crc32@0x04 = zlib.crc32(file[0x2C : EOF])`; write LE. **(do this LAST — it covers @0x38 and @0x2C.)**
5. If filesize changed, set `total_size@0x08 = filesize + 0x2C`.
6. BLE DFU transport recomputes per-chunk **CRC-16/XMODEM** on the fly (Lucid; not stored in the file).

Order matters: inner CRC (@0x38) → checksum_A (@0x2C) → outer CRC (@0x04), because the outer CRC covers the entire payload incl. both inner fields.

## 7. Confidence
- Two image-gating CRC-32 ranges: **CONFIRMED** (brute-reproduced). Container is **checksum-only, unsigned, unencrypted** — reinforces the DFU verdict.
- Field semantics (`total_size`, `version/flags`, `data_len_2`, section-1 layout): single-sample inference — verify against a 2nd image before trusting the formulae.
- `checksum_A@0x2C`: **unresolved** — the one gap before a fully deterministic blind repack.
