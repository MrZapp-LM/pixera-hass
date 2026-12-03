"""Async client for the Pixera JSON-RPC API over TCP.

Pixera's API port can be configured in two TCP flavours:

* ``tcp`` - "JSON/TCP": every message is ``b"pxr1"`` + uint32 little endian
  payload length + UTF-8 JSON.
* ``dl`` - "JSON/TCP (dl)": every message is UTF-8 JSON followed by ``b"0xPX"``.

Replies in either framing are understood, whichever mode is used to send.
Messages with ``"type": "monEvent"`` are monitoring events and are ignored.
"""

from __future__ import annotations

import asyncio
import json
import logging
import struct
from typing import Any

from .const import MODE_DL, MODE_TCP

_LOGGER = logging.getLogger(__name__)

TAG = b"pxr1"
DELIM = b"0xPX"


class PixeraError(Exception):
    """Base error for the Pixera client."""


class PixeraConnectionError(PixeraError):
    """Pixera could not be reached or the connection dropped."""


class PixeraRpcError(PixeraError):
    """Pixera answered a call with an error."""


def encode_message(payload: dict[str, Any], mode: str) -> bytes:
    """Frame one JSON-RPC message for the given port mode."""
    data = json.dumps(payload, separators=(",", ":")).encode()
    if mode == MODE_DL:
        return data + DELIM
    return TAG + struct.pack("<I", len(data)) + data


class FrameDecoder:
    """Incremental decoder that accepts both framings."""

    def __init__(self) -> None:
        self._buf = b""

    def reset(self) -> None:
        self._buf = b""

    def push(self, chunk: bytes) -> list[str]:
        self._buf += chunk
        out: list[str] = []
        while self._buf:
            if self._buf[:1] in (b"\n", b"\r", b" "):
                self._buf = self._buf[1:]
                continue
            if self._buf.startswith(TAG):
                if len(self._buf) < 8:
                    break
                (size,) = struct.unpack("<I", self._buf[4:8])
                if len(self._buf) < 8 + size:
                    break
                out.append(self._buf[8 : 8 + size].decode())
                self._buf = self._buf[8 + size :]
                continue
            if len(self._buf) < len(TAG) and TAG.startswith(self._buf):
                break  # partial tag
            idx = self._buf.find(DELIM)
            if idx < 0:
                break
            out.append(self._buf[:idx].decode())
            self._buf = self._buf[idx + len(DELIM) :]
        return out


