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

Extra attributes: `fps`, `current_frame`, `cues`.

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

- State is polled every second; the timeline and cue lists are re-read every 30 seconds. New timelines show up as new entities automatically.
- Entities are identified by timeline name. Renaming a timeline in Pixera creates a new entity.

## Development

```bash
pip install pytest-homeassistant-custom-component
pytest
```

## License

MIT, see [LICENSE](LICENSE).
