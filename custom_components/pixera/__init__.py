"""The Pixera integration."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .api import PixeraClient, PixeraError, PixeraMonitor
from .const import CONF_MODE, DEFAULT_MODE, DOMAIN
from .coordinator import PixeraConfigEntry, PixeraCoordinator

PLATFORMS: list[Platform] = [Platform.BUTTON, Platform.MEDIA_PLAYER, Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

CARD_FILE = "pixera-timecode-card.js"
CARD_URL = f"/{DOMAIN}_static/{CARD_FILE}"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the Pixera timecode card and load it in every dashboard."""
    integration = await async_get_integration(hass, DOMAIN)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(Path(__file__).parent / "frontend" / CARD_FILE), True)]
    )
    # The version query makes browsers fetch the new card after an update.
    add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: PixeraConfigEntry) -> bool:
    """Set up Pixera from a config entry."""
    host, port = entry.data[CONF_HOST], entry.data[CONF_PORT]
    mode = entry.data.get(CONF_MODE, DEFAULT_MODE)
    client = PixeraClient(host, port, mode)
    try:
        await client.get_api_revision()
    except PixeraError as err:
        await client.close()
        raise ConfigEntryNotReady(str(err)) from err

    coordinator = PixeraCoordinator(hass, entry, client, PixeraMonitor(host, port, mode))
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    coordinator.start_monitor()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: PixeraConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.client.close()
    return unloaded
