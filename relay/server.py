"""
Run: python -m relay.server
Required env: GHOST_SECRET, GEMINI_API_KEY
Optional env: GEMINI_MODEL, RELAY_HOST (default 0.0.0.0),
              RELAY_PORT (default 8765), STATE_PORT (default 8766)
"""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

from aiohttp import web
from websockets.asyncio.server import serve

from relay.ghost_state import GhostStateStore, make_state_app
from relay.session import make_handler
from relay.web import register_web_routes

logging.basicConfig(level=logging.INFO)
LOG = logging.getLogger("ghostgotchi.relay")

WEB_ROOT = Path(__file__).resolve().parent.parent / "web"


def register_web_static(app: web.Application) -> None:
    """Serve the web twin's static assets from the repository web/ folder."""

    def file_handler(filename: str):
        async def serve_file(request: web.Request) -> web.FileResponse:
            return web.FileResponse(WEB_ROOT / filename)

        return serve_file

    app.router.add_get("/", file_handler("index.html"))
    app.router.add_get("/index.html", file_handler("index.html"))
    app.router.add_get("/app.js", file_handler("app.js"))
    app.router.add_get("/pet.js", file_handler("pet.js"))
    app.router.add_get("/ui.js", file_handler("ui.js"))
    app.router.add_get("/worklet.js", file_handler("worklet.js"))
    app.router.add_get("/style.css", file_handler("style.css"))


async def main() -> None:
    ghost_secret = os.environ.get("GHOST_SECRET", "")
    if not ghost_secret:
        raise RuntimeError("GHOST_SECRET environment variable must be set")

    host = os.environ.get("RELAY_HOST", "0.0.0.0")
    ws_port = int(os.environ.get("RELAY_PORT", "8765"))
    state_port = int(os.environ.get("STATE_PORT", "8766"))

    # --- aiohttp HTTP state API + browser web twin ---
    # make_state_app mounts /state and the browser's unauthenticated
    # /web/state on this same 8766 app, sharing one GhostStateStore.
    # The web WebSocket gets the same store so each PTT turn uses the
    # ghost's current derived mood in the Gemini system prompt.
    shared_store = GhostStateStore()
    state_app = make_state_app(ghost_secret=ghost_secret, store=shared_store)
    register_web_static(state_app)
    register_web_routes(state_app, state_store=shared_store)
    runner = web.AppRunner(state_app)
    await runner.setup()
    site = web.TCPSite(runner, host, state_port)
    await site.start()
    LOG.info(
        "Ghost state API listening on http://%s:%d/state and /web/state", host, state_port
    )

    # --- websockets relay ---
    ws_handler = make_handler(ghost_secret=ghost_secret)

    async with serve(ws_handler, host, ws_port):
        LOG.info("Ghostgotchi relay listening on ws://%s:%d/ws", host, ws_port)
        LOG.info("Both servers ready. Press Ctrl+C to stop.")
        # Keep both servers running until cancelled
        await asyncio.get_event_loop().create_future()


if __name__ == "__main__":
    asyncio.run(main())
