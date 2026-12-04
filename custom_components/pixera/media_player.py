"""Media player entities: one per Pixera timeline."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import PixeraError
from .const import (
    ATTR_BLEND_DURATION,
    ATTR_CUE,
    ATTR_CUE_NUMBER,
    ATTR_PLAY,
    DOMAIN,
    SERVICE_APPLY_CUE,
    TRANSPORT_PAUSE,
    TRANSPORT_PLAY,
    TRANSPORT_STOP,
)
from .coordinator import PixeraConfigEntry, PixeraCoordinator, PixeraCue, PixeraTimeline

STATE_MAP = {
    TRANSPORT_PLAY: MediaPlayerState.PLAYING,
    TRANSPORT_PAUSE: MediaPlayerState.PAUSED,
    TRANSPORT_STOP: MediaPlayerState.IDLE,
}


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
        if new:
            known.update(new)
            async_add_entities(PixeraTimelinePlayer(coordinator, name) for name in new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_APPLY_CUE,
        {
            vol.Exclusive(ATTR_CUE, "cue"): cv.string,
            vol.Exclusive(ATTR_CUE_NUMBER, "cue"): cv.string,
            vol.Optional(ATTR_BLEND_DURATION): vol.Coerce(float),
            vol.Optional(ATTR_PLAY, default=False): cv.boolean,
        },
        "async_apply_cue",
    )


def _normalize_number(value: str) -> str:
    """'2', '2.0' and '2.0.0' all mean cue 2; '2.1' stays '2.1'."""
    parts = str(value).strip().split(".")
    while len(parts) > 1 and parts[-1].strip("0") == "":
        parts.pop()
    return ".".join(str(int(p)) if p.isdigit() else p for p in parts)


def _cue_label(cue: PixeraCue) -> str:
    if cue.number and cue.name:
        return f"{cue.number} {cue.name}"
    return cue.name or cue.number


class PixeraTimelinePlayer(CoordinatorEntity[PixeraCoordinator], MediaPlayerEntity):
    """A Pixera timeline as a media player."""

    _unrecorded_attributes = frozenset({"cues", "current_frame"})

    _attr_has_entity_name = True
    _attr_supported_features = (
        MediaPlayerEntityFeature.PLAY
        | MediaPlayerEntityFeature.PAUSE
        | MediaPlayerEntityFeature.STOP
        | MediaPlayerEntityFeature.NEXT_TRACK
        | MediaPlayerEntityFeature.PREVIOUS_TRACK
        | MediaPlayerEntityFeature.SEEK
        | MediaPlayerEntityFeature.SELECT_SOURCE
    )

    def __init__(self, coordinator: PixeraCoordinator, timeline_name: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._timeline_name = timeline_name
        self._attr_name = timeline_name
        self._attr_unique_id = f"{entry.entry_id}_{timeline_name}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="AV Stumpfl",
            model="Pixera",
            sw_version=(
                f"API {coordinator.api_revision}" if coordinator.api_revision else None
            ),
        )

    @property
    def _timeline(self) -> PixeraTimeline | None:
        return (self.coordinator.data or {}).get(self._timeline_name)

    def _require_timeline(self) -> PixeraTimeline:
        timeline = self._timeline
        if timeline is None:
            raise HomeAssistantError(
                f"Timeline '{self._timeline_name}' was not found in Pixera"
            )
        return timeline

    @property
    def available(self) -> bool:
        return super().available and self._timeline is not None

    @property
    def state(self) -> MediaPlayerState | None:
        timeline = self._timeline
        if timeline is None:
            return None
        return STATE_MAP.get(timeline.transport, MediaPlayerState.ON)

    @property
    def media_title(self) -> str | None:
        return self._timeline_name

    @property
    def media_position(self) -> float | None:
        timeline = self._timeline
        return timeline.position if timeline else None

    @property
    def media_position_updated_at(self):
        timeline = self._timeline
        return timeline.updated_at if timeline else None

    @property
    def source_list(self) -> list[str] | None:
        timeline = self._timeline
        if not timeline or not timeline.cues:
            return None
        return [_cue_label(cue) for cue in timeline.cues]

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        timeline = self._timeline
        if timeline is None:
            return None
        return {
            "fps": timeline.fps,
            "live_feedback": self.coordinator.push_connected,
            "current_frame": timeline.frames,
            "cues": [
                {
                    "number": cue.number,
                    "name": cue.name,
                    "timecode": timeline.timecode(cue.time),
                    "seconds": round(cue.time / timeline.fps, 3) if timeline.fps else None,
                }
                for cue in timeline.cues
            ],
        }

    async def _run(self, coro) -> None:
        try:
            await coro
        except PixeraError as err:
            raise HomeAssistantError(f"Pixera: {err}") from err
        # Refresh right away (not debounced) so the UI follows the command.
        await self.coordinator.async_refresh()

    async def async_media_play(self) -> None:
        timeline = self._require_timeline()
        await self._run(
            self.coordinator.client.set_transport_mode(timeline.handle, TRANSPORT_PLAY)
        )

    async def async_media_pause(self) -> None:
        timeline = self._require_timeline()
        await self._run(
            self.coordinator.client.set_transport_mode(timeline.handle, TRANSPORT_PAUSE)
        )

    async def async_media_stop(self) -> None:
        timeline = self._require_timeline()
        await self._run(
            self.coordinator.client.set_transport_mode(timeline.handle, TRANSPORT_STOP)
        )

    async def async_media_next_track(self) -> None:
        timeline = self._require_timeline()
        await self._run(self.coordinator.client.next_cue(timeline.handle))

    async def async_media_previous_track(self) -> None:
        timeline = self._require_timeline()
        await self._run(self.coordinator.client.previous_cue(timeline.handle))

    async def async_media_seek(self, position: float) -> None:
        timeline = self._require_timeline()
        if not timeline.fps:
            raise HomeAssistantError("Timeline frame rate is unknown")
        client = self.coordinator.client
        if timeline.transport == TRANSPORT_STOP:
            # Pixera ignores position changes on a stopped timeline.
            try:
                await client.set_transport_mode(timeline.handle, TRANSPORT_PAUSE)
            except PixeraError as err:
                raise HomeAssistantError(f"Pixera: {err}") from err
        await self._run(
            client.set_current_time(timeline.handle, round(position * timeline.fps))
        )

    async def async_select_source(self, source: str) -> None:
        timeline = self._require_timeline()
        for cue in timeline.cues:
            if _cue_label(cue) == source:
                await self._run(self.coordinator.client.apply_cue(cue.handle))
                return  # source select only applies the cue
        raise ServiceValidationError(f"Unknown cue '{source}'")

    async def async_apply_cue(
        self,
        cue: str | None = None,
        cue_number: str | None = None,
        blend_duration: float | None = None,
        play: bool = False,
    ) -> None:
        """Handle the pixera.apply_cue action."""
        timeline = self._require_timeline()
        if cue is None and cue_number is None:
            raise ServiceValidationError("Give either cue or cue_number")
        match = None
        if cue_number is not None:
            wanted = _normalize_number(cue_number)
            match = next((c for c in timeline.cues if c.number == wanted), None)
            if match is None:
                raise ServiceValidationError(
                    f"Timeline '{self._timeline_name}' has no cue number {wanted}"
                )
        try:
            await self.coordinator.async_apply_cue(
                timeline, match, cue, blend_duration, play
            )
        except PixeraError as err:
            raise HomeAssistantError(f"Pixera: {err}") from err
