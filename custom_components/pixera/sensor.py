"""Sensors per Pixera timeline: timecode, next cue, cue list.

None of them ticks while a timeline plays: their state changes only on real
events (play, pause, stop, jumps, reaching a cue), so they produce no
state_changed traffic. For a running display use the Pixera timecode card.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, TRANSPORT_PLAY
from .coordinator import PixeraConfigEntry, PixeraCoordinator, PixeraCue, PixeraTimeline


def next_cue_time(timeline: PixeraTimeline) -> tuple[PixeraCue, datetime] | None:
    """The next cue and when a playing timeline reaches it."""
    if timeline.transport != TRANSPORT_PLAY or not timeline.fps or timeline.updated_at is None:
        return None
    cue = timeline.next_cue()
    if cue is None:
        return None
    return cue, timeline.updated_at + timedelta(seconds=(cue.time - timeline.frames) / timeline.fps)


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
                PixeraNextCueSensor(coordinator, name),
                PixeraCuesSensor(coordinator, name),
            ]
        async_add_entities(entities)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class PixeraTimelineSensor(CoordinatorEntity[PixeraCoordinator], SensorEntity):
    """Base for sensors that belong to one timeline."""

    _attr_has_entity_name = True
    key: str
    follows_cues = False
    _unsub_cue: CALLBACK_TYPE | None = None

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
        self.async_on_remove(self._cancel_cue_timer)

    @callback
    def _cancel_cue_timer(self) -> None:
        if self._unsub_cue is not None:
            self._unsub_cue()
            self._unsub_cue = None

    @callback
    def async_write_ha_state(self) -> None:
        super().async_write_ha_state()
        # Re-render once when the playhead passes the next cue.
        if not self.follows_cues or self.hass is None:
            return
        self._cancel_cue_timer()
        timeline = self.timeline
        upcoming = next_cue_time(timeline) if timeline else None
        if upcoming is not None:
            self._unsub_cue = async_track_point_in_utc_time(
                self.hass, self._cue_reached, upcoming[1] + timedelta(milliseconds=50)
            )

    @callback
    def _cue_reached(self, _now) -> None:
        self._unsub_cue = None
        self.async_write_ha_state()


class PixeraTimecodeSensor(PixeraTimelineSensor):
    """Timecode (HH:MM:SS:FF) at the last start, stop, pause or jump.

    It does not count while the timeline plays; `running` tells whether it
    is moving on from this value.
    """

    key = "timecode"
    _attr_icon = "mdi:timer-outline"

    @property
    def native_value(self) -> str | None:
        timeline = self.timeline
        return timeline.timecode(timeline.frames) if timeline else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        timeline = self.timeline
        if timeline is None:
            return None
        return {
            "frame": timeline.frames,
            "seconds": round(timeline.frames / timeline.fps, 2) if timeline.fps else None,
            "fps": timeline.fps,
            "running": timeline.transport == TRANSPORT_PLAY,
        }


class PixeraNextCueSensor(PixeraTimelineSensor):
    """When the playing timeline reaches its next cue (timestamp).

    Constant while the timeline plays, so usable as an automation trigger
    (`trigger: time` with an offset) without updating every second.
    Unknown while paused or stopped, or after the last cue.
    """

    key = "next_cue"
    follows_cues = True
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:timer-sand"

    @property
    def native_value(self) -> datetime | None:
        timeline = self.timeline
        upcoming = next_cue_time(timeline) if timeline else None
        return upcoming[1] if upcoming else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        timeline = self.timeline
        if timeline is None:
            return None
        cue = timeline.next_cue()
        return {
            "next_cue_name": cue.name if cue else None,
            "next_cue_number": cue.number if cue else None,
            "next_cue_timecode": timeline.timecode(cue.time) if cue else None,
        }


class PixeraCuesSensor(PixeraTimelineSensor):
    """Number of cues; the list is in the attributes."""

    key = "cues"
    follows_cues = True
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
