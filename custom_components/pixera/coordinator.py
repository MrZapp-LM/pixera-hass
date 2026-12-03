"""Polling coordinator for Pixera timelines."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import PixeraClient, PixeraError
from .const import DOMAIN, STATE_INTERVAL_SECONDS, STRUCTURE_INTERVAL_SECONDS

_LOGGER = logging.getLogger(__name__)


@dataclass
class PixeraCue:
    handle: int
    name: str
    number: str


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


type PixeraConfigEntry = ConfigEntry[PixeraCoordinator]


class PixeraCoordinator(DataUpdateCoordinator[dict[str, PixeraTimeline]]):
    """Polls Pixera. Data is keyed by timeline name."""

    config_entry: PixeraConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: PixeraConfigEntry, client: PixeraClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=STATE_INTERVAL_SECONDS),
        )
        self.client = client
        self.api_revision: int | None = None
        self._structure: dict[str, PixeraTimeline] = {}
        self._structure_read = 0.0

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
                )
                for cue in await client.get_cues(handle)
            ]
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
                self._structure = await self._read_structure()
                self._structure_read = now
            for timeline in self._structure.values():
                timeline.transport = await self.client.get_transport_mode(
                    timeline.handle
                )
                timeline.frames = await self.client.get_current_time(timeline.handle)
                timeline.updated_at = dt_util.utcnow()
        except PixeraError as err:
            # Handles may be stale after a project reload: re-read next time.
            self.request_structure_refresh()
            raise UpdateFailed(str(err)) from err
        return dict(self._structure)
