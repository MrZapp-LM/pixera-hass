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
