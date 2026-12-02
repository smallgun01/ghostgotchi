"""
Tests for relay/ghost_state.py

Run: python -m unittest relay.tests.test_ghost_state -v
"""
from __future__ import annotations

import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, unittest_run_loop

from relay.ghost_state import GhostStateStore, RateLimiter, derive_mood, make_state_app


class TestDeriveMood(unittest.TestCase):
    """Unit tests for derive_mood function."""

    def test_content_at_zero(self):
        self.assertEqual(derive_mood(0), "content")

    def test_content_at_33(self):
        self.assertEqual(derive_mood(33), "content")

    def test_okay_at_34(self):
        self.assertEqual(derive_mood(34), "okay")

    def test_okay_at_66(self):
        self.assertEqual(derive_mood(66), "okay")

    def test_crying_at_67(self):
        self.assertEqual(derive_mood(67), "crying")

    def test_crying_at_100(self):
        self.assertEqual(derive_mood(100), "crying")


class TestGhostStateStore(unittest.IsolatedAsyncioTestCase):
    """Unit tests for GhostStateStore."""

    async def test_initial_state(self):
        store = GhostStateStore()
        state = await store.get_state()
        self.assertEqual(state["longing"], 50.0)
        self.assertIsNone(state["last_fed_at"])
        self.assertEqual(state["mood"], "okay")

    async def test_set_and_get(self):
        store = GhostStateStore()
        await store.set_state(20.0, "2026-11-25T10:30:00Z")
        state = await store.get_state()
        self.assertEqual(state["longing"], 20.0)
        self.assertEqual(state["last_fed_at"], "2026-11-25T10:30:00Z")
        self.assertEqual(state["mood"], "content")

    async def test_set_longing_below_zero(self):
        store = GhostStateStore()
        with self.assertRaises(ValueError) as ctx:
            await store.set_state(-1, None)
        self.assertIn("0–100", str(ctx.exception))

    async def test_set_longing_above_100(self):
        store = GhostStateStore()
        with self.assertRaises(ValueError) as ctx:
            await store.set_state(150, None)
        self.assertIn("0–100", str(ctx.exception))


class TestRateLimiter(unittest.IsolatedAsyncioTestCase):
    """Unit tests for RateLimiter."""

    async def test_allows_requests_under_limit(self):
        limiter = RateLimiter(max_requests=5, window_seconds=10.0)
        for _ in range(5):
            allowed = await limiter.check("192.168.1.1")
            self.assertTrue(allowed)

    async def test_blocks_requests_over_limit(self):
        limiter = RateLimiter(max_requests=3, window_seconds=10.0)
        for _ in range(3):
            await limiter.check("192.168.1.1")
        # 4th request should be blocked
        allowed = await limiter.check("192.168.1.1")
        self.assertFalse(allowed)

    async def test_different_ips_independent(self):
        limiter = RateLimiter(max_requests=2, window_seconds=10.0)
        await limiter.check("192.168.1.1")
        await limiter.check("192.168.1.1")
        # IP 1 is now at limit
        allowed = await limiter.check("192.168.1.1")
        self.assertFalse(allowed)
        # IP 2 should still be allowed
        allowed = await limiter.check("192.168.1.2")
        self.assertTrue(allowed)


