"""Constants for the Pixera integration."""

from __future__ import annotations

DOMAIN = "pixera"

CONF_MODE = "mode"

MODE_TCP = "tcp"  # Pixera API port type "JSON/TCP"
MODE_DL = "dl"  # Pixera API port type "JSON/TCP (dl)"

DEFAULT_PORT = 1400
DEFAULT_MODE = MODE_TCP

# How often transport state and position are polled.
STATE_INTERVAL_SECONDS = 1
# Polling interval while live feedback (pushed events) is connected.
PUSH_POLL_INTERVAL_SECONDS = 10
# Wait before reconnecting the live feedback connection.
MONITOR_RETRY_SECONDS = 5
# How often the timeline and cue lists are re-read.
STRUCTURE_INTERVAL_SECONDS = 30

# Pixera transport modes
TRANSPORT_PLAY = 1
TRANSPORT_PAUSE = 2
TRANSPORT_STOP = 3

SERVICE_APPLY_CUE = "apply_cue"
ATTR_CUE = "cue"
ATTR_CUE_NUMBER = "cue_number"
ATTR_BLEND_DURATION = "blend_duration"
ATTR_PLAY = "play"

# Option: cue buttons also set the timeline to play.
CONF_BUTTON_PLAY = "cue_buttons_play"
