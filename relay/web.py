"""
Browser web-twin WebSocket endpoint.

The browser does not use the gadget's GHOST_SECRET and never sees the Gemini
API key.  Abuse protection is provided by per-IP/global concurrency limits and
a per-IP PTT-session rate limit.

Wire protocol (all control messages are JSON text frames):
  server -> client: {"type": "ready"}
  client -> server: {"type": "hello", "lang": "fr" | "es"}       (optional)
  client -> server: {"type": "ptt_start"}
  client -> server: binary mono PCM16LE, 16 kHz
  client -> server: {"type": "ptt_end"}
  server -> client: binary mono PCM16LE, 24 kHz
  server -> client: {"type": "turn_complete"}
  server -> client: {"type": "state", "state": "error", ...}

Audio is forwarded in memory only.  It is never written to disk or logged.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
from dataclasses import dataclass
from typing import Any, Callable

from aiohttp import WSMsgType, web

from relay.fast_voice import AudioFrame, ProviderError, TurnCompleteEvent
from relay.prompt import build_system_prompt
from relay.provider import default_provider_factory

LOG = logging.getLogger("ghostgotchi.relay.web")

_INPUT_RATE_HZ = 16_000
_OUTPUT_RATE_HZ = 24_000
_MAX_TURN_WAIT_SECONDS = 30.0
_ERROR_MESSAGE = "ghost is asleep"


def _env_number(name: str, default: int | float, cast: Callable[[str], int | float], minimum: int | float):
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = cast(raw)
    except (TypeError, ValueError):
        return default
    return max(minimum, value)


@dataclass(frozen=True)
class WebConfig:
    """Browser endpoint limits.  Defaults match the W1 task contract."""

    max_concurrent_per_ip: int = 1
    max_sessions_per_ip: int = 20
    rate_window_seconds: float = 3600.0
    max_concurrent_global: int = 4
    max_session_seconds: float = 120.0

    @classmethod
    def from_env(cls) -> "WebConfig":
        return cls(
            max_concurrent_per_ip=int(
                _env_number("WEB_MAX_CONCURRENT_PER_IP", 1, int, 0)
            ),
            max_sessions_per_ip=int(
                _env_number("WEB_MAX_SESSIONS_PER_IP", 20, int, 0)
            ),
            rate_window_seconds=float(
                _env_number("WEB_RATE_WINDOW_SECONDS", 3600.0, float, 0.0)
            ),
            max_concurrent_global=int(
                _env_number("WEB_MAX_CONCURRENT_GLOBAL", 4, int, 0)
            ),
            max_session_seconds=float(
                _env_number("WEB_MAX_SESSION_SECONDS", 120.0, float, 0.0)
            ),
        )


class _WebRuntime:
    """Process-local connection and per-IP session accounting."""

    def __init__(self, config: WebConfig):
        self.config = config
        self._lock = asyncio.Lock()
        self._connections_by_ip: dict[str, int] = {}
        self._session_starts_by_ip: dict[str, list[float]] = {}
        self._global_connections = 0

    async def acquire_connection(self, ip: str) -> bool:
        """Reserve one concurrent browser connection, atomically."""
        async with self._lock:
            if self._global_connections >= self.config.max_concurrent_global:
                return False
            if self._connections_by_ip.get(ip, 0) >= self.config.max_concurrent_per_ip:
                return False
            self._global_connections += 1
            self._connections_by_ip[ip] = self._connections_by_ip.get(ip, 0) + 1
            return True

    async def release_connection(self, ip: str) -> None:
        async with self._lock:
            self._global_connections = max(0, self._global_connections - 1)
            remaining = self._connections_by_ip.get(ip, 0) - 1
            if remaining > 0:
                self._connections_by_ip[ip] = remaining
            else:
                self._connections_by_ip.pop(ip, None)

    async def allow_session(self, ip: str) -> bool:
        """Consume one PTT-session slot for this IP, or reject the attempt."""
        now = time.monotonic()
        cutoff = now - self.config.rate_window_seconds
        async with self._lock:
            starts = self._session_starts_by_ip.setdefault(ip, [])
            # The list is append-ordered, so expired entries are a prefix.
            first_live = 0
            while first_live < len(starts) and starts[first_live] <= cutoff:
                first_live += 1
            if first_live:
                del starts[:first_live]
            if len(starts) >= self.config.max_sessions_per_ip:
                return False
            starts.append(now)
            return True


def _request_ip(request: web.Request) -> str:
    if request.remote:
        return request.remote
    transport = request.transport
    peer = transport.get_extra_info("peername") if transport is not None else None
    if isinstance(peer, tuple) and peer:
        return str(peer[0])
    return "unknown"


class _WebSession:
    """One browser WebSocket and its sequence of PTT turns."""

    def __init__(
        self,
        *,
        ws: web.WebSocketResponse,
        ip: str,
        runtime: _WebRuntime,
        provider_factory: Callable[[str], Any],
        state_store: Any | None = None,
    ):
        self.ws = ws
        self.ip = ip
        self.runtime = runtime
        self.config = runtime.config
        self.provider_factory = provider_factory
        # Shared ghost state (B1/W2). Used to pick the persona mood at PTT
        # start so a crying ghost sounds crying, not content.
        self.state_store = state_store

        self.lang = "fr"
        self.provider: Any | None = None
        self.ptt_open = False
        self.turn_done = asyncio.Event()
        self.turn_error = False
        self._send_lock = asyncio.Lock()
        self._timeout_task: asyncio.Task[None] | None = None

    async def run(self) -> None:
        LOG.info("web client connected")
        await self._send_json({"type": "ready"})
        self._timeout_task = asyncio.create_task(self._enforce_time_limit())
        try:
            while True:
                message = await self.ws.receive()
                if message.type == WSMsgType.TEXT:
                    await self._handle_text(message.data)
                elif message.type == WSMsgType.BINARY:
                    await self._handle_binary(message.data)
                elif message.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED):
                    break
                elif message.type == WSMsgType.ERROR:
                    break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Connection errors are expected when a browser tab goes away.
            LOG.info("web session ended type=%s", type(exc).__name__)
        finally:
            if self._timeout_task is not None:
                self._timeout_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await self._timeout_task
            self.ptt_open = False
            await self._close_provider()
            LOG.info("web client disconnected")

    async def _enforce_time_limit(self) -> None:
        try:
            await asyncio.sleep(self.config.max_session_seconds)
            await self._send_json({"type": "state", "state": "timeout"})
            with contextlib.suppress(Exception):
                await self.ws.close(code=1000, message=b"session timeout")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOG.info("web timeout close type=%s", type(exc).__name__)

    async def _handle_text(self, text: str) -> None:
        try:
            control = json.loads(text)
        except (TypeError, json.JSONDecodeError):
            return
        if not isinstance(control, dict):
            return

        kind = control.get("type")
        if kind == "hello":
            lang = control.get("lang")
            self.lang = lang if lang in ("fr", "es") else "fr"
        elif kind == "ptt_start":
            await self._start_ptt()
        elif kind == "ptt_end":
            await self._end_ptt()

    async def _start_ptt(self) -> None:
        if self.ptt_open:
            return
        if not await self.runtime.allow_session(self.ip):
            await self._send_json(
                {
                    "type": "state",
                    "state": "busy",
                    "reason": "rate_limited",
                    "message": "rate limit exceeded",
                }
            )
            with contextlib.suppress(Exception):
                await self.ws.close(code=1013, message=b"rate limited")
            return

        # A previous failed turn must not leak into this one.
        if self.provider is not None:
            await self._close_provider()

        self.ptt_open = True
        self.turn_error = False
        self.turn_done.clear()
        provider: Any | None = None
        try:
            mood = "content"
            if self.state_store is not None:
                try:
                    state = await self.state_store.get_state()
                    candidate = state.get("mood")
                    if candidate in ("content", "okay", "crying"):
                        mood = candidate
                except Exception as exc:
                    LOG.warning("web state lookup failed type=%s", type(exc).__name__)
            system_prompt = build_system_prompt(mood=mood, language=self.lang)
            provider = self.provider_factory(system_prompt)
            self.provider = provider

            async def on_audio(frame: AudioFrame) -> None:
                if self.provider is not provider:
                    return
                if frame.sample_rate_hz != _OUTPUT_RATE_HZ:
                    LOG.warning("web provider returned unsupported audio rate")
                    return
                if frame.data:
                    await self._send_bytes(frame.data)

            async def on_turn_complete(event: TurnCompleteEvent) -> None:
                if self.provider is not provider:
                    return
                self.turn_done.set()

            async def on_error(error: ProviderError) -> None:
                if self.provider is not provider:
                    return
                self.turn_error = True
                LOG.warning("web provider error type=%s", type(error).__name__)
                await self._send_error()
                self.turn_done.set()

            provider.on_audio(on_audio)
            provider.on_turn_complete(on_turn_complete)
            provider.on_error(on_error)
            await provider.connect()
            await provider.start_turn()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOG.warning("web provider start failed type=%s", type(exc).__name__)
            self.ptt_open = False
            self.turn_error = True
            await self._close_provider()
            await self._send_error()
            self.turn_done.set()

    async def _end_ptt(self) -> None:
        if not self.ptt_open or self.provider is None:
            return
        self.ptt_open = False
        provider = self.provider
        try:
            await provider.end_turn()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOG.warning("web provider end_turn failed type=%s", type(exc).__name__)
            self.turn_error = True
            await self._send_error()
            self.turn_done.set()

        try:
            await asyncio.wait_for(
                self.turn_done.wait(), timeout=_MAX_TURN_WAIT_SECONDS
            )
        except TimeoutError:
            LOG.warning("web turn_complete timeout")

        # Provider audio callbacks have already streamed their PCM by the time
        # the provider reports turn_complete; the terminal marker is last.
        await self._send_json({"type": "turn_complete"})
        await self._close_provider()

    async def _handle_binary(self, data: bytes) -> None:
        if not self.ptt_open or self.provider is None:
            return
        if not data or len(data) % 2:
            return
        try:
            await self.provider.send_audio(AudioFrame(bytes(data), _INPUT_RATE_HZ))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOG.warning("web uplink send failed type=%s", type(exc).__name__)

    async def _send_error(self) -> None:
        await self._send_json(
            {"type": "state", "state": "error", "message": _ERROR_MESSAGE}
        )

    async def _send_json(self, payload: dict[str, Any]) -> bool:
        try:
            async with self._send_lock:
                if self.ws.closed:
                    return False
                await self.ws.send_json(payload)
                return True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOG.info("web control send failed type=%s", type(exc).__name__)
            return False

    async def _send_bytes(self, data: bytes) -> bool:
        try:
            async with self._send_lock:
                if self.ws.closed:
                    return False
                await self.ws.send_bytes(data)
                return True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOG.info("web audio send failed type=%s", type(exc).__name__)
            return False

    async def _close_provider(self) -> None:
        provider, self.provider = self.provider, None
        if provider is None:
            return
        try:
            await provider.close()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOG.info("web provider close type=%s", type(exc).__name__)


async def _handle_web_ws(
    request: web.Request,
    *,
    runtime: _WebRuntime,
    provider_factory: Callable[[str], Any],
    state_store: Any | None = None,
) -> web.WebSocketResponse:
    ip = _request_ip(request)
    admitted = await runtime.acquire_connection(ip)

    if not admitted:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        try:
            await ws.send_json(
                {
                    "type": "state",
                    "state": "busy",
                    "reason": "capacity",
                    "message": "ghost is busy, try again later",
                }
            )
            await ws.close(code=1013, message=b"try again later")
        except Exception as exc:
            LOG.info("web busy close type=%s", type(exc).__name__)
        return ws

    ws = web.WebSocketResponse(max_msg_size=1024 * 1024)
    try:
        await ws.prepare(request)
        session = _WebSession(
            ws=ws,
            ip=ip,
            runtime=runtime,
            provider_factory=provider_factory,
            state_store=state_store,
        )
        await session.run()
    finally:
        await runtime.release_connection(ip)
    return ws


def register_web_routes(
    app: web.Application,
    *,
    provider_factory: Callable[[str], Any] | None = None,
    config: WebConfig | None = None,
    state_store: Any | None = None,
) -> None:
    """Register the browser WebSocket route on an existing aiohttp app.

    ``state_store`` is the shared GhostStateStore; when provided, each PTT
    turn opens Gemini with the ghost's current derived mood.
    """
    runtime = _WebRuntime(config or WebConfig.from_env())
    factory = provider_factory or default_provider_factory

    async def web_ws(request: web.Request) -> web.WebSocketResponse:
        return await _handle_web_ws(
            request,
            runtime=runtime,
            provider_factory=factory,
            state_store=state_store,
        )

    app.router.add_get("/web/ws", web_ws)
