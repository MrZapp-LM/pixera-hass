"""Opt-in read-only test against a real Pixera.

Run with: PIXERA_LIVE_HOST=192.168.10.11 pytest tests/test_live.py -s
"""

from __future__ import annotations

import os

import pytest
import pytest_socket
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant

from custom_components.pixera.const import CONF_MODE, DOMAIN

HOST = os.environ.get("PIXERA_LIVE_HOST")


@pytest.mark.skipif(not HOST, reason="PIXERA_LIVE_HOST not set")
async def test_live_setup(hass: HomeAssistant) -> None:
    pytest_socket.enable_socket()
    pytest_socket.socket_allow_hosts([HOST, "127.0.0.1"], allow_unix_socket=True)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: HOST,
            CONF_PORT: int(os.environ.get("PIXERA_LIVE_PORT", 1400)),
            CONF_MODE: os.environ.get("PIXERA_LIVE_MODE", "tcp"),
        },
        title=f"Pixera {HOST}",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    states = [s for s in hass.states.async_all("media_player")]
    assert states, "no timelines found"
    for state in states:
        print(state.entity_id, state.state, dict(state.attributes))
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.skipif(
    not (HOST and os.environ.get("PIXERA_LIVE_CONTROL") == "1"),
    reason="set PIXERA_LIVE_HOST and PIXERA_LIVE_CONTROL=1 to send commands",
)
async def test_live_transport(hass: HomeAssistant) -> None:
    """Plays, pauses, stops and seeks the first timeline, then restores it.

    This moves the real show: only run it when that is safe.
    """
    import asyncio

    from homeassistant.components.media_player import DOMAIN as MP_DOMAIN

    pytest_socket.enable_socket()
    pytest_socket.socket_allow_hosts([HOST, "127.0.0.1"], allow_unix_socket=True)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: HOST,
            CONF_PORT: int(os.environ.get("PIXERA_LIVE_PORT", 1400)),
            CONF_MODE: os.environ.get("PIXERA_LIVE_MODE", "tcp"),
        },
        title=f"Pixera {HOST}",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entity_id = hass.states.async_entity_ids("media_player")[0]
    before = hass.states.get(entity_id)
    start_state = before.state
    start_pos = before.attributes["media_position"]
    print("before:", start_state, start_pos)

    async def call(service, **data):
        await hass.services.async_call(
            MP_DOMAIN, service, {"entity_id": entity_id, **data}, blocking=True
        )
        await hass.async_block_till_done()
        state = hass.states.get(entity_id)
        print(f"{service}:", state.state, state.attributes.get("media_position"))
        return state

    try:
        assert (await call("media_play")).state == "playing"
        await asyncio.sleep(1.5)
        state = await call("media_pause")
        assert state.state == "paused"
        assert state.attributes["media_position"] > start_pos
        assert (await call("media_stop")).state == "idle"
        # Seeking a stopped timeline pauses it at the new position.
        state = await call("media_seek", seek_position=start_pos)
        assert state.state == "paused"
        assert abs(state.attributes["media_position"] - start_pos) < 0.1
    finally:
        # Put the timeline back the way it was.
        restore = {"playing": "media_play", "paused": "media_pause", "idle": "media_stop"}
        if start_state in restore:
            await call(restore[start_state])
        await call("media_seek", seek_position=start_pos)
        await hass.config_entries.async_unload(entry.entry_id)
