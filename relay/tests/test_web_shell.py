"""
Static smoke tests for the W3 haunted Tamagotchi web shell.

The relay serves the browser twin's files directly from web/, so these tests
mount the same register_web_static() routes as relay.server and check the
DOM contract W1/W2 depend on plus the new face/meter containers. No browser,
Node, Gemini key, or network access is needed.

Run: python -m unittest relay.tests.test_web_shell -v
"""
from __future__ import annotations

import unittest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from relay.server import register_web_static

# W1/W2 ids app.js still requires, plus the W3 face/meter containers.
REQUIRED_IDS = (
    "status",
    "error",
    "language",
    "ptt",
    "pet",
    "ghost",
    "mood",
    "longing-meter",
    "longing-fill",
    "longing-value",
)

ASSETS = ("/style.css", "/app.js", "/pet.js", "/ui.js", "/worklet.js")


class TestWebShell(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = web.Application()
        register_web_static(app)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def get_text(self, path: str) -> str:
        response = await self.client.get(path)
        self.assertEqual(response.status, 200, path)
        return await response.text()

    async def test_index_serves_w1_w2_and_w3_dom_contract(self):
        html = await self.get_text("/")

        for element_id in REQUIRED_IDS:
            self.assertIn(f'id="{element_id}"', html, element_id)

        # The pet store must exist before app.js and the W3 renderer.
        self.assertIn('src="/pet.js"', html)
        self.assertIn('src="/app.js"', html)
        self.assertIn('src="/ui.js"', html)
        self.assertLess(html.index('src="/pet.js"'), html.index('src="/app.js"'))
        self.assertLess(html.index('src="/app.js"'), html.index('src="/ui.js"'))

        self.assertIn('role="meter"', html)
        self.assertIn('aria-valuemin="0"', html)
        self.assertIn('aria-valuemax="100"', html)
        self.assertIn('aria-valuenow="', html)
        self.assertIn('aria-pressed="false"', html)

    async def test_static_assets_are_served(self):
        for path in ASSETS:
            response = await self.client.get(path)
            self.assertEqual(response.status, 200, path)
            body = await response.read()
            self.assertTrue(body, f"{path} is empty")

    async def test_no_external_asset_references(self):
        html = await self.get_text("/")
        css = await self.get_text("/style.css")

        self.assertNotRegex(html, r'<script[^>]+src="https?://')
        self.assertNotRegex(html, r'<link[^>]+href="https?://')
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("url(http", css)
        self.assertNotIn("@import", css)

    async def test_ui_renderer_uses_pet_mood_mechanism(self):
        ui = await self.get_text("/ui.js")

        for token in (
            "ghostPet",
            "onChange",
            "longing()",
            "mood()",
            "aria-valuenow",
            "data-mood",
            "setInterval",
        ):
            self.assertIn(token, ui, token)

    async def test_styles_cover_shell_motion_and_accessibility(self):
        css = await self.get_text("/style.css")

        self.assertIn("prefers-reduced-motion", css)
        self.assertIn(":focus-visible", css)
        self.assertIn("border-radius", css)
        self.assertIn("radial-gradient", css)
        self.assertIn('data-mood="content"', css)
        self.assertIn('data-mood="okay"', css)
        self.assertIn('data-mood="crying"', css)


if __name__ == "__main__":
    unittest.main()