class TestGhostStateAPI(AioHTTPTestCase):
    """Integration tests for ghost state HTTP API."""

    async def get_application(self) -> web.Application:
        return make_state_app(ghost_secret="test-secret-123")

    @unittest_run_loop
    async def test_get_initial_state(self):
        """Test 1: GET initial state → longing=50, mood=okay"""
        resp = await self.client.get(
            "/state",
            headers={"Authorization": "Bearer test-secret-123"}
        )
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data["longing"], 50.0)
        self.assertIsNone(data["last_fed_at"])
        self.assertEqual(data["mood"], "okay")

    @unittest_run_loop
    async def test_post_longing_20_content_mood(self):
        """Test 2: POST longing=20 → mood=content"""
        resp = await self.client.post(
            "/state",
            json={"longing": 20.0, "last_fed_at": "2026-11-25T10:30:00Z"},
            headers={"Authorization": "Bearer test-secret-123"}
        )
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data["longing"], 20.0)
        self.assertEqual(data["mood"], "content")

    @unittest_run_loop
    async def test_post_longing_80_crying_mood(self):
        """Test 3: POST longing=80 → mood=crying"""
        resp = await self.client.post(
            "/state",
            json={"longing": 80.0, "last_fed_at": None},
            headers={"Authorization": "Bearer test-secret-123"}
        )
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data["longing"], 80.0)
        self.assertEqual(data["mood"], "crying")

    @unittest_run_loop
    async def test_post_longing_above_100(self):
        """Test 4: POST longing=150 → 400"""
        resp = await self.client.post(
            "/state",
            json={"longing": 150, "last_fed_at": None},
            headers={"Authorization": "Bearer test-secret-123"}
        )
        self.assertEqual(resp.status, 400)
        data = await resp.json()
        self.assertIn("error", data)

    @unittest_run_loop
    async def test_post_longing_below_zero(self):
        """Test 5: POST longing=-1 → 400"""
        resp = await self.client.post(
            "/state",
            json={"longing": -1, "last_fed_at": None},
            headers={"Authorization": "Bearer test-secret-123"}
        )
        self.assertEqual(resp.status, 400)
        data = await resp.json()
        self.assertIn("error", data)

    @unittest_run_loop
    async def test_get_no_auth(self):
        """Test 6: GET no token → 401"""
        resp = await self.client.get("/state")
        self.assertEqual(resp.status, 401)

    @unittest_run_loop
    async def test_post_wrong_token(self):
        """Test 7: POST wrong token → 401"""
        resp = await self.client.post(
            "/state",
            json={"longing": 50, "last_fed_at": None},
            headers={"Authorization": "Bearer wrong-token"}
        )
        self.assertEqual(resp.status, 401)

    @unittest_run_loop
    async def test_post_future_timestamp(self):
        """Test 8: POST future timestamp → 400"""
        future = datetime.now(timezone.utc) + timedelta(hours=1)
        future_ts = future.isoformat().replace("+00:00", "Z")
        resp = await self.client.post(
            "/state",
            json={"longing": 50, "last_fed_at": future_ts},
            headers={"Authorization": "Bearer test-secret-123"}
        )
        self.assertEqual(resp.status, 400)
        data = await resp.json()
        self.assertIn("future", data["error"])

    @unittest_run_loop
    async def test_post_ignores_mood_field(self):
        """Test 9: POST body with mood field → ignored (mood derived from longing)"""
        resp = await self.client.post(
            "/state",
            json={"longing": 20, "last_fed_at": None, "mood": "crying"},
            headers={"Authorization": "Bearer test-secret-123"}
        )
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        # Mood should be "content" (derived from longing=20), not "crying"
        self.assertEqual(data["mood"], "content")

    @unittest_run_loop
    async def test_failed_post_does_not_change_state(self):
        """Test 11: A POST with an invalid timestamp must not update the stored state"""
        # First, set a known good state
        await self.client.post(
            "/state",
            json={"longing": 10.0, "last_fed_at": "2026-11-25T10:30:00Z"},
            headers={"Authorization": "Bearer test-secret-123"}
        )
        # Now send an invalid future timestamp
        future = datetime.now(timezone.utc) + timedelta(hours=1)
        future_ts = future.isoformat().replace("+00:00", "Z")
        resp = await self.client.post(
            "/state",
            json={"longing": 90.0, "last_fed_at": future_ts},
            headers={"Authorization": "Bearer test-secret-123"}
        )
        self.assertEqual(resp.status, 400)
        # State must be unchanged
        resp = await self.client.get(
            "/state",
            headers={"Authorization": "Bearer test-secret-123"}
        )
        data = await resp.json()
        self.assertEqual(data["longing"], 10.0)
        self.assertEqual(data["mood"], "content")

    @unittest_run_loop
    async def test_rate_limit_25_requests(self):
        """Test 10: Hit rate limit at 21st request → 429"""
        # First 20 requests should succeed
        for i in range(20):
            resp = await self.client.get(
                "/state",
                headers={"Authorization": "Bearer test-secret-123"}
            )
            self.assertEqual(resp.status, 200, f"Request {i+1} should succeed")

        # 21st request should be rate-limited
        resp = await self.client.get(
            "/state",
            headers={"Authorization": "Bearer test-secret-123"}
        )
        self.assertEqual(resp.status, 429)
        data = await resp.json()
        self.assertIn("rate limit", data["error"])


if __name__ == "__main__":
    unittest.main()
