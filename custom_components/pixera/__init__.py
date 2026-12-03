"""The Pixera integration."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .api import PixeraClient, PixeraError
from .const import CONF_MODE, DEFAULT_MODE
from .coordinator import PixeraConfigEntry, PixeraCoordinator

PLATFORMS: list[Platform] = [Platform.MEDIA_PLAYER]


async def async_setup_entry(hass: HomeAssistant, entry: PixeraConfigEntry) -> bool:
    """Set up Pixera from a config entry."""
    client = PixeraClient(
        entry.data[CONF_HOST],
        entry.data[CONF_PORT],
        entry.data.get(CONF_MODE, DEFAULT_MODE),
    )
    try:
        await client.get_api_revision()
    except PixeraError as err:
        await client.close()
        raise ConfigEntryNotReady(str(err)) from err

    coordinator = PixeraCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: PixeraConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.client.close()
    return unloaded
