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

from aiohttp import web
from websockets.asyncio.server import serve

from relay.ghost_state import make_state_app
from relay.session import make_handler

logging.basicConfig(level=logging.INFO)
LOG = logging.getLogger("ghostgotchi.relay")


async def main() -> None:
    ghost_secret = os.environ.get("GHOST_SECRET", "")
    if not ghost_secret:
        raise RuntimeError("GHOST_SECRET environment variable must be set")

    host = os.environ.get("RELAY_HOST", "0.0.0.0")
    ws_port = int(os.environ.get("RELAY_PORT", "8765"))
    state_port = int(os.environ.get("STATE_PORT", "8766"))

    # --- aiohttp HTTP state API ---
    state_app = make_state_app(ghost_secret=ghost_secret)
    runner = web.AppRunner(state_app)
    await runner.setup()
    site = web.TCPSite(runner, host, state_port)
    await site.start()
    LOG.info("Ghost state API listening on http://%s:%d/state", host, state_port)

    # --- websockets relay ---
    ws_handler = make_handler(ghost_secret=ghost_secret)

    async with serve(ws_handler, host, ws_port):
        LOG.info("Ghostgotchi relay listening on ws://%s:%d/ws", host, ws_port)
        LOG.info("Both servers ready. Press Ctrl+C to stop.")
        # Keep both servers running until cancelled
        await asyncio.get_event_loop().create_future()


if __name__ == "__main__":
    asyncio.run(main())
