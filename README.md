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

## Timecode card

The integration brings a dashboard card; no resource needs to be added by hand. In the dashboard editor pick **Pixera timecode**, or:

```yaml
type: custom:pixera-timecode-card
entity: media_player.pixera_192_168_10_11_timeline_1
name: Show            # optional
show_cues: true       # optional: list of all cues, tap one to jump there
show_controls: true   # optional: play / pause / stop
```

The card shows the running timecode (`HH:MM:SS:FF`), the next cue and the countdown to it. It counts in the browser, extrapolated from the media player's position, at up to 25 updates per second; Home Assistant sees no state change while a timeline plays. Tapping a cue calls `pixera.apply_cue` with its number.

## Show start button

A plain button card that jumps to a cue and starts the timeline. Put the two steps in a script:

```yaml
# scripts.yaml
show_start:
  alias: Show start
  icon: mdi:play-circle
  sequence:
    - action: pixera.apply_cue
      target:
        entity_id: media_player.pixera_192_168_10_11_timeline_1
      data:
        cue_number: "1"
    - action: media_player.media_play
      target:
        entity_id: media_player.pixera_192_168_10_11_timeline_1
```

```yaml
# dashboard card
type: button
entity: script.show_start
name: Show start
tap_action:
  action: perform-action
  perform_action: script.show_start
  confirmation:
    text: Start the show?
```

If the cue itself is set to *Play* in Pixera, the second step is not needed.

## Sensors per timeline

| Sensor | State | Attributes |
|---|---|---|
| `<timeline> timecode` | `HH:MM:SS:FF` at the last start, stop, pause or jump | `frame`, `seconds`, `fps`, `running` |
| `<timeline> next cue` | when the playing timeline reaches its next cue (timestamp); unknown while paused or after the last cue | `next_cue_name`, `next_cue_number`, `next_cue_timecode` |
| `<timeline> cues` | number of cues | `cues` (list with `number`, `name`, `timecode`, `seconds`), `current_cue_name`, `current_cue_number` |

These sensors do not count while a timeline plays: they change only on real events (start, stop, pause, jumps, reaching a cue). For a running display use the card above.

Example automation, 10 seconds before the next cue:

```yaml
triggers:
  - trigger: time
    at:
      entity_id: sensor.pixera_192_168_10_11_timeline_1_next_cue
      offset: "-00:00:10"
```

## Live feedback

The integration opens a second connection to Pixera and subscribes to its monitoring events. Play, pause, stop and manual jumps show up in Home Assistant immediately, also when they are triggered in Pixera itself or by another controller. The per-frame position events are unsubscribed; Home Assistant extrapolates the position while a timeline plays.

While live feedback is connected, Pixera is polled only every 10 seconds as a safety net. A poll that matches the expected position (within half a second) changes nothing, so a playing timeline causes no state changes in Home Assistant. If the connection drops, the integration falls back to polling every second and reconnects every 5 seconds. The `live_feedback` attribute shows which mode is active.

## Installation (HACS)

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/MrZapp-LM/pixera-hass`, type **Integration**.
2. Install **Pixera**, then restart Home Assistant.
3. **Settings → Devices & services → Add integration → Pixera**.

Manual install: copy `custom_components/pixera` into `/config/custom_components/` and restart.

## Pixera setup

In Pixera under **Settings → API**, there must be an API port of type **JSON/TCP** (default port 1400) or **JSON/TCP (dl)**. Choose the same type in the integration's setup dialog.

## Cue buttons

Every cue gets a button entity, e.g. `button.pixera_192_168_10_11_timeline_1_cue_1`. Pressing it applies (jumps to) the cue. New cues get a button automatically; a button whose cue was deleted becomes unavailable. Attributes: `timeline`, `cue_number`, `cue_name`, `timecode`.

Whether a button also starts playback is set under **Settings → Devices & services → Pixera → Configure → Cue buttons start playback** (default off: the cue's own setting in Pixera decides).

```yaml
type: button
entity: button.pixera_192_168_10_11_timeline_1_cue_1
tap_action:
  action: toggle
```

## Action: `pixera.apply_cue`

Jumps to and executes a cue, by name or by number. With `play: true` the timeline is set to play afterwards.

```yaml
action: pixera.apply_cue
target:
  entity_id: media_player.pixera_192_168_10_11_timeline_1
data:
  cue: "Intro"          # or: cue_number: "2.1"
  blend_duration: 2     # optional, seconds
  play: true            # optional, start playback after the cue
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
