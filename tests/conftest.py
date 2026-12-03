"""Fixtures for Pixera tests."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from custom_components.pixera.api import PixeraConnectionError, PixeraRpcError


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


class FakePixera:
    """Stands in for PixeraClient: one timeline with two cues."""

    instances: list["FakePixera"] = []
    reachable = True

    def __init__(self, host, port, mode="tcp", timeout=5.0):
        self.host, self.port, self.mode = host, port, mode
        self.transport = {100: 2}
        self.frames = {100: 500}
        self.calls: list[tuple] = []
        FakePixera.instances.append(self)

    def _check(self):
        if not FakePixera.reachable:
            raise PixeraConnectionError("unreachable")

    async def close(self):
        pass

    async def get_api_revision(self):
        self._check()
        return 513

    async def get_timelines(self):
        self._check()
        return [100]

    async def get_timeline_name(self, handle):
        return {100: "Timeline 1"}[handle]

    async def get_cues(self, timeline):
        return [201, 202]

    async def get_cue_name(self, cue):
        return {201: "Intro", 202: "Finale"}[cue]

    async def get_cue_number(self, cue):
        return {201: "1", 202: "2.1"}[cue]

    async def get_cue_time(self, cue):
        return {201: 250.0, 202: 1000.0}[cue]  # 5 s and 20 s at 50 fps

    async def get_fps(self, timeline):
        return 50.0

    async def get_transport_mode(self, timeline):
        self._check()
        return self.transport[timeline]

    async def set_transport_mode(self, timeline, mode):
        self.calls.append(("transport", timeline, mode))
        self.transport[timeline] = mode

    async def get_current_time(self, timeline):
        return self.frames[timeline]

    async def set_current_time(self, timeline, frames):
        self.calls.append(("seek", timeline, frames))
        self.frames[timeline] = frames

    async def next_cue(self, timeline):
        self.calls.append(("next", timeline))

    async def previous_cue(self, timeline):
        self.calls.append(("previous", timeline))

    async def apply_cue(self, cue, blend_duration=None):
        self.calls.append(("apply", cue, blend_duration))

    async def apply_cue_by_name(self, timeline, name, blend_duration=None):
        if name not in ("Intro", "Finale"):
            raise PixeraRpcError("no such cue")
        self.calls.append(("apply_name", timeline, name, blend_duration))


class FakeMonitor:
    """Stands in for PixeraMonitor; tests push events through emit()."""

    instances: list["FakeMonitor"] = []

    def __init__(self, host, port, mode="tcp", timeout=5.0):
        self.on_event = None
        FakeMonitor.instances.append(self)

    async def run(self, on_event, on_connected=None):
        import asyncio

        self.on_event = on_event
        if on_connected:
            on_connected()
        await asyncio.Event().wait()  # until cancelled on unload

    async def close(self):
        pass

    def emit(self, name, entries):
        self.on_event(name, entries)


@pytest.fixture
def fake_pixera():
    FakePixera.instances = []
    FakePixera.reachable = True
    FakeMonitor.instances = []
    with (
        patch("custom_components.pixera.PixeraMonitor", FakeMonitor),
        patch("custom_components.pixera.PixeraClient", FakePixera),
        patch("custom_components.pixera.config_flow.PixeraClient", FakePixera),
    ):
        yield FakePixera
