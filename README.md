# Pixera for Home Assistant

Custom integration that controls an [AV Stumpfl Pixera](https://avstumpfl.com/pixera) media server through its JSON-RPC API.

Every Pixera timeline becomes a `media_player` entity:

| Home Assistant          | Pixera                                   |
|-------------------------|------------------------------------------|
| Play / Pause / Stop     | Timeline transport                       |
| Next / Previous track   | Move to next / previous cue              |
| Seek                    | Set timeline position                    |
| Source list             | Cues of the timeline; selecting one applies it |
| State                   | playing / paused / idle (stopped)        |
| Position                | Current timeline time                    |

Extra attributes: `fps`, `current_frame`, `cues`, `live_feedback`.

## Sensors per timeline

| Sensor | State | Attributes |
|---|---|---|
| `<timeline> timecode` | `HH:MM:SS:FF` | `frame`, `seconds`, `fps` |
| `<timeline> countdown to next cue` | seconds until the next cue (duration) | `timecode` (countdown as `HH:MM:SS:FF`), `next_cue_name`, `next_cue_number`, `next_cue_timecode` |
| `<timeline> cues` | number of cues | `cues` (list with `number`, `name`, `timecode`, `seconds`), `current_cue_name`, `current_cue_number` |

While a timeline plays, timecode and countdown update every second, extrapolated in Home Assistant (no extra traffic to Pixera). The countdown counts to the next cue after the playhead by cue time; it is empty after the last cue.

Example automation trigger, 10 seconds before the next cue:

```yaml
triggers:
  - trigger: numeric_state
    entity_id: sensor.pixera_192_168_10_11_timeline_1_countdown_to_next_cue
    below: 10
```

The timecode and countdown sensors change every second while playing. To keep that out of the history database:

```yaml
recorder:
  exclude:
    entity_globs:
      - sensor.pixera_*_timecode
      - sensor.pixera_*_countdown_to_next_cue
```

## Live feedback

The integration opens a second connection to Pixera and subscribes to its monitoring events. Play, pause, stop and manual jumps show up in Home Assistant immediately, also when they are triggered in Pixera itself or by another controller. The per-frame position events are unsubscribed; Home Assistant extrapolates the position while a timeline plays.

While live feedback is connected, Pixera is polled only every 10 seconds as a safety net. If the connection drops, the integration falls back to polling every second and reconnects every 5 seconds. The `live_feedback` attribute shows which mode is active.

## Installation (HACS)

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/MrZapp-LM/pixera-hass`, type **Integration**.
2. Install **Pixera**, then restart Home Assistant.
3. **Settings → Devices & services → Add integration → Pixera**.

Manual install: copy `custom_components/pixera` into `/config/custom_components/` and restart.

## Pixera setup

In Pixera under **Settings → API**, there must be an API port of type **JSON/TCP** (default port 1400) or **JSON/TCP (dl)**. Choose the same type in the integration's setup dialog.

## Action: `pixera.apply_cue`

Jumps to and executes a cue, by name or by number.

```yaml
action: pixera.apply_cue
target:
  entity_id: media_player.pixera_192_168_10_11_timeline_1
data:
  cue: "Intro"          # or: cue_number: "2.1"
  blend_duration: 2     # optional, seconds
```

## Dashboard example

```yaml
type: media-control
entity: media_player.pixera_192_168_10_11_timeline_1
```

## Notes

- The timeline and cue lists are re-read every 30 seconds. New timelines show up as new entities automatically.
- Seeking a stopped timeline pauses it first, because Pixera ignores position changes while stopped.
- Entities are identified by timeline name. Renaming a timeline in Pixera creates a new entity.

## Development

```bash
pip install pytest-homeassistant-custom-component
pytest
```

Live tests against a real Pixera (read-only):

```bash
PIXERA_LIVE_HOST=192.168.10.11 pytest tests/test_live.py -s
```

Add `PIXERA_LIVE_CONTROL=1` to also run the tests that play, pause and seek the first timeline (they restore it afterwards). Only do this when moving the show is safe.

## License

MIT, see [LICENSE](LICENSE).
