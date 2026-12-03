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
