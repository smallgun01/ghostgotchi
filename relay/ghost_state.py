"""
Ghostgotchi ghost state store (in-memory, asyncio-safe).

State:
  - longing: float (0–100)
  - last_fed_at: ISO 8601 UTC timestamp or None

Mood is ALWAYS derived from longing, never stored.

HTTP endpoints (aiohttp):
  GET  /state ??{"longing": 50.0, "last_fed_at": null, "mood": "okay"}
  POST /state ??body: {"longing": 30.5, "last_fed_at": "2026-11-25T10:30:00Z"}

Both require Authorization: Bearer <GHOST_SECRET>.
Rate limit: 20 req / 10 sec per IP.

Environment variables:
  GHOST_SECRET - per-ghost Bearer token (required)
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
    - Cannot be future (allow 簣5s clock skew)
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


def make_state_app(ghost_secret: str) -> web.Application:
    """Create aiohttp app for ghost state API."""
    if not ghost_secret:
        raise RuntimeError("ghost_secret must be set")

    store = GhostStateStore()
    rate_limiter = RateLimiter(max_requests=20, window_seconds=10.0)

    async def _check_auth(request: web.Request) -> bool:
        """Check Bearer token."""
        auth = request.headers.get("Authorization", "")
        return hmac.compare_digest(auth, f"Bearer {ghost_secret}")

    async def _check_rate_limit(request: web.Request) -> bool:
        """Check rate limit for this IP."""
        ip = request.remote or "unknown"
        return await rate_limiter.check(ip)

    async def handle_get_state(request: web.Request) -> web.Response:
        """GET /state ??{"longing": 50.0, "last_fed_at": null, "mood": "okay"}"""
        if not await _check_auth(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        if not await _check_rate_limit(request):
            return web.json_response({"error": "rate limit exceeded"}, status=429)

        state = await store.get_state()
        return web.json_response(state)

    async def handle_post_state(request: web.Request) -> web.Response:
        """POST /state ??body: {"longing": 30.5, "last_fed_at": "2026-11-25T10:30:00Z"}"""
        if not await _check_auth(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        if not await _check_rate_limit(request):
            return web.json_response({"error": "rate limit exceeded"}, status=429)

        try:
            body = await request.json()
        except json.JSONDecodeError:
            return web.json_response({"error": "invalid JSON"}, status=400)

        if not isinstance(body, dict):
            return web.json_response({"error": "body must be an object"}, status=400)

        longing = body.get("longing")
        last_fed_at = body.get("last_fed_at")

        # Validate longing
        if longing is None:
            return web.json_response({"error": "longing is required"}, status=400)
        if not isinstance(longing, (int, float)):
            return web.json_response({"error": "longing must be a number"}, status=400)

        # Validate timestamp BEFORE updating state.
        if last_fed_at is not None:
            if not isinstance(last_fed_at, str):
                return web.json_response({"error": "last_fed_at must be a string"}, status=400)
            try:
                _validate_timestamp(last_fed_at)
            except ValueError as exc:
                return web.json_response({"error": str(exc)}, status=400)

        try:
            await store.set_state(float(longing), last_fed_at)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

        # Return updated state (with derived mood)
        state = await store.get_state()
        return web.json_response(state)

    app = web.Application()
    app.router.add_get("/state", handle_get_state)
    app.router.add_post("/state", handle_post_state)
    return app

