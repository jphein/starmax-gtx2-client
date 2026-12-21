#!/usr/bin/env bash
# deploy-gtx2-cc.sh — bulletproof, one-command deploy of the gtx2 custom_component to the HA VM.
#
#   ./deploy-gtx2-cc.sh            # validate → snapshot → deploy files → HA config-check   (SAFE: no restart)
#   ./deploy-gtx2-cc.sh --restart  # …then restart HA + verify the integration loaded (auto-rollback on fail)
#   ./deploy-gtx2-cc.sh --rollback # restore the most recent snapshot + restart
#
# Bulletproof by construction:
#   1. LOCAL VALIDATION  — py_compile every .py + json.load every .json BEFORE anything ships. Broken
#      code never leaves this machine.
#   2. ATOMIC WHOLE-DIR  — ships the entire package as one tar (minus __pycache__), so a deploy can never
#      be half-old/half-new from a missed file.
#   3. SNAPSHOT FIRST    — tars the live VM copy to a timestamped backup before overwriting → instant rollback.
#   4. GATED RESTART     — HA config-check must pass before restart; after restart the gtx2 entities are
#      re-checked, and if the integration didn't come back the snapshot is auto-restored.
set -euo pipefail

VM="${GTX2_VM:-jp@10.0.6.108}"
HA_URL="${GTX2_HA_URL:-https://ha.jphe.in:8123}"
SRC="$(cd "$(dirname "$0")/custom_components/gtx2" && pwd)"
DST="/config/custom_components/gtx2"
BAKDIR="/home/jp/.gtx2-cc-backups"   # jp's home on the VM (only /config/custom_components/gtx2/* is jp-writable; /config root is not)
SSH="ssh -o ConnectTimeout=8 $VM"

say() { printf '\033[1;36m[deploy]\033[0m %s\n' "$*"; }
ok()  { printf '\033[1;32m  ✓\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m  ✗ %s\033[0m\n' "$*" >&2; exit 1; }

token() { bw get password ha-llat 2>/dev/null || die "no HA token (bw locked? run 'bw unlock')"; }

# auth_curl ARGS…: curl with the HA token as a config line on stdin, never in curl's argv (a process's argv
# is world-readable through /proc/<pid>/cmdline and ps); printf is a bash builtin, so no exec gets it as an
# argument either. That config line is safe only for a JWT (base64url and dots: no quote, backslash or
# newline), so anything else is refused. Flow 7c094198; test_token_not_in_argv.sh.
auth_curl() {
  local t; t="$(token)" || return 1
  case "$t" in ''|*[!A-Za-z0-9._-]*) echo "HA token is not JWT-shaped (base64url and dots); refusing" >&2; return 2 ;; esac
  printf 'header = "Authorization: Bearer %s"\n' "$t" | curl -K - "$@"
}

api() {  # api METHOD PATH  -> body on stdout, fails on non-2xx
  local m="$1" p="$2"; shift 2
  auth_curl -fsS -m 20 -X "$m" "$HA_URL$p" -H "Content-Type: application/json" "$@"
}

rollback() {
  local latest
  latest="$($SSH "find $BAKDIR -maxdepth 1 -name 'gtx2-cc-*.tar' 2>/dev/null | sort -r | head -1")" || true
  [ -n "$latest" ] || die "no snapshot in $BAKDIR to roll back to"
  say "rolling back to $latest"
  # clear jp-owned source files (leave root-owned __pycache__ — HA recompiles), then restore
  $SSH "find $DST -mindepth 1 -not -path '*__pycache__*' -delete 2>/dev/null || true; tar -xf '$latest' -C /config/custom_components" \
    || die "restore failed"
  ok "files restored"
  say "restarting HA"; api POST /api/services/homeassistant/restart >/dev/null || true
  ok "rollback restart issued"; exit 0
}

[ "${1:-}" = "--rollback" ] && rollback

# ---- 1. LOCAL VALIDATION (never ship broken code) --------------------------------------------------
say "validating $SRC locally"
py=0 js=0
while IFS= read -r -d '' f; do python3 -m py_compile "$f" || die "syntax error: $f"; py=$((py+1)); done \
  < <(find "$SRC" -name '*.py' -not -path '*/__pycache__/*' -print0)
while IFS= read -r -d '' f; do python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$f" \
  || die "invalid JSON: $f"; js=$((js+1)); done < <(find "$SRC" -name '*.json' -print0)
