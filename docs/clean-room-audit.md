# Clean-room compliance audit — Starmax GTX2 coordinator (upstream PR)

**Why:** Gadgetbridge's `CONTRIBUTING.md` rejects contributions "derived from leaked, proprietary, decompiled, or confidential sources." Our clean basis is our **own BLE captures**; the **Runmefit iOS SDK headers** and any **smali decompile** are barred. This audit finds every place SDK-derived material has leaked into the PR-bound artifacts and says how to fix each.
**Scope audited:** `docs/protocol-spec.md`, `scratch/upstream/device-request-draft.md`, the `starmax/*` code (read-only), `docs/runmefit-sdk-opcodes.md`, plus a repo-wide fingerprint sweep of all `docs/`+`scratch/`.
**Read-only on the Gadgetbridge tree** — code fixes are for morpheus; I only flag with `file:line`.

---

## VERDICT (TL;DR)

🟢 **The substance is clean-room-safe. The contamination is SDK-symbol *garnish*, not load-bearing facts.**

- Every opcode in `protocol-spec.md`'s master table has a **real captured-byte example**; every genuinely-SDK-only item (sport-history `0x61/0xE1`, dial-switch `0xED`, category 1/7 identity, weather code range) is **already marked UNRESOLVED / "needs fresh capture."**
- Therefore **no protocol fact must be dropped or re-derived.** The fix is mechanical: **strip SDK method names, SDK opcode numbers, `REV_TYPE`, and `ST*` struct names** wherever they annotate capture-derived content.
- Contamination is concentrated: **2 code comments**, **1 line in the public draft**, **~26 annotation sites in the internal spec**, and **1 file that is SDK-derived by design** (needs a quarantine banner).

**Priority by exposure (fix top-down):**
| # | Artifact | Ships in PR? | Sites | Effort |
|---|---|---|---|---|
| 1 | `starmax/*` code comments | **YES** (in the diff) | 2 | trivial |
| 2 | `scratch/upstream/device-request-draft.md` | **YES** (public issue) | 1 | trivial |
| 3 | `docs/runmefit-sdk-opcodes.md` banner | must be **excluded** | file | trivial |
| 4 | `docs/gadgetbridge-patterns.md:233` (my doc — steers coder to SDK) | no (internal) | 1 | trivial |
| 5 | `docs/protocol-spec.md` (parent of the code) | no (internal, has PII) | ~26 | mechanical |
| 6 | `docs/watchface-format.md` + `watchface-custom-build.md` | no (post-MVP) | many | later |
| — | `firmware-dfu.md`, `capture-guide.md` "SDK" | n/a | — | **benign, no action** |

---

## 1. 🔴 `docs/runmefit-sdk-opcodes.md` — add a quarantine banner (audit item 3)

**Status: SDK-derived BY DESIGN, and NOT marked "do-not-ship."** Its own header (`:3-12`) says it's *"quoted verbatim from a header"* of the Runmefit iOS SDK — but there is **no warning against PR inclusion**. It is even woven into the workflow (`capture-guide.md:36`, `gadgetbridge-patterns.md:233`, `decode-notes.md:55` all point to it).

**Fix:** prepend a banner (morpheus/JP — this is a docs edit, not the GB tree). Recommended text:
```markdown
> 🔒 PRIVATE RESEARCH ONLY — DO NOT INCLUDE IN, ATTACH TO, OR CITE FROM THE GADGETBRIDGE PR.
> This file is derived verbatim from the proprietary Runmefit iOS SDK headers. Gadgetbridge's
> clean-room policy rejects anything derived from proprietary/decompiled/leaked sources. Keep it
> out of the upstream lineage entirely: its symbol names must never appear in committed code,
> comments, commit messages, the device-request issue, or any attached capture/notes. The
> coordinator must be justifiable from our own BLE captures (decode-notes.md / protocol-spec.md
> capture examples) alone. Use this file only as a private sanity-check.
```
It's fine to *keep* the file as private research — it just must be quarantined, never referenced from anything public.

---

## 2. 🔴 `starmax/*` code — 2 comment citations (audit item 2, READ-ONLY → morpheus fixes)

The code **logic is clean** — framing, CRC, protobuf are all capture-derived, no SDK symbols in any executable path. Only **two comments** cite SDK material, and both ship in the PR diff:

| file:line | current comment | problem | recommended reword |
|---|---|---|---|
| `service/devices/starmax/StarmaxSupport.kt:168` | `// Opcodes referenced from decode-notes.md / runmefit-sdk-opcodes.md.` | names the SDK-derived doc in a shipping comment | `// Opcodes as observed in our BLE captures (see docs/decode-notes.md, docs/protocol-spec.md).` |
| `service/devices/starmax/StarmaxSupport.kt:188` | `// TODO wave 2: health-history read (SDK 0x61 -> 0xE1 block) for HR / SpO2 / steps / sleep,` | cites SDK opcodes `0x61/0xE1` — **and it's less accurate than our own captures** | `// TODO wave 2: health-history read via 0x0e flag=1 per-category sync (HR/SpO2/steps/sleep); see protocol-spec §6.` |

