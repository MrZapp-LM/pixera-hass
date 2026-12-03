"""One button per Pixera cue: pressing it applies (jumps to) the cue."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import PixeraError
from .const import CONF_BUTTON_PLAY, DOMAIN
from .coordinator import PixeraConfigEntry, PixeraCoordinator, PixeraCue, PixeraTimeline


def _cue_key(timeline: PixeraTimeline, cue: PixeraCue) -> str:
    """Stable key of a cue within its timeline: its number (or name)."""
    return cue.number or cue.name or str(cue.handle)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PixeraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    known: set[tuple[str, str]] = set()

    @callback
    def _add_new() -> None:
        new: list[PixeraCueButton] = []
        for timeline in coordinator.data.values():
            for cue in timeline.cues:
                key = (timeline.name, _cue_key(timeline, cue))
                if key not in known:
                    known.add(key)
                    new.append(PixeraCueButton(coordinator, timeline.name, key[1]))
        if new:
            async_add_entities(new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class PixeraCueButton(CoordinatorEntity[PixeraCoordinator], ButtonEntity):
    """Applies one cue. Unavailable when the cue no longer exists."""

    _attr_has_entity_name = True
    _attr_translation_key = "cue"
    _attr_icon = "mdi:play-box-outline"

    def __init__(self, coordinator: PixeraCoordinator, timeline_name: str, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._timeline_name = timeline_name
        self._key = key
        self._attr_unique_id = f"{entry.entry_id}_{timeline_name}_cue_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})
        self._update_placeholders()

    def _find(self) -> tuple[PixeraTimeline, PixeraCue] | None:
        timeline = (self.coordinator.data or {}).get(self._timeline_name)
        if timeline is None:
            return None
        for cue in timeline.cues:
            if _cue_key(timeline, cue) == self._key:
                return timeline, cue
        return None

    def _update_placeholders(self) -> None:
        found = self._find()
        name = found[1].name if found else ""
        self._attr_translation_placeholders = {
            "timeline": self._timeline_name,
            "cue": f"{self._key} {name}".strip() if name != self._key else self._key,
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        self._update_placeholders()
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        return super().available and self._find() is not None

    @property
    def extra_state_attributes(self):
        found = self._find()
        if found is None:
            return None
        timeline, cue = found
        return {
            "timeline": timeline.name,
            "cue_number": cue.number,
            "cue_name": cue.name,
            "timecode": timeline.timecode(cue.time),
        }

    async def async_press(self) -> None:
        found = self._find()
        if found is None:
            raise HomeAssistantError(
                f"Cue {self._key} no longer exists on '{self._timeline_name}'"
            )
        timeline, cue = found
        play = self.coordinator.config_entry.options.get(CONF_BUTTON_PLAY, False)
        try:
            await self.coordinator.async_apply_cue(timeline, cue, play=play)
        except PixeraError as err:
            raise HomeAssistantError(f"Pixera: {err}") from err
