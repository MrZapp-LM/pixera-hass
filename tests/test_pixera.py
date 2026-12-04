"""Tests for the Pixera integration."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.components.media_player import (
    ATTR_INPUT_SOURCE,
    ATTR_INPUT_SOURCE_LIST,
    ATTR_MEDIA_POSITION,
    ATTR_MEDIA_SEEK_POSITION,
    DOMAIN as MP_DOMAIN,
    MediaPlayerState,
)
from homeassistant.const import ATTR_ENTITY_ID, CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.pixera.const import CONF_MODE, DOMAIN

ENTITY = "media_player.pixera_192_168_10_11_timeline_1"
DATA = {CONF_HOST: "192.168.10.11", CONF_PORT: 1400, CONF_MODE: "tcp"}


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, data=DATA, title="Pixera 192.168.10.11", unique_id="192.168.10.11:1400"
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_config_flow(hass: HomeAssistant, fake_pixera) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    fake_pixera.reachable = False
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["errors"] == {"base": "cannot_connect"}

    fake_pixera.reachable = True
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == DATA


async def test_entity_and_transport(hass: HomeAssistant, fake_pixera) -> None:
    await _setup(hass)
    state = hass.states.get(ENTITY)
    assert state is not None, hass.states.async_entity_ids()
    assert state.state == MediaPlayerState.PAUSED
    assert state.attributes[ATTR_MEDIA_POSITION] == 10.0
    assert state.attributes[ATTR_INPUT_SOURCE_LIST] == ["1 Intro", "2.1 Finale"]

    client = fake_pixera.instances[-1]
    await hass.services.async_call(MP_DOMAIN, "media_play", {ATTR_ENTITY_ID: ENTITY}, blocking=True)
    await hass.async_block_till_done()
    assert ("transport", 100, 1) in client.calls
    assert hass.states.get(ENTITY).state == MediaPlayerState.PLAYING

    await hass.services.async_call(MP_DOMAIN, "media_stop", {ATTR_ENTITY_ID: ENTITY}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == MediaPlayerState.IDLE

    await hass.services.async_call(
        MP_DOMAIN, "media_seek", {ATTR_ENTITY_ID: ENTITY, ATTR_MEDIA_SEEK_POSITION: 3}, blocking=True
    )
    assert ("seek", 100, 150) in client.calls
    # The timeline was stopped: seeking pauses it first.
    assert ("transport", 100, 2) in client.calls
    assert hass.states.get(ENTITY).state == MediaPlayerState.PAUSED

    await hass.services.async_call(MP_DOMAIN, "media_next_track", {ATTR_ENTITY_ID: ENTITY}, blocking=True)
    assert ("next", 100) in client.calls

    await hass.services.async_call(
        MP_DOMAIN, "select_source", {ATTR_ENTITY_ID: ENTITY, ATTR_INPUT_SOURCE: "2.1 Finale"}, blocking=True
    )
    assert ("apply", 202, None) in client.calls


async def test_apply_cue_action(hass: HomeAssistant, fake_pixera) -> None:
    await _setup(hass)
    client = fake_pixera.instances[-1]

    await hass.services.async_call(
        DOMAIN, "apply_cue", {ATTR_ENTITY_ID: ENTITY, "cue": "Intro", "blend_duration": 2}, blocking=True
    )
    assert ("apply_name", 100, "Intro", 2.0) in client.calls

    await hass.services.async_call(
        DOMAIN, "apply_cue", {ATTR_ENTITY_ID: ENTITY, "cue_number": "2.1"}, blocking=True
    )
    assert ("apply", 202, None) in client.calls

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "apply_cue", {ATTR_ENTITY_ID: ENTITY, "cue_number": "9"}, blocking=True
        )


async def test_not_ready_when_unreachable(hass: HomeAssistant, fake_pixera) -> None:
    fake_pixera.reachable = False
    entry = MockConfigEntry(domain=DOMAIN, data=DATA)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is config_entries.ConfigEntryState.SETUP_RETRY


async def test_live_feedback(hass: HomeAssistant, fake_pixera) -> None:
    """A pushed transport event updates the entity without polling."""
    from datetime import timedelta

    from custom_components.pixera.const import PUSH_POLL_INTERVAL_SECONDS

    from .conftest import FakeMonitor

    entry = await _setup(hass)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert coordinator.push_connected
    assert coordinator.update_interval == timedelta(seconds=PUSH_POLL_INTERVAL_SECONDS)
    assert hass.states.get(ENTITY).attributes["live_feedback"] is True

    client = fake_pixera.instances[-1]
    client.transport[100] = 1  # what Pixera will report on the follow-up read
    FakeMonitor.instances[-1].emit(
        "timelineTransport", [{"handle": 100, "value": 1.0}]
    )
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == MediaPlayerState.PLAYING

    client.frames[100] = 1000
    FakeMonitor.instances[-1].emit(
        "timelinePositionChangedManually", [{"handle": 100, "value": 1000.0}]
    )
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).attributes[ATTR_MEDIA_POSITION] == 20.0

    # Unknown timeline handle: triggers a structure re-read, no crash.
    FakeMonitor.instances[-1].emit("timelineTransport", [{"handle": 999, "value": 1.0}])
    await hass.async_block_till_done()


TIMECODE = "sensor.pixera_192_168_10_11_timeline_1_timecode"
NEXT_CUE = "sensor.pixera_192_168_10_11_timeline_1_next_cue"
CUES = "sensor.pixera_192_168_10_11_timeline_1_cues"


async def test_sensors(hass: HomeAssistant, fake_pixera, freezer) -> None:
    """Timecode, next cue and cue list change only on real events."""
    from datetime import timedelta

    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    await _setup(hass)
    # Paused at frame 500 = 10 s; cues at 5 s (Intro) and 20 s (Finale).
    assert hass.states.get(TIMECODE).state == "00:00:10:00"
    assert hass.states.get(TIMECODE).attributes["running"] is False
    assert hass.states.get(NEXT_CUE).state == "unknown"  # not playing
    assert hass.states.get(NEXT_CUE).attributes["next_cue_name"] == "Finale"

    cues = hass.states.get(CUES)
    assert cues.state == "2"
    assert cues.attributes["cues"] == [
        {"number": "1", "name": "Intro", "timecode": "00:00:05:00", "seconds": 5.0},
        {"number": "2.1", "name": "Finale", "timecode": "00:00:20:00", "seconds": 20.0},
    ]
    assert cues.attributes["current_cue_name"] == "Intro"

    # Play: next cue is 10 s ahead.
    client = fake_pixera.instances[-1]
    await hass.services.async_call(
        MP_DOMAIN, "media_play", {ATTR_ENTITY_ID: ENTITY}, blocking=True
    )
    await hass.async_block_till_done()
    start = dt_util.utcnow()
    next_at = dt_util.parse_datetime(hass.states.get(NEXT_CUE).state)
    # Timestamp sensor states are whole seconds.
    assert abs((next_at - start).total_seconds() - 10) < 1.0
    assert hass.states.get(TIMECODE).attributes["running"] is True

    # While playing, polls that match the extrapolation change nothing.
    changes: list = []
    hass.bus.async_listen("state_changed", changes.append)
    for step in range(1, 4):  # 3 s of playback, poll each second
        freezer.tick(timedelta(seconds=1))
        client.frames[100] = 500 + 50 * step
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert [c.data["entity_id"] for c in changes] == []

    # Reaching the cue updates current cue and next cue once.
    freezer.tick(timedelta(seconds=7.2))
    client.frames[100] = 1010
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(CUES).attributes["current_cue_name"] == "Finale"
    assert hass.states.get(NEXT_CUE).state == "unknown"  # no cue after Finale

    # A real jump does change the state.
    client.frames[100] = 100
    await hass.services.async_call(
        MP_DOMAIN, "media_pause", {ATTR_ENTITY_ID: ENTITY}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(TIMECODE).state == "00:00:02:00"


async def test_card_registered(hass: HomeAssistant, fake_pixera) -> None:
    from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL

    await _setup(hass)
    urls = hass.data[DATA_EXTRA_MODULE_URL].urls
    assert any(u.startswith("/pixera_static/pixera-timecode-card.js?v=") for u in urls)


def test_timecode_format() -> None:
    from custom_components.pixera.coordinator import frames_to_timecode

    assert frames_to_timecode(0, 50) == "00:00:00:00"
    assert frames_to_timecode(49, 50) == "00:00:00:49"
    assert frames_to_timecode(50 * 3661 + 7, 50) == "01:01:01:07"
    assert frames_to_timecode(30, 29.97) == "00:00:01:00"


async def test_cue_buttons(hass: HomeAssistant, fake_pixera) -> None:
    """One button per cue; the play option decides whether it starts playback."""
    entry = await _setup(hass)
    client = fake_pixera.instances[-1]
    buttons = sorted(hass.states.async_entity_ids("button"))
    assert buttons == [
        "button.pixera_192_168_10_11_timeline_1_cue_1_intro",
        "button.pixera_192_168_10_11_timeline_1_cue_2_1_finale",
    ], buttons
    finale = "button.pixera_192_168_10_11_timeline_1_cue_2_1_finale"
    assert hass.states.get(finale).attributes["cue_number"] == "2.1"
    assert hass.states.get(finale).attributes["timecode"] == "00:00:20:00"

    # Default: only apply the cue.
    await hass.services.async_call("button", "press", {ATTR_ENTITY_ID: finale}, blocking=True)
    assert client.calls[-1] == ("apply", 202, None)

    # Option on: apply, then play.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"cue_buttons_play": True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    client = fake_pixera.instances[-1]  # options change reloads the entry
    await hass.services.async_call("button", "press", {ATTR_ENTITY_ID: finale}, blocking=True)
    assert client.calls[-2:] == [("apply", 202, None), ("transport", 100, 1)]


async def test_apply_cue_play_option(hass: HomeAssistant, fake_pixera) -> None:
    await _setup(hass)
    client = fake_pixera.instances[-1]
    await hass.services.async_call(
        DOMAIN, "apply_cue", {ATTR_ENTITY_ID: ENTITY, "cue_number": "1", "play": True}, blocking=True
    )
    assert client.calls[-2:] == [("apply", 201, None), ("transport", 100, 1)]
    await hass.services.async_call(
        DOMAIN, "apply_cue", {ATTR_ENTITY_ID: ENTITY, "cue": "Intro"}, blocking=True
    )
    assert client.calls[-1] == ("apply_name", 100, "Intro", None)