Note the second reword is also a **correctness upgrade**: our captures show history sync is **`0x0e` flag=1 per-category** (protocol-spec §6), not the SDK's `0x61/0xE1` abstraction — so dropping the SDK reference makes the comment *more* accurate, not less.

---

## 3. 🔴 `scratch/upstream/device-request-draft.md` — 1 line (audit item 1, PUBLIC artifact)

This is the public device-request issue; it's otherwise **clean** (PII-redacted header, capture-derived framing, plain-language opcode table with no SDK method names). One violation:

- **`:65-67`** — *"…the Runmefit SDK's higher-level `REV_TYPE` enum (`0x81` bind, `0x88` set-time, `0xE1` history…) does not appear on the wire…"* This reveals SDK knowledge in a public post — exactly what to avoid.
  **Fix (drop the SDK clause entirely — the comparison adds nothing for maintainers):**
  > The wire uses a small opcode namespace (`0x01`–`0x22`); features are multiplexed via the opcode + `flag` byte + protobuf fields. All opcode→function mappings below are by decoded behaviour from our captures:

Everything else in this draft is clean-room-safe and can be posted once §3 is applied.

---

## 4. 🟠 `docs/gadgetbridge-patterns.md:233` — my own doc steers the coder to the SDK

Honest self-flag: my patterns doc says *"protobuf decoding driven by `runmefit-sdk-opcodes.md` / the RunmefitSDK headers."* That instructs the coder to implement from the SDK — a clean-room trap.
**Fix:** reword to *"protobuf decoding driven by our decoded capture schemas (docs/protocol-spec.md); use the private SDK notes only as an offline sanity-check, never as the committed source of field names."*

---

## 5. 🟠 `docs/protocol-spec.md` — internal spec, de-SDK for hygiene (audit item 1)

This doc is **internal** (contains PII; the public draft is the sanitized rewrite) so it isn't shipped — **but it is the doc the coder reads, and SDK naming already propagated from it into `StarmaxSupport.kt:168`.** De-SDK it so the contamination stops spreading. Every fact stays; only the labels go.

**Pattern of fix:** delete SDK method names (`writeDeviceDateTime`, `readDeviceDialInfo`, …), SDK opcode numbers (`0x88`, `0xEC`, `0xB9`, `0x0C`, `0x35/0xB5`, `0x61→0xE1`, `0xED`), `REV_TYPE`, and `ST*` struct names. Keep the wire opcode, the behaviour description, and the captured example.

| line(s) | SDK token to strip | keep (capture-supported) | classification |
|---|---|---|---|
| 67, 69, 72 | §1.4 heading + "SDK enum 0x81/0x88/0xE1", "SDK function" | "wire opcodes are a small namespace `0x01–0x22`, multiplexed via flag + protobuf" | REWORD (drop SDK contrast) |
| 78 | table column header "SDK function (by behaviour)" | rename column → "function (observed)" | REWORD |
| 80–85, 90, 92, 93 | per-row SDK names+nums (`writeDeviceBind`, `writeDeviceDateTime (0x88)`, `readMessageNotice (0x0C)`, `readDeviceState (0x02)`, `readAlarmClocks/writeAlarmClocks (0x35/0xB5)`, `writeWeather (0xB9)`, `readDeviceDialInfo (0xEC)`, `writeFindDevice (0x03)`) | the wire opcode + the "purpose" + "one real example" columns (all captured) | REWORD |
| 163 | "(likely maps to `STMessageNotice` app enum)" | "app/channel id" | REWORD |
| 181, 225 | §-headers "— `writeWeather`/0xB9", "— `readDeviceDialInfo`/0xEC" | the wire opcode `0x12` / `0x16` | REWORD |
| 190 | "(SDK codes 1–24; 6 = sunny)" | "current condition code (observed value 6 = sunny at capture time; full range not capture-confirmed)" | REWORD → mark range unverified |
| 223 | "where the SDK's `writeUserInfo`/`writeSportGoal`/`writeMessageNotice` land." | delete the sentence (bundle contents above are captured) | DROP sentence |
| 276 | "align with `STHealthSwitch` (HR/BP/SpO2/stress/temp/glucose)" | full category map now RESOLVED (live 2026-07-12): 0=HR, 1=stress, 2=SpO2, 3=sleep, 4=workout, 5=activity, 7=HRV — see `health-metrics.md`. **No BP/temp/glucose category exists on this watch** (BP/body-energy NOT provided). | REWORD → cite resolved map |
| 427, 499 | "(SDK `SET_Dial_Current`/0xED)" | "switch-to-existing-dial by Id — not exercised; opcode undetermined" | REWORD (already unresolved) |
| 432 | "(SDK `writeFindDevice`/`writeEndFindDevice`…)" | the captured `f3=1` start / `f3=0` stop bytes | REWORD |
| 483, 531, 532 | "sport-history sync (SDK `ST_History_Sport` 0x61→0xE1)"; "do not equal the SDK `REV_TYPE`… `0x6x/0xEx` map onto 0x0e flag=1" | "sport-history was never triggered in captures — needs a fresh capture"; keep "wire opcodes are `0x01–0x22`" | REWORD (already needs-capture) |
| 513 | "likely `STMessageNotice` app switches" | "likely per-app notification switches" | REWORD |

