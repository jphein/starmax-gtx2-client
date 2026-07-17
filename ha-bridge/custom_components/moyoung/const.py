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

# Poll cadence for the battery/steps sensors.
UPDATE_INTERVAL_SECONDS = 300

# Services
SERVICE_SET_TIME = "set_time"
SERVICE_WEATHER = "weather"
SERVICE_NOTIFY = "notify"
SERVICE_MUSIC = "music"
SERVICE_FIND = "find"
SERVICE_SET_GOAL = "set_goal"
SERVICE_UPLOAD_FACE = "upload_face"
