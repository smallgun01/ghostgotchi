"""
Tests for the browser twin's unauthenticated /web/state endpoints (W2).

The browser cannot hold GHOST_SECRET, so /web/state has no auth. These tests
pin the demo contract: same store as /state, same validation, per-IP rate
limit, and no auth on the web path.

Run: python -m unittest relay.tests.test_web_state -v
"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from relay.ghost_state import GhostStateStore, RateLimiter, make_state_app

SECRET = "test-secret-123"
AUTH = {"Authorization": f"Bearer {SECRET}"}


def _recent_iso(seconds_ago: int = 60) -> str:
    moment = datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)
    return moment.isoformat().replace("+00:00", "Z")


class TestWebState(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.clients: list[TestClient] = []

    async def asyncTearDown(self):
        for client in self.clients:
            await client.close()

    async def make_client(self, **app_kwargs) -> TestClient:
        app = make_state_app(ghost_secret=SECRET, **app_kwargs)
        client = TestClient(TestServer(app))
        await client.start_server()
        self.clients.append(client)
        return client

    async def test_get_web_state_needs_no_secret(self):
        client = await self.make_client()
        resp = await client.get("/web/state")
        self.assertEqual(resp.status, 200)
        self.assertEqual(await resp.json(), {
            "longing": 50.0,
            "last_fed_at": None,
            "mood": "okay",
        })

        # The gadget endpoint on the same app still requires the secret.
        resp = await client.get("/state")
        self.assertEqual(resp.status, 401)

    async def test_post_web_state_updates_and_is_visible_to_state(self):
        client = await self.make_client()
        fed_at = _recent_iso()
        resp = await client.post(
            "/web/state",
            json={"longing": 20.0, "last_fed_at": fed_at},
        )
        self.assertEqual(resp.status, 200)
        body = await resp.json()
        self.assertEqual(body["longing"], 20.0)
        self.assertEqual(body["last_fed_at"], fed_at)
        self.assertEqual(body["mood"], "content")

        # Same store: the authenticated gadget endpoint sees the web write.
        resp = await client.get("/state", headers=AUTH)
        self.assertEqual(resp.status, 200)
        self.assertEqual(await resp.json(), body)

    async def test_invalid_web_posts_return_400_and_leave_state_unchanged(self):
        client = await self.make_client()
        fed_at = _recent_iso()
        resp = await client.post(
            "/web/state",
            json={"longing": 20.0, "last_fed_at": fed_at},
        )
        self.assertEqual(resp.status, 200)

        resp = await client.post(
            "/web/state",
            json={"longing": 150, "last_fed_at": None},
        )
        self.assertEqual(resp.status, 400)
        self.assertIn("error", await resp.json())

        future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        resp = await client.post(
            "/web/state",
            json={"longing": 90.0, "last_fed_at": future},
        )
        self.assertEqual(resp.status, 400)
        self.assertIn("future", (await resp.json())["error"])

        resp = await client.get("/web/state")
        self.assertEqual(await resp.json(), {
            "longing": 20.0,
            "last_fed_at": fed_at,
            "mood": "content",
        })

    async def test_state_and_web_state_share_one_store(self):
        store = GhostStateStore()
        client = await self.make_client(store=store)

        resp = await client.post(
            "/state",
            json={"longing": 80.0, "last_fed_at": None},
            headers=AUTH,
        )
        self.assertEqual(resp.status, 200)
        resp = await client.get("/web/state")
        self.assertEqual((await resp.json())["longing"], 80.0)

        resp = await client.post(
            "/web/state",
            json={"longing": 5.0, "last_fed_at": None},
        )
        self.assertEqual(resp.status, 200)
        resp = await client.get("/state", headers=AUTH)
        body = await resp.json()
        self.assertEqual(body["longing"], 5.0)
        self.assertEqual(body["mood"], "content")

    async def test_web_state_rate_limit(self):
        client = await self.make_client(
            web_rate_limiter=RateLimiter(max_requests=2, window_seconds=10.0)
        )
        for _ in range(2):
            resp = await client.get("/web/state")
            self.assertEqual(resp.status, 200)

        resp = await client.get("/web/state")
        self.assertEqual(resp.status, 429)
        self.assertIn("rate limit", (await resp.json())["error"])


if __name__ == "__main__":
    unittest.main()