**None of these require new work beyond deleting text** — the captured facts already stand alone.

---

## 6. 🟡 Out of MVP scope — watch-face docs (flag for later, not this PR)

Watch-face/AGPS/firmware are **post-MVP** (device-request draft line 102). These docs are **SDK-saturated** and would each need the same treatment *before any future watch-face PR*:
- `docs/watchface-format.md` — explicitly built on "Runmefit iOS SDK dialect (**leaked headers** — the semantic reference)" (`:191-211`), `getRGB656DataWith:` (`:118`), SDK `0xEC/0x6C` (`:211`), etc. ⚠️ It also uses the word **"leaked"** in-text — self-incriminating if ever shared. Re-ground from captures + the *public* ATS3085S community tooling before use.
- `docs/watchface-custom-build.md:144` — "SDK says custom range 5001–25000" (Runmefit-SDK fact).

No action needed for the current coordinator PR; noted so it isn't forgotten.

---

## 7. 🟢 Benign — "SDK" that is NOT the Runmefit protocol SDK (no action)

The fingerprint sweep flagged these on the bare word "SDK", but they are **different SDKs / unrelated** and pose no clean-room risk to the coordinator:
- `docs/firmware-dfu.md` — "SDK" = the **Actions Zephyr open SDK** ("leopard"/"creek" codenames, `framework/ota/libota`, `soc/arm/actions/…`). This is legit RE of firmware from the **public** Actions SDK + the image carve (the CRC-only/no-signature finding). Different workstream, public source — benign. (Also correctly IDs SiFli/Realsil SDKs as red herrings.)
- `docs/capture-guide.md:4` — "Android 15 / SDK 35" = Android platform SDK level. Benign. (`:36` points to the runmefit map for *private* naming — fine as an internal guide, but see §1.)
- `docs/gadgetbridge-pr-checklist.md:22,25`, `docs/related-work-d6flasher.md:83,106` — my own docs *discussing* the SDK-as-risk / linking the public `RunmefitSDKDemo` repo. Internal, not shipped; these are the remediation context, not violations. (Minor: related-work uses "leaked … Rosetta stone" phrasing — keep internal.)
- `docs/decode-notes.md:55,71` — internal notes; `:71` "(0x61→0xE1 block per SDK)" is a Runmefit-SDK citation sitting in our "clean basis" doc. decode-notes is marked do-not-edit (protocol-spec §11), so leave it, but **be aware the clean-basis doc itself references the SDK** — don't quote `:71` anywhere public.

---

## 8. Clean-vs-needs-regrounding checklist (summary)

| Artifact | State | Action |
|---|---|---|
| `starmax/*` code **logic** | ✅ CLEAN | none |
| `StarmaxSupport.kt:168, :188` comments | 🔴 REWORD | strip SDK doc/opcode refs (§2) |
| `device-request-draft.md` body | ✅ CLEAN except `:65` | drop REV_TYPE sentence (§3) |
| `runmefit-sdk-opcodes.md` | 🔴 SDK-by-design | add quarantine banner; never ship (§1) |
| `gadgetbridge-patterns.md:233` | 🟠 REWORD | point coder at captures, not SDK (§4) |
| `protocol-spec.md` (~26 sites) | 🟠 REWORD | strip SDK labels; facts stay (§5) |
| `watchface-format.md` / `-custom-build.md` | 🟡 OUT OF SCOPE | re-ground before any watch-face PR (§6) |
| `firmware-dfu.md`, `capture-guide.md` "SDK" | 🟢 BENIGN | none (§7) |
| **Any protocol FACT** | ✅ **none SDK-dependent** | **nothing to re-derive** |

---

## Verified vs inferred
- **Verified:** every `file:line` above (read directly this session); that the code logic carries no SDK symbols (only 2 comments); that `runmefit-sdk-opcodes.md` self-declares SDK-verbatim and lacks a do-not-ship banner; that `protocol-spec.md`'s master opcodes each carry a captured example and its unresolved items are already flagged; that `firmware-dfu.md`'s "SDK" is the Actions/Zephyr SDK, not Runmefit's.
- **Inferred / judgement calls:** the **legal characterisation** of the publicly-mirrored `RunmefitSDKDemo` headers as "proprietary" (a maintainer *could* view public headers more leniently, but the safe posture is to treat them as barred — matches the PR-checklist §0.1 guidance). Whether protocol-spec.md is ever shared externally (if it stays fully internal, its de-SDK is hygiene, not a hard requirement) — but de-SDK'ing it is still advised because SDK naming demonstrably propagates into code. The reworded comment/text wordings are suggestions; morpheus should adjust to fit.
