# Gadgetbridge upstream PR-readiness checklist — Starmax GTX2

**Goal:** land the `starmax` coordinator in upstream Gadgetbridge (Codeberg: `Freeyourgadget/Gadgetbridge`).
**Sources:** the cloned repo's `CONTRIBUTING.md`, `CONTRIBUTORS.rst`, `LICENSE`/`LICENSE.artwork`, `.gitea/` templates, `CHANGELOG.md`, `DeviceType.java`, plus the New-Device / BT-Protocol-RE wiki. Complements nebula-recovery's `device_request.yml` draft.
**Companion doc:** `docs/gadgetbridge-patterns.md` (the code patterns). This doc is process/compliance only.

> ⚠️ Read-only research. Do not edit the Gadgetbridge tree (morpheus owns it).

---

## 0. TWO GATING POLICY RISKS — resolve before writing the PR

`CONTRIBUTING.md` (verified, current) contains two rules that directly threaten *this* project:

### 0.1 🔴 Clean-room / no-proprietary-sources — HIGH RISK for us
> *"All contributions - especially reverse-engineering work - must be done using clean-room techniques and based solely on public information or personal observations. Contributions derived from **leaked, proprietary, decompiled, or confidential sources will be rejected without further explanations.**"*

Impact on our current plan:
| Our source | Clean-room status | Action |
|---|---|---|
| Our own BLE HCI-snoop captures | ✅ "personal observations" — clean | This is the PR's canonical evidence base. |
| Runmefit **iOS SDK headers** (`developersth/RunmefitSDKDemo`) — the brief's "Rosetta stone" | ⚠️ **Gray/high-risk.** Publicly mirrored, but it's the vendor's proprietary SDK. Deriving/naming the protocol from it looks like "derived from proprietary sources." | **Do NOT cite, quote, or ship SDK header symbols in the PR.** Use it (if at all) only as a private sanity-check; every opcode name/comment in committed code must be justifiable **from captures alone**. |
| Decompiling the Android app (`com.starmax.runmefit` smali) | 🔴 **Explicitly rejected** ("decompiled sources"). | Keep any smali work out of the upstream lineage entirely. |

**Concrete guidance:** the committed coordinator must read as reverse-engineered from packet captures. Name opcodes from *observed behavior* (e.g. `CMD_SET_TIME` because the frame sets the clock), not from vendor SDK symbol names. Do not attach the SDK headers to the PR or reference them in commit messages / code comments. If a maintainer asks "how did you derive this," the honest answer must be "from my own captures."

### 0.2 🟠 AI-assisted contributions must be DISCLOSED
> *"you can use AI to help with contributions, but we expect the disclosure of its usage. You must understand all the changes… We only accept humans as authors."*

Our coordinator is AI-built (dreamteam). Therefore:
- **A human (JP) is the author of record** and must understand/vouch for every line.
- **Disclose AI assistance in the PR description** (one honest sentence).
- Same quality bar applies regardless — no "the AI wrote it" as an excuse for gaps.

### 0.3 Other policy notes
- **Maintenance commitment:** adding a device = you're expected to stay an active maintainer (fix regressions, implement new core features for the device). Set expectations with JP.
- **No external online services** unless by the core team or the provider — N/A for us (we add no cloud integration). Keep it that way.

---

## 1. The file/edit checklist to add the device

⚠️ **The New-Device wiki is partially STALE.** It says register in `DeviceHelper#createCoordinators()`. **That is outdated.** The current mechanism (verified in this repo) is the **`DeviceType` enum**. Use the table below, which is corrected against the actual code.

