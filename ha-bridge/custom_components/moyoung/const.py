"""Constants for the MoYoung Watch integration."""
from __future__ import annotations

DOMAIN = "moyoung"

# Identity
MANUFACTURER_NAME = "MOYOUNG-V2"
DEFAULT_NAME = "MoYoung Watch"

# MoYoung command/data service (0xFEEA) + the characteristics we use.
FEEA_SERVICE = "0000feea-0000-1000-8000-00805f9b34fb"
STEPS_CHAR = "0000fee1-0000-1000-8000-00805f9b34fb"     # read/notify: pedometer
CTRL_CHAR = "0000fee2-0000-1000-8000-00805f9b34fb"      # write-no-resp: commands / face control
DATA_CHAR = "0000fee6-0000-1000-8000-00805f9b34fb"      # write-no-resp: image chunks
NOTIFY_CHAR = "0000fee3-0000-1000-8000-00805f9b34fb"    # notify: acks / responses
MANUFACTURER_CHAR = "00002a29-0000-1000-8000-00805f9b34fb"
BATTERY_CHAR = "00002a19-0000-1000-8000-00805f9b34fb"

# BlueZ/proxy MTU is often unnegotiated (23); 244 is safe for the MTU-247 these watches use.
SAFE_CHUNK = 244

# Coordinator tick: location (which proxy hears the watch) is recomputed every tick from the
# Bluetooth advert cache (cheap, no connection). Battery/steps need a BLE connection, so they
# are polled only every Nth tick to spare the watch battery / proxy connection slot.
UPDATE_INTERVAL_SECONDS = 60
BATTERY_POLL_EVERY = 10  # -> battery/steps ~every 10 min at a 60s tick

# Map a proxy/scanner name to a friendly room. Falls back to a heuristic on the name.
PROXY_ROOM_OVERRIDES = {
    "lunas-room-ble-proxy": "Luna's Room",
}

# Services
SERVICE_SET_TIME = "set_time"
SERVICE_WEATHER = "weather"
SERVICE_NOTIFY = "notify"
SERVICE_MUSIC = "music"
SERVICE_FIND = "find"
SERVICE_SET_GOAL = "set_goal"
SERVICE_UPLOAD_FACE = "upload_face"
SERVICE_SET_WATCH_FACE = "set_watch_face"
SERVICE_GET_WATCH_FACES = "get_watch_faces"

# Fired after upload_face with the activation diagnostics (count/current/target/verified).
EVENT_FACE_ACTIVATED = "moyoung_face_activated"
