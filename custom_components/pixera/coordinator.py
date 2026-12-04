"""Polling coordinator for Pixera timelines."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import asyncio
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import PixeraClient, PixeraError, PixeraMonitor
from .const import (
    DOMAIN,
    MONITOR_RETRY_SECONDS,
    PUSH_POLL_INTERVAL_SECONDS,
    STATE_INTERVAL_SECONDS,
    STRUCTURE_INTERVAL_SECONDS,
)

_LOGGER = logging.getLogger(__name__)


def frames_to_timecode(frames: float, fps: float) -> str:
    """Frames to HH:MM:SS:FF (non drop-frame)."""
    base = max(1, round(fps)) if fps else 25
    total = max(0, int(frames))
    ff = total % base
    seconds = total // base
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}:{ff:02d}"


@dataclass
class PixeraCue:
    handle: int
    name: str
    number: str
    time: float = 0.0  # frames


@dataclass
class PixeraTimeline:
    handle: int
    name: str
    fps: float
    cues: list[PixeraCue] = field(default_factory=list)
    transport: int = 0
    frames: int = 0
    updated_at: object = None

    @property
    def position(self) -> float | None:
        if not self.fps:
            return None
        return self.frames / self.fps

    def frames_now(self) -> float:
        """Current frame, extrapolated from the last reading while playing."""
        if self.transport == 1 and self.fps and self.updated_at is not None:
            elapsed = (dt_util.utcnow() - self.updated_at).total_seconds()
            return self.frames + max(0.0, elapsed) * self.fps
        return float(self.frames)

    def timecode(self, frames: float | None = None) -> str:
        return frames_to_timecode(self.frames_now() if frames is None else frames, self.fps)

    def current_cue(self, frames: float | None = None) -> PixeraCue | None:
        """Last cue at or before the playhead."""
        now = self.frames_now() if frames is None else frames
        passed = [cue for cue in self.cues if cue.time <= now]
        return passed[-1] if passed else None

    def next_cue(self, frames: float | None = None) -> PixeraCue | None:
        """First cue after the playhead."""
        now = self.frames_now() if frames is None else frames
        return next((cue for cue in self.cues if cue.time > now), None)


type PixeraConfigEntry = ConfigEntry[PixeraCoordinator]


class PixeraCoordinator(DataUpdateCoordinator[dict[str, PixeraTimeline]]):
    """Polls Pixera. Data is keyed by timeline name."""

    config_entry: PixeraConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: PixeraConfigEntry,
        client: PixeraClient,
        monitor: PixeraMonitor | None = None,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=STATE_INTERVAL_SECONDS),
        )
        self.client = client
        self.monitor = monitor
        self.push_connected = False
        self._refreshing: set[int] = set()
        self.api_revision: int | None = None
        self._structure: dict[str, PixeraTimeline] = {}
        self._structure_read = 0.0

    @staticmethod
    def apply_reading(timeline: PixeraTimeline, transport: int, frames: int) -> bool:
        """Store a transport/position reading; return True if it changed anything.

        While a timeline plays, the position is extrapolated from the last
        reading. A reading within half a second of that estimate is dropped, so
        a regular poll leaves the state (and its timestamp) untouched and Home
        Assistant fires no state change for it.
        """
        if transport != timeline.transport or timeline.updated_at is None:
            timeline.transport = transport
            timeline.frames = frames
            timeline.updated_at = dt_util.utcnow()
            return True
        tolerance = timeline.fps * 0.5 if transport == 1 and timeline.fps else 0
        if abs(frames - timeline.frames_now()) > tolerance:
            timeline.frames = frames
            timeline.updated_at = dt_util.utcnow()
            return True
        return False

    def request_structure_refresh(self) -> None:
        """Make the next update re-read timelines and cues."""
        self._structure_read = 0.0

    async def _read_structure(self) -> dict[str, PixeraTimeline]:
        client = self.client
        if self.api_revision is None:
            self.api_revision = await client.get_api_revision()
        timelines: dict[str, PixeraTimeline] = {}
        for handle in await client.get_timelines():
            name = await client.get_timeline_name(handle)
            if not name or name in timelines:
                continue
            cues = [
                PixeraCue(
                    handle=cue,
                    name=await client.get_cue_name(cue),
                    number=await client.get_cue_number(cue),
                    time=await client.get_cue_time(cue),
                )
                for cue in await client.get_cues(handle)
            ]
            cues.sort(key=lambda cue: cue.time)
            timelines[name] = PixeraTimeline(
                handle=handle,
                name=name,
                fps=await client.get_fps(handle),
                cues=cues,
            )
        return timelines

    async def _async_update_data(self) -> dict[str, PixeraTimeline]:
        try:
            now = time.monotonic()
            if now - self._structure_read > STRUCTURE_INTERVAL_SECONDS:
                structure = await self._read_structure()
                # Keep the known playhead so a re-read does not look like a jump.
                for name, timeline in structure.items():
                    if (old := self._structure.get(name)) is not None:
                        timeline.transport = old.transport
                        timeline.frames = old.frames
                        timeline.updated_at = old.updated_at
                self._structure = structure
                self._structure_read = now
            for timeline in self._structure.values():
                self.apply_reading(
                    timeline,
                    await self.client.get_transport_mode(timeline.handle),
                    await self.client.get_current_time(timeline.handle),
                )
        except PixeraError as err:
            # Handles may be stale after a project reload: re-read next time.
            self.request_structure_refresh()
            raise UpdateFailed(str(err)) from err
        return dict(self._structure)

    async def async_apply_cue(
        self,
        timeline: PixeraTimeline,
        cue: PixeraCue | None = None,
        cue_name: str | None = None,
        blend_duration: float | None = None,
        play: bool = False,
    ) -> None:
        """Apply a cue (by object or name), optionally start playback, refresh."""
        if cue is not None:
            await self.client.apply_cue(cue.handle, blend_duration)
        else:
            await self.client.apply_cue_by_name(timeline.handle, cue_name, blend_duration)
        if play:
            await self.client.set_transport_mode(timeline.handle, 1)
        await self.async_refresh()

    # ----- live feedback ----------------------------------------------------

    def start_monitor(self) -> None:
        """Start listening for Pixera's pushed events in the background."""
        if self.monitor is not None:
            self.config_entry.async_create_background_task(
                self.hass, self._monitor_loop(), f"{DOMAIN} monitor"
            )

    async def _monitor_loop(self) -> None:
        assert self.monitor is not None
        try:
            while True:
                try:
                    await self.monitor.run(self._on_event, self._on_push_connected)
                except PixeraError as err:
                    _LOGGER.debug("Pixera live feedback lost: %s", err)
                self._set_push_connected(False)
                await asyncio.sleep(MONITOR_RETRY_SECONDS)
        finally:
            await self.monitor.close()

    def _on_push_connected(self) -> None:
        self._set_push_connected(True)
        # Catch up on anything that changed while we were not listening.
        self.hass.async_create_task(self.async_refresh())

    def _set_push_connected(self, connected: bool) -> None:
        if connected == self.push_connected:
            return
        self.push_connected = connected
        _LOGGER.info(
            "Pixera live feedback %s", "connected" if connected else "lost, polling"
        )
        self.update_interval = timedelta(
            seconds=PUSH_POLL_INTERVAL_SECONDS if connected else STATE_INTERVAL_SECONDS
        )

    def _timeline_by_handle(self, handle: Any) -> PixeraTimeline | None:
        for timeline in self._structure.values():
            if timeline.handle == handle:
                return timeline
        return None

    def _on_event(self, name: str, entries: list[dict[str, Any]]) -> None:
        if self.data is None:
            return
        changed = False
        for entry in entries:
            timeline = self._timeline_by_handle(entry.get("handle"))
            if timeline is None:
                if name.startswith("timeline"):
                    self.request_structure_refresh()  # a timeline we do not know yet
                continue
            value = entry.get("value")
            if name == "timelineTransport" and value is not None:
                timeline.transport = int(value)
                timeline.updated_at = dt_util.utcnow()
                changed = True
                # The position at which it paused/stopped matters for the UI.
                self._schedule_position_read(timeline)
            elif name == "timelinePositions" and value is not None:
                # Only if unsubscribing was not honoured: keep data, no UI write.
                timeline.frames = int(value)
                timeline.updated_at = dt_util.utcnow()
            elif name == "timelinePositionChangedManually":
                self._schedule_position_read(timeline)
        if changed:
            self.async_set_updated_data(dict(self._structure))
        elif not name.startswith("timeline"):
            _LOGGER.debug("Pixera event %s: %s", name, entries)

    def _schedule_position_read(self, timeline: PixeraTimeline) -> None:
        if timeline.handle in self._refreshing:
            return
        self._refreshing.add(timeline.handle)
        self.hass.async_create_task(self._read_position(timeline))

    async def _read_position(self, timeline: PixeraTimeline) -> None:
        try:
            self.apply_reading(
                timeline,
                await self.client.get_transport_mode(timeline.handle),
                await self.client.get_current_time(timeline.handle),
            )
        except PixeraError as err:
            _LOGGER.debug("Could not read Pixera position: %s", err)
            return
        finally:
            self._refreshing.discard(timeline.handle)
        self.async_set_updated_data(dict(self._structure))