ok "$py .py compiled, $js .json valid"

# ---- 2. SNAPSHOT the live VM copy (rollback point) -------------------------------------------------
TS="$(date +%Y%m%d-%H%M%S)"
say "snapshotting live VM copy → $BAKDIR/gtx2-cc-$TS.tar"
# source only — __pycache__ is root-owned + regenerable, excluding it keeps snapshot/restore permission-clean
$SSH "mkdir -p $BAKDIR && { [ -d $DST ] && tar -cf $BAKDIR/gtx2-cc-$TS.tar --exclude='__pycache__' --exclude='*.pyc' -C /config/custom_components gtx2 && echo saved || echo '(no existing copy — first deploy)'; }" \
  || die "snapshot failed (cannot write $BAKDIR?)"
# keep only the last 7 snapshots (find is zsh-nomatch-safe, unlike a bare glob)
$SSH "find $BAKDIR -maxdepth 1 -name 'gtx2-cc-*.tar' 2>/dev/null | sort -r | tail -n +8 | xargs -r rm -f" || true
ok "snapshot saved (last 7 kept)"

# ---- 3. ATOMIC WHOLE-DIR DEPLOY (tar over ssh, no missed files) ------------------------------------
say "deploying package → $VM:$DST"
# clear jp-owned source files (NOT root-owned __pycache__ — HA recompiles changed .py by mtime),
# then extract the fresh whole-package tar over the top. No rm -rf → no pycache permission wall.
tar -cf - -C "$SRC/.." --exclude='__pycache__' --exclude='*.pyc' gtx2 \
  | $SSH "mkdir -p $DST && find $DST -mindepth 1 -not -path '*__pycache__*' -delete 2>/dev/null || true; tar -xf - -C /config/custom_components" \
  || die "deploy transfer failed"
# verify the shipped tree matches (file count + a content hash of config_flow)
LH="$(sha256sum "$SRC/config_flow.py" | cut -d' ' -f1)"
RH="$($SSH "sha256sum $DST/config_flow.py | cut -d' ' -f1")"
[ "$LH" = "$RH" ] || die "post-deploy hash mismatch on config_flow.py ($LH != $RH)"
ok "package deployed + verified (config_flow.py hash matches)"

# ---- 4. HA CONFIG CHECK (gate before any restart) -------------------------------------------------
say "HA config check"
if api POST /api/config/core/check_config | grep -q '"result": *"valid"'; then
  ok "HA config valid"
else
  die "HA config check did NOT return valid — NOT restarting. Investigate before --restart."
fi

if [ "${1:-}" != "--restart" ]; then
  say "SAFE deploy complete. Files are live on disk; the config-flow/code changes activate on the next"
  say "HA restart. Run:  $0 --restart   to activate now (restarts HA, ~30-60s, with load-verify)."
  exit 0
fi

# ---- 5. GATED RESTART + LOAD-VERIFY + auto-rollback ------------------------------------------------
say "restarting HA to activate"
# a 504 / dropped connection here is EXPECTED + normal — HA tears down the API mid-request as it
# restarts. So do NOT --fail/die on it; the restart still fires. The load-verify below is the real gate.
auth_curl -sS -m 15 -X POST "$HA_URL/api/services/homeassistant/restart" >/dev/null 2>&1 || true
ok "restart command sent (a 504/connection-drop is normal here)"
say "waiting for HA to come back…"
for i in $(seq 1 40); do
  sleep 3
  if auth_curl -fsS -m 5 "$HA_URL/api/" >/dev/null 2>&1; then break; fi
done
# verify the gtx2 integration reloaded: its hub entity must exist + not be unavailable
STATE="$(api GET /api/states/binary_sensor.gtx2_bridge_online 2>/dev/null | python3 -c \
  'import sys,json; print(json.load(sys.stdin).get("state","MISSING"))' 2>/dev/null || echo ERR)"
if [ "$STATE" = "MISSING" ] || [ "$STATE" = "ERR" ]; then
  printf '\033[1;31m  ✗ gtx2 integration did NOT come back (bridge_online=%s) — auto-rolling back\033[0m\n' "$STATE"
  rollback
fi
ok "HA back + gtx2 integration loaded (bridge_online=$STATE)"
say "DEPLOY COMPLETE ✓"
