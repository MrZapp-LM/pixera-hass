"""Sensors per Pixera timeline: timecode, countdown to next cue, cue list."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, TRANSPORT_PLAY
from .coordinator import PixeraConfigEntry, PixeraCoordinator, PixeraTimeline

# While a timeline plays, timecode and countdown are re-rendered this often.
TICK = timedelta(seconds=1)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PixeraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def _add_new() -> None:
        new = [name for name in coordinator.data if name not in known]
        if not new:
            return
        known.update(new)
        entities: list[SensorEntity] = []
        for name in new:
            entities += [
                PixeraTimecodeSensor(coordinator, name),
                PixeraCountdownSensor(coordinator, name),
                PixeraCuesSensor(coordinator, name),
            ]
        async_add_entities(entities)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class PixeraTimelineSensor(CoordinatorEntity[PixeraCoordinator], SensorEntity):
    """Base for sensors that belong to one timeline."""

    _attr_has_entity_name = True
    key: str
    ticking = False

    def __init__(self, coordinator: PixeraCoordinator, timeline_name: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._timeline_name = timeline_name
        self._attr_translation_key = self.key
        self._attr_translation_placeholders = {"timeline": timeline_name}
        self._attr_unique_id = f"{entry.entry_id}_{timeline_name}_{self.key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def timeline(self) -> PixeraTimeline | None:
        return (self.coordinator.data or {}).get(self._timeline_name)

    @property
    def available(self) -> bool:
        return super().available and self.timeline is not None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.ticking:
            self.async_on_remove(
                async_track_time_interval(self.hass, self._tick, TICK)
            )

    @callback
    def _tick(self, _now) -> None:
        timeline = self.timeline
        if timeline is not None and timeline.transport == TRANSPORT_PLAY:
            self.async_write_ha_state()


class PixeraTimecodeSensor(PixeraTimelineSensor):
    """Current position as HH:MM:SS:FF."""

    key = "timecode"
    ticking = True
    _attr_icon = "mdi:timer-outline"

    @property
    def native_value(self) -> str | None:
        timeline = self.timeline
        return timeline.timecode() if timeline else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        timeline = self.timeline
        if timeline is None:
            return None
        frames = timeline.frames_now()
        return {
            "frame": int(frames),
            "seconds": round(frames / timeline.fps, 2) if timeline.fps else None,
            "fps": timeline.fps,
        }


class PixeraCountdownSensor(PixeraTimelineSensor):
    """Seconds until the next cue on the timeline."""

    key = "countdown"
    ticking = True
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:timer-sand"

    @property
    def native_value(self) -> float | None:
        timeline = self.timeline
        if timeline is None or not timeline.fps:
            return None
        frames = timeline.frames_now()
        cue = timeline.next_cue(frames)
        if cue is None:
            return None
        return round((cue.time - frames) / timeline.fps, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        timeline = self.timeline
        if timeline is None:
            return None
        frames = timeline.frames_now()
        cue = timeline.next_cue(frames)
        if cue is None:
            return {"timecode": None, "next_cue_name": None, "next_cue_number": None}
        return {
            "timecode": timeline.timecode(cue.time - frames),
            "next_cue_name": cue.name,
            "next_cue_number": cue.number,
            "next_cue_timecode": timeline.timecode(cue.time),
        }


class PixeraCuesSensor(PixeraTimelineSensor):
    """Number of cues; the list is in the attributes."""

    key = "cues"
    _attr_icon = "mdi:format-list-numbered"
    _unrecorded_attributes = frozenset({"cues"})
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        timeline = self.timeline
        return len(timeline.cues) if timeline else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        timeline = self.timeline
        if timeline is None:
            return None
        current = timeline.current_cue()
        return {
            "cues": [
                {
                    "number": cue.number,
                    "name": cue.name,
                    "timecode": timeline.timecode(cue.time),
                    "seconds": round(cue.time / timeline.fps, 2) if timeline.fps else None,
                }
                for cue in timeline.cues
            ],
            "current_cue_name": current.name if current else None,
            "current_cue_number": current.number if current else None,
        }