| # | What | File (verified path) | Notes |
|---|---|---|---|
| 1 | **Register the device** | `app/src/main/java/…/model/DeviceType.java` | Add an enum constant `STARMAX_GTX2(StarmaxGTX2Coordinator.class),` + the matching `import`. Real examples: `P22B1(P22B1Coordinator.class),` (`:643`), `COLMI_V72(ColmiV72Coordinator.class),` (`:964`). **This is the discovery mechanism — not `DeviceHelper`.** |
| 2 | **Concrete coordinator** | `…/devices/starmax/StarmaxGTX2Coordinator.java` | Extends the abstract (below). Must implement `getSupportedDeviceName()` (regex, e.g. `Pattern.compile("^GTX2-.*")`), `getDeviceNameResource()` → `R.string.devicetype_starmax_gtx2`, `getManufacturer()` → `"Starmax"`, `getDefaultIconResource()`. Model: `devices/moyoung/ColmiV72Coordinator.java`. |
| 3 | **Abstract coordinator** | `…/devices/starmax/AbstractStarmaxDeviceCoordinator.java` | Extends **`AbstractBLEDeviceCoordinator`** (BLE; the wiki's `AbstractDeviceCoordinator` is the generic base). Holds capabilities, `getAllDeviceDao`, sample-provider getters, settings screens. Model: `AbstractMoyoungDeviceCoordinator.java`. |
| 4 | **Device support** | `…/service/devices/starmax/StarmaxDeviceSupport.java` | Extends `AbstractBTLEDeviceSupport`. The protocol workhorse. |
| 5 | **Framing classes** | `…/service/devices/starmax/StarmaxPacket{,In,Out}.java` | 0xC1 envelope + CRC-16 + 0xC3 reassembly (see patterns doc §5). |
| 6 | **DAO tables** | `GBDaoGenerator/src/…/daogen/GBDaoGenerator.java` | Add `addStarmax*Sample(...)` methods + register in the dispatch list. **Bump the schema version** (the generator sets `schema.enableKeepSectionsByDefault(); Schema schema = new Schema(<VERSION>, …)`) — new tables require a version bump or migration breaks. Add time-sample entities to `sampleProvidersToGenerate` for free providers (patterns doc §1.3). |
| 7 | **Composite sample provider** | `…/devices/starmax/samples/StarmaxActivitySampleProvider.java` | Hand-written (overlay logic). Time-sample providers are generated (see #6). |
| 8 | **Device name string** | `app/src/main/res/values/strings.xml` | Add `<string name="devicetype_starmax_gtx2">Starmax GTX2</string>` (+ any new settings-label strings). **Only edit the default `values/strings.xml` — NEVER the `values-<lang>/` variants** (Weblate owns translations; editing them causes merge conflicts — this is in the PR template). |
| 9 | **Device icon** | `app/src/main/res/drawable/ic_device_*.xml` | **Simplest: reuse an existing generic vector** (e.g. `ic_device_default`, or a watch icon like `ic_device_miwatch` as ColmiV72 does). A **custom** icon must be **CC BY-SA 4.0** and added to `LICENSE.artwork`. `getDisabledIconResource()` is optional if you reuse defaults (concrete Moyoung coordinators don't override it). 41 `ic_device_*` drawables already exist to pick from. |
| 10 | **Settings XML** | `app/src/main/res/xml/devicesettings_*.xml` | **Reuse stock screens first** (`devicesettings_timeformat`, `devicesettings_heartrate_interval`, `devicesettings_liftwrist_display`, …). Add `devicesettings_starmax_*.xml` only for genuinely device-specific prefs. Wire via `getDeviceSpecificSettings()` (patterns doc §4.2). |
| 11 | **CHANGELOG** | `CHANGELOG.md` | Add a bullet under the **topmost in-development `#### <version>`** section (currently `#### 0.92.0`), format `* Initial support for Starmax GTX2 (Runmefit)`. Existing precedent in the same list: `* Initial support for P22B1 (Moyoung / Da Fit)`. |
| 12 | **Tests** | `app/src/test/java/…/service/devices/starmax/…Test.java` | **Expected, not optional** (CONTRIBUTING: "responsible for ensuring their changes are tested"). MoYoung ships `MoyoungDeviceSupportTest.java` + `MoyoungWorkoutSummaryParserTest.java`. Add at least a **framing/CRC round-trip test** and a **protobuf-decode/parse test** against sanitized capture bytes. |

**Not required:** `CONTRIBUTORS.rst` is **auto-generated** by a quine script from `git log` authors — do **not** hand-edit it. Just commit with correct author identity (optionally add a `.mailmap` entry).

---

## 2. Coding style & commit/PR requirements maintainers enforce

| Requirement | Rule (verified) | Source |
|---|---|---|
| **License header** | Every file starts with the **AGPL-3.0** header block: `/*  Copyright (C) <year> <Your Name>` + the standard AGPL paragraph. Add your own copyright line to files you create/substantially change. | header of any source file; `LICENSE` |
| **Logging** | **No `e.printStackTrace()`** — use slf4j `Logger` or `GB.toast`. | `.gitea/pull_request_template.md`; gadgetbridge.org/internals/development |
| **Commit subject style** | **`<Area>: <summary>`**, e.g. `Huawei: Fix deadlock on activity listing`. **NOT conventional-commits.** ⚠️ **Our local scaffold used `feat(starmax): …`** — that diverges from upstream. **Rework commit messages to `Starmax: …`** before the PR (e.g. `Starmax: Initial support for GTX2`). | `git log` on this repo |
| **Sign-off / DCO** | **None.** 0 `Signed-off-by` in recent history. Authorship = git author + copyright header. | `git log` (verified) |
| **Rebase, don't merge** | Bring your branch up to date with `git rebase`, never a merge commit. | PR template |
| **Translations** | Don't touch `values-<lang>/strings.xml` — Weblate handles them. | PR template |
| **AI disclosure** | Disclose AI assistance (see §0.2). | CONTRIBUTING |
| **Clean-room** | See §0.1. | CONTRIBUTING |

---

## 3. Tests & CI (what "green" means)

- CI runs on **Woodpecker** + a **Forgejo** build workflow: `.woodpecker/run_tests.yml`, `.woodpecker/run_lint.yml`, `.woodpecker/nightly.yml`, `.forgejo/workflows/build.yaml`. The PR must pass **build + lint + unit tests**.
- Run locally before pushing: `./gradlew :app:testMainDebugUnitTest` (unit tests) and the lint task; ensure the DAO generator still runs (it executes as part of the build to regenerate entities).
- Add tests co-located under `app/src/test/java/…/{devices,service/devices}/starmax/` mirroring the MoYoung test layout.

---

## 4. How new-device PRs are structured & reviewed

- **One coherent change per PR** — the coordinator + support + DAO + strings + changelog + tests for *this* device, rebased onto current `master`. Don't bundle unrelated changes.
- **Link the device-request issue** (nebula-recovery's `device_request.yml` submission) in the PR description so the request and the implementation are connected.
- Reviewers (core team, e.g. José Rebelo / Arjan Schrijver) check: clean-room provenance, code architecture matches existing coordinators, logging rules, no translation edits, tests present, CHANGELOG updated, and that you'll **maintain** it.
- Expect review iterations; respond and **rebase** (don't merge master in).

---

## 5. Step-by-step: to open the PR

1. **Account + fork:** create a Codeberg account; **Fork** `Freeyourgadget/Gadgetbridge` to your namespace.
2. **Remotes:** in the working clone, add your fork as a remote (`git remote add fork <your-codeberg-fork-url>`) and upstream (`git remote add upstream https://codeberg.org/Freeyourgadget/Gadgetbridge.git`).
3. **Sync:** `git fetch upstream && git rebase upstream/master` onto the latest `master`.
4. **Branch:** `git switch -c starmax-gtx2` (rename from `feat/starmax-gtx2` — upstream doesn't require the `feat/` prefix).
5. **Rework history:** squash/reword our commits into clean, upstream-style commits (`Starmax: Initial support for GTX2`, etc.). Strip any `feat(...)`/`Co-Authored-By` noise that doesn't fit upstream; ensure author = JP.
6. **Verify green:** run tests + lint locally; confirm the build regenerates DAO entities.
7. **Push:** `git push fork starmax-gtx2`.
8. **Open PR** against `Freeyourgadget/Gadgetbridge:master`. Fill the description, **delete the HTML-comment guidance block** from the template, and include:
   - what the device is (Starmax GTX2 / Runmefit, ATS3085), what works (time/notifications/health/…),
   - **AI-assistance disclosure** (§0.2),
   - **clean-room statement** ("reverse-engineered from my own BLE captures"),
   - a link to the device-request issue,
   - a note offering to maintain it.
9. **Iterate:** address review, rebase (not merge), keep CI green.

---

## 6. Cross-references
- Code patterns / classes to mirror: `docs/gadgetbridge-patterns.md`.
- Protocol facts (framing, opcodes, GATT service/char UUIDs): `docs/decode-notes.md`.
- Device-request issue draft: nebula-recovery's `device_request.yml` (link it from the PR).

---

## Verified vs inferred
- **Verified against the repo (this branch):** governance rules (clean-room, AI disclosure, maintenance) in `CONTRIBUTING.md`; AGPL header format; PR-template rules (rebase, no translation edits, no printStackTrace); `DeviceType` enum registration syntax (`:643`, `:964`) — and that the wiki's `DeviceHelper#createCoordinators()` is stale; no DCO (0 sign-offs); `<Area>:` commit style vs our divergent `feat(starmax):`; `CONTRIBUTORS.rst` is quine-generated; `LICENSE.artwork` = CC BY-SA 4.0; icon reuse pattern (`ColmiV72Coordinator` → `ic_device_miwatch`); tests exist for MoYoung; CI = Woodpecker/Forgejo; CHANGELOG format + the P22B1 precedent line.
- **Inferred / to confirm:** exact current schema-version integer to bump in `GBDaoGenerator` (open the file and increment the live value); whether GTX2 needs any *new* settings XML vs pure reuse (depends on final feature set); the precise gradle test task name may vary by module — check `./gradlew tasks`. The New-Device wiki was used for the overall shape but **superseded by direct code inspection wherever they disagreed** (noted inline).
