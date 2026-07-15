# gtx2-blobd — plain-HTTP blob serving for the nodes (#27)

The render-only host-bridge (its #20 permanent role: **render + serve**, no command plane) serves
rendered watch-face dial blobs over **plain HTTP** so the ESP32-C3 nodes fetch them without TLS.

## Why

A C3 node fetching a rendered face over **HTTPS** crashes when the blob is **>~15 KB**: the mbedtls
TLS working set (~40 KB) + the `http_request` body buffer + `push_dial_blob`'s copy + 2 live BLE
links exhaust the heap (it auto-recovers). That caps rich faces and blocks the grid-watts gauge.
Fetching over **plain `http://`** removes the ~40 KB TLS transient — the dominant cost — so the
safe blob ceiling rises well past 15 KB.

## Endpoints (`gtx2-bridge serve-blobs`, GET-only)

| Endpoint | Purpose |
|---|---|
| `GET /healthz` | liveness → `200 ok` |
| `GET /face.bin?title=&body=&footer=&bg=&fg=&accent=&name=` | **render-on-fetch** — renders the face and returns the native dial `.bin` (`application/octet-stream`). Stateless/always-fresh; the dynamic value (e.g. grid watts) rides in the query. |
| `GET /blobs/<name>.bin` | **static** — serve a pre-rendered blob from `GTX2_BLOB_DIR` (basename-only, `.bin` required, path-traversal guarded). |

Config (env): `GTX2_BLOB_HOST` (`0.0.0.0`), `GTX2_BLOB_PORT` (`8088`), `GTX2_BLOB_DIR` (optional).

## Deploy (render lane — JP/orchestrator; not auto-deployed)

Install `ha-bridge/deploy/gtx2-blobd.service` → `~/.config/systemd/user/`, then
`systemctl --user enable --now gtx2-blobd` (linger already on). Runs from the reused
`starmax-client/venv`.

## Node-side switch (controlnode's lane)

Point the node's `http_request` at the bridge's plain-HTTP endpoint on katana (LAN `10.0.6.129`):

```
# before (crashes >~15 KB): https://ha.jphe.in:8123/local/gtx2/<blob>.bin
# after:                    http://10.0.6.129:8088/face.bin?title=Front+Door&body=Motion&footer=19:07
#   or static:              http://10.0.6.129:8088/blobs/custom_id_25001.bin
```

Use the `http://` scheme (no TLS / no `verify_ssl`). Body → `push_dial_blob`. Confirm node-VLAN →
`10.0.6.129:8088` routing.

## Security / scope

- **LAN-only, plain HTTP, GET-only, no auth** — acceptable because blobs are rendered face pixels
  (no secrets/credentials). Path-traversal guarded; no directory listing.
- **Clean-room:** the caller controls `title`/`body` — keep notification/gauge text non-PII.
- **Recommended hardening (JP's infra lane — NOT applied here):** scope :8088 to the node VLANs on
  the gatekeeper firewall, e.g. allow `<node-VLAN-subnet> → 10.0.6.129:8088` and drop the rest.
  Back up the firewall config before applying (per JP's infra rules).

## New safe ceiling

Removing the ~40 KB TLS working set clears the ~15 KB wall. The **exact** new ceiling is a
hardware measurement: fetch progressively larger blobs over `http://` on a node holding 2 watches
while watching free heap (controlnode, after the weather-fix calibration — don't compete for the
office node / ttyACM1 mid-calibration).
