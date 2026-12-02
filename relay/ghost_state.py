"""
Ghostgotchi ghost state store (in-memory, asyncio-safe).

State:
  - longing: float (0–100)
  - last_fed_at: ISO 8601 UTC timestamp or None

Mood is ALWAYS derived from longing, never stored.

HTTP endpoints (aiohttp):
  GET  /state      {"longing": 50.0, "last_fed_at": null, "mood": "okay"}
  POST /state      body: {"longing": 30.5, "last_fed_at": "2026-11-25T10:30:00Z"}

  /state requires Authorization: Bearer <GHOST_SECRET> (gadget).

  GET  /web/state
  POST /web/state  — same JSON as /state, but NO authentication.

  /web/state exists so the browser twin can read/write the one shared ghost.
  This is a deliberate DEMO design: anyone who can reach the relay can change
  the only ghost's state. There is no login, token, or per-user ghost; the
  per-IP rate limit is the ONLY abuse protection. Do not put private data here
  and do not pretend this endpoint is authenticated.

Rate limit: 20 req / 10 sec per IP (separate limiter instances for /state and
/web/state, so browser traffic cannot consume the gadget's quota).

Environment variables:
  GHOST_SECRET - per-ghost Bearer token for /state (required)
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from aiohttp import web

LOG = logging.getLogger("ghostgotchi.relay.ghost_state")


def derive_mood(longing: float) -> str:
    """Derive mood from longing. Never store mood directly."""
    if longing <= 33:
        return "content"
    elif longing <= 66:
        return "okay"
    else:
        return "crying"


class GhostStateStore:
    """In-memory, asyncio-safe ghost state store."""

    def __init__(self):
        self._lock = asyncio.Lock()
        self._longing: float = 50.0
        self._last_fed_at: str | None = None

    async def get_state(self) -> dict[str, Any]:
        """Return current state with derived mood."""
        async with self._lock:
            return {
                "longing": self._longing,
                "last_fed_at": self._last_fed_at,
                "mood": derive_mood(self._longing),
            }

    async def set_state(self, longing: float, last_fed_at: str | None) -> None:
        """Update state. Validates longing bounds (0–100)."""
        if longing < 0 or longing > 100:
            raise ValueError(f"longing must be 0–100, got {longing}")
        async with self._lock:
            self._longing = longing
            self._last_fed_at = last_fed_at


class RateLimiter:
    """Per-IP rate limiter: max 20 requests per 10 seconds."""

    def __init__(self, max_requests: int = 20, window_seconds: float = 10.0):
        self._max_requests = max_requests
        self._window = window_seconds
        self._requests: dict[str, list[float]] = defaultdict(list)
        self._lock = asyncio.Lock()

    async def check(self, ip: str) -> bool:
        """Return True if the request is allowed, False if rate-limited."""
        now = time.monotonic()
        async with self._lock:
            # Clean old entries
            cutoff = now - self._window
            self._requests[ip] = [t for t in self._requests[ip] if t > cutoff]
            # Check limit
            if len(self._requests[ip]) >= self._max_requests:
                return False
            # Record this request
            self._requests[ip].append(now)
            return True


def _validate_timestamp(ts: str) -> None:
    """
    Validate ISO 8601 UTC timestamp.
    - Must end with Z or +00:00
    - Cannot be future (allow 5s clock skew)
    - Cannot be >30 days in the past
    """
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, AttributeError) as exc:
        raise ValueError(f"invalid ISO 8601 timestamp: {exc}")

    if dt.tzinfo is None or dt.tzinfo.utcoffset(None) != timedelta(0):
        raise ValueError("timestamp must be UTC (Z or +00:00)")

    now = datetime.now(timezone.utc)
    skew = timedelta(seconds=5)
    if dt > now + skew:
        raise ValueError("timestamp is in the future")
    if dt < now - timedelta(days=30):
        raise ValueError("timestamp is older than 30 days")


def _parse_state_body(body: Any) -> tuple[float, str | None]:
    """Validate a /state or /web/state POST body; raise ValueError on bad input."""
    if not isinstance(body, dict):
        raise ValueError("body must be an object")

    longing = body.get("longing")
    last_fed_at = body.get("last_fed_at")

    if longing is None:
        raise ValueError("longing is required")
    if not isinstance(longing, (int, float)):
        raise ValueError("longing must be a number")

    # Validate timestamp BEFORE updating state.
    if last_fed_at is not None:
        if not isinstance(last_fed_at, str):
            raise ValueError("last_fed_at must be a string")
        _validate_timestamp(last_fed_at)

    value = float(longing)
    if value < 0 or value > 100:
        raise ValueError(f"longing must be 0–100, got {value}")
    return value, last_fed_at


async def _read_json_body(request: web.Request) -> tuple[Any | None, web.Response | None]:
    try:
        return await request.json(), None
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None, web.json_response({"error": "invalid JSON"}, status=400)


async def _write_state(request: web.Request, store: GhostStateStore) -> web.Response:
    body, error = await _read_json_body(request)
    if error is not None:
        return error
    try:
        longing, last_fed_at = _parse_state_body(body)
        await store.set_state(longing, last_fed_at)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    return web.json_response(await store.get_state())


def _register_device_state_routes(
    app: web.Application,
    *,
    ghost_secret: str,
    store: GhostStateStore,
    rate_limiter: RateLimiter,
) -> None:
    """Gadget-only /state endpoints (Bearer GHOST_SECRET required)."""

    async def _check_auth(request: web.Request) -> bool:
        auth = request.headers.get("Authorization", "")
        return hmac.compare_digest(auth, f"Bearer {ghost_secret}")

    async def _check_rate_limit(request: web.Request) -> bool:
        ip = request.remote or "unknown"
        return await rate_limiter.check(ip)

    async def handle_get_state(request: web.Request) -> web.Response:
        if not await _check_auth(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        if not await _check_rate_limit(request):
            return web.json_response({"error": "rate limit exceeded"}, status=429)
        return web.json_response(await store.get_state())

    async def handle_post_state(request: web.Request) -> web.Response:
        if not await _check_auth(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        if not await _check_rate_limit(request):
            return web.json_response({"error": "rate limit exceeded"}, status=429)
        return await _write_state(request, store)

    app.router.add_get("/state", handle_get_state)
    app.router.add_post("/state", handle_post_state)


def register_web_state_routes(
    app: web.Application,
    store: GhostStateStore,
    rate_limiter: RateLimiter | None = None,
) -> None:
    """Register the browser twin's UNAUTHENTICATED /web/state endpoints.

    DEMO DESIGN: there is exactly one ghost and no user accounts, so this
    endpoint has no authentication. Anyone who can reach the relay can read or
    overwrite its Longing/lastFedAt. A per-IP rate limit (default 20 req/10 s)
    is the only protection; it slows abuse but does not make the endpoint
    trustworthy. Keep this in mind before exposing the relay publicly.

    The store is the same instance used by /state, so the gadget and the
    browser always read/write one ghost.
    """
    limiter = rate_limiter or RateLimiter(max_requests=20, window_seconds=10.0)

    async def _allowed(request: web.Request) -> bool:
        ip = request.remote or "unknown"
        return await limiter.check(ip)

    async def handle_web_get_state(request: web.Request) -> web.Response:
        if not await _allowed(request):
            return web.json_response({"error": "rate limit exceeded"}, status=429)
        return web.json_response(
            await store.get_state(), headers={"Cache-Control": "no-store"}
        )

    async def handle_web_post_state(request: web.Request) -> web.Response:
        if not await _allowed(request):
            return web.json_response({"error": "rate limit exceeded"}, status=429)
        return await _write_state(request, store)

    app.router.add_get("/web/state", handle_web_get_state)
    app.router.add_post("/web/state", handle_web_post_state)


def make_state_app(
    ghost_secret: str,
    *,
    store: GhostStateStore | None = None,
    rate_limiter: RateLimiter | None = None,
    web_rate_limiter: RateLimiter | None = None,
) -> web.Application:
    """Create the aiohttp app for the ghost state APIs.

    /state and /web/state share one GhostStateStore (the single source of
    truth). ``store``/``rate_limiter``/``web_rate_limiter`` are injectable for
    tests; by default each app gets a fresh store and independent limiters.
    """
    if not ghost_secret:
        raise RuntimeError("ghost_secret must be set")

    shared_store = store or GhostStateStore()
    app = web.Application()
    _register_device_state_routes(
        app,
        ghost_secret=ghost_secret,
        store=shared_store,
        rate_limiter=rate_limiter or RateLimiter(max_requests=20, window_seconds=10.0),
    )
    register_web_state_routes(app, shared_store, web_rate_limiter)
    return app