class PixeraMonitor:
    """Second connection that receives Pixera's pushed monitoring events.

    Events look like::

        {"type": "monEvent", "name": "timelineTransport",
         "entries": [{"handle": 8045443924430393, "value": 1.0}], ...}

    ``run()`` connects, enables push mode and calls ``on_event(name, entries)``
    for every event until the connection drops; then it raises
    ``PixeraConnectionError``. The caller decides when to reconnect.
    """

    # Per-frame subjects: Home Assistant extrapolates the position itself.
    UNSUBSCRIBE = ("timelinePositions", "timelineCountdowns")

    def __init__(self, host: str, port: int, mode: str = MODE_TCP, timeout: float = 5.0) -> None:
        self.host = host
        self.port = port
        self.mode = mode
        self.timeout = timeout
        self._writer: asyncio.StreamWriter | None = None

    async def close(self) -> None:
        writer, self._writer = self._writer, None
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    async def run(self, on_event, on_connected=None) -> None:
        try:
            reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), self.timeout
            )
        except (OSError, TimeoutError) as err:
            raise PixeraConnectionError(
                f"Cannot reach Pixera at {self.host}:{self.port}: {err}"
            ) from err
        decoder = FrameDecoder()
        setup: list[tuple[str, dict[str, Any]]] = []
        if self.mode == MODE_DL:
            # Without this, events on a dl port arrive without the 0xPX delimiter.
            setup.append(("Pixera.Utility.setMonitoringHasDelimiter", {"hasDelimiter": True}))
        setup.append(("Pixera.Utility.setMonitoringEventMode", {"mode": "all"}))
        setup += [
            ("Pixera.Utility.unsubscribeMonitoringSubject", {"subject": s})
            for s in self.UNSUBSCRIBE
        ]
        try:
            for msg_id, (method, params) in enumerate(setup, start=1):
                self._writer.write(
                    encode_message(
                        {"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params},
                        self.mode,
                    )
                )
            await self._writer.drain()
            if on_connected is not None:
                on_connected()
            while True:
                chunk = await reader.read(65536)
                if not chunk:
                    raise PixeraConnectionError("Pixera closed the monitoring connection")
                for text in decoder.push(chunk):
                    try:
                        msg = json.loads(text)
                    except ValueError:
                        continue
                    if isinstance(msg, dict) and msg.get("type") == "monEvent":
                        on_event(str(msg.get("name", "")), msg.get("entries") or [])
        except OSError as err:
            raise PixeraConnectionError(f"Monitoring connection failed: {err}") from err
        finally:
            await self.close()


class PixeraClient:
    """Keeps one TCP connection to Pixera and serialises calls over it."""

    def __init__(
        self, host: str, port: int, mode: str = MODE_TCP, timeout: float = 5.0
    ) -> None:
        if mode not in (MODE_TCP, MODE_DL):
            raise ValueError(f"Unknown mode {mode!r}")
        self.host = host
        self.port = port
        self.mode = mode
        self.timeout = timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._decoder = FrameDecoder()
        self._pending: list[str] = []
        self._lock = asyncio.Lock()
        self._next_id = 1

    @property
    def connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def _connect(self) -> None:
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), self.timeout
            )
        except (OSError, TimeoutError) as err:
            raise PixeraConnectionError(
                f"Cannot reach Pixera at {self.host}:{self.port}: {err}"
            ) from err
        self._decoder.reset()
        self._pending.clear()

    async def close(self) -> None:
        writer, self._writer, self._reader = self._writer, None, None
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    async def call(self, method: str, **params: Any) -> Any:
        """Call a Pixera API method and return its result.

        Parameters that are ``None`` are left out, which is how Pixera's
        optional parameters are omitted.
        """
        params = {k: v for k, v in params.items() if v is not None}
        async with self._lock:
            for attempt in (1, 2):
                try:
                    if not self.connected:
                        await self._connect()
                    return await self._call_once(method, params)
                except PixeraConnectionError:
                    await self.close()
                    if attempt == 2:
                        raise
                    _LOGGER.debug("Reconnecting to Pixera for %s", method)
        raise AssertionError("unreachable")

    async def _call_once(self, method: str, params: dict[str, Any]) -> Any:
        assert self._reader is not None and self._writer is not None
        msg_id = self._next_id
        self._next_id = 1 if self._next_id > 2_000_000_000 else self._next_id + 1
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id, "method": method}
        if params:
            message["params"] = params
        try:
            self._writer.write(encode_message(message, self.mode))
            await self._writer.drain()
            async with asyncio.timeout(self.timeout):
                while True:
                    while not self._pending:
                        chunk = await self._reader.read(65536)
                        if not chunk:
                            raise PixeraConnectionError("Pixera closed the connection")
                        self._pending.extend(self._decoder.push(chunk))
                    text = self._pending.pop(0)
                    try:
                        reply = json.loads(text)
                    except ValueError:
                        _LOGGER.debug("Unparseable message from Pixera: %.200s", text)
                        continue
                    if not isinstance(reply, dict) or reply.get("type") == "monEvent":
                        continue
                    if reply.get("id") != msg_id:
                        continue
                    if "error" in reply and reply["error"] is not None:
                        err = reply["error"]
                        if isinstance(err, dict):
                            err = err.get("message", err)
                        raise PixeraRpcError(f"{method}: {err}")
                    result = reply.get("result")
                    # Pixera reports failures as a result object, e.g.
                    # {"_pixc": {"type": 125, "typeName": "Exception"}}
                    if isinstance(result, dict) and isinstance(result.get("_pixc"), dict):
                        type_name = result["_pixc"].get("typeName", "error")
                        raise PixeraRpcError(f"{method}: Pixera returned {type_name}")
                    return result
        except TimeoutError as err:
            raise PixeraConnectionError(
                f"Pixera did not answer {method} within {self.timeout} s"
            ) from err
        except OSError as err:
            raise PixeraConnectionError(f"Connection to Pixera failed: {err}") from err

    # ----- convenience wrappers -------------------------------------------

    async def get_api_revision(self) -> int:
        return int(await self.call("Pixera.Utility.getApiRevision"))

    async def get_timelines(self) -> list[int]:
        return list(await self.call("Pixera.Timelines.getTimelines") or [])

    async def get_timeline_name(self, handle: int) -> str:
        return str(await self.call("Pixera.Timelines.Timeline.getName", handle=handle))

    async def get_cues(self, timeline: int) -> list[int]:
        return list(
            await self.call("Pixera.Timelines.Timeline.getCues", handle=timeline) or []
        )

    async def get_cue_name(self, cue: int) -> str:
        return str(await self.call("Pixera.Timelines.Cue.getName", handle=cue))

    async def get_cue_number(self, cue: int) -> str:
        parts = await self.call("Pixera.Timelines.Cue.getNumberComponents", handle=cue)
        parts = [int(p) for p in (parts or [])]
        while len(parts) > 1 and parts[-1] == 0:
            parts.pop()
        return ".".join(str(p) for p in parts)

    async def get_cue_time(self, cue: int) -> float:
        """Position of the cue in frames."""
        return float(await self.call("Pixera.Timelines.Cue.getTime", handle=cue) or 0)

    async def get_fps(self, timeline: int) -> float:
        return float(await self.call("Pixera.Timelines.Timeline.getFps", handle=timeline))

    async def get_transport_mode(self, timeline: int) -> int:
        return int(
            await self.call("Pixera.Timelines.Timeline.getTransportMode", handle=timeline)
        )

    async def set_transport_mode(self, timeline: int, mode: int) -> None:
        await self.call(
            "Pixera.Timelines.Timeline.setTransportMode", handle=timeline, mode=mode
        )

    async def get_current_time(self, timeline: int) -> int:
        """Current position in frames."""
        return int(
            await self.call("Pixera.Timelines.Timeline.getCurrentTime", handle=timeline)
        )

    async def set_current_time(self, timeline: int, frames: int) -> None:
        await self.call(
            "Pixera.Timelines.Timeline.setCurrentTime", handle=timeline, time=frames
        )

    async def next_cue(self, timeline: int) -> None:
        await self.call("Pixera.Timelines.Timeline.moveToNextCue", handle=timeline)

    async def previous_cue(self, timeline: int) -> None:
        await self.call("Pixera.Timelines.Timeline.moveToPreviousCue", handle=timeline)

    async def apply_cue(
        self, cue: int, blend_duration: float | None = None
    ) -> None:
        await self.call(
            "Pixera.Timelines.Cue.apply", handle=cue, blendDuration=blend_duration
        )

    async def apply_cue_by_name(
        self, timeline: int, name: str, blend_duration: float | None = None
    ) -> None:
        await self.call(
            "Pixera.Timelines.Timeline.applyCueWithName",
            handle=timeline,
            name=name,
            blendDuration=blend_duration,
        )
