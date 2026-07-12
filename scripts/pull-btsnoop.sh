#!/usr/bin/env bash
# Pull the Bluetooth HCI snoop log from a non-rooted phone via bugreport.
# Usage: pull-btsnoop.sh [label]   e.g. pull-btsnoop.sh pairing
set -euo pipefail

# Phone serial: set SERIAL or ANDROID_SERIAL when several devices are attached;
# with a single device adb needs no -s. (Never hardcode a serial here — it's PII.)
SERIAL="${SERIAL:-${ANDROID_SERIAL:-}}"
LABEL="${1:-capture}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$REPO/captures"
TS="$(date +%Y%m%d-%H%M%S)"
ZIP="$OUT/bugreport-$LABEL-$TS.zip"

mkdir -p "$OUT"
ADB=(adb)
[ -n "$SERIAL" ] && ADB+=(-s "$SERIAL")

echo ">> bugreport -> $ZIP  (this takes ~1-3 min)"
"${ADB[@]}" bugreport "$ZIP"

echo ">> extracting btsnoop from bugreport zip"
# btsnoop lives at FS/data/misc/bluetooth/logs/btsnoop_hci.log (+ possibly .last)
MATCHES="$(unzip -Z1 "$ZIP" | grep -iE 'btsnoop_hci\.log' || true)"
if [ -z "$MATCHES" ]; then
  echo "!! No btsnoop_hci.log inside the bugreport."
  echo "   Files that mention bluetooth/snoop:"
  unzip -Z1 "$ZIP" | grep -iE 'bluetooth|snoop' || echo "   (none)"
  exit 2
fi

while IFS= read -r f; do
  base="$(basename "$f")"
  dest="$OUT/${LABEL}-${TS}-${base}"
  unzip -p "$ZIP" "$f" > "$dest"
  sz="$(du -h "$dest" | cut -f1)"
  echo ">> extracted: $dest  ($sz)"
  if command -v tshark >/dev/null 2>&1; then
    n="$(tshark -r "$dest" 2>/dev/null | wc -l || echo '?')"
    echo "   packets: $n"
  fi
done <<< "$MATCHES"

echo ">> done. Newest capture(s) in $OUT/"
