"""
Integration tests for the W1 browser WebSocket endpoint.

All tests use a fake provider; no Gemini API key or network call is needed.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import unittest

from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer

from relay.fast_voice import AudioFrame, TurnCompleteEvent
from relay.web import WebConfig, register_web_routes


async def _maybe_await(value):
    if inspect.isawaitable(value):
        await value


class FakeProvider:
    """Emits one 10 ms 24 kHz PCM chunk and turn_complete on start_turn."""

    instances: list["FakeProvider"] = []

    def __init__(self, system_prompt: str):
        self.system_prompt = system_prompt
        self.frames: list[AudioFrame] = []
        self.closed = False
        self._on_audio = None
        self._on_turn_complete = None
        self._on_error = None
        type(self).instances.append(self)

    def on_audio(self, callback):
        self._on_audio = callback

    def on_turn_complete(self, callback):
        self._on_turn_complete = callback

    def on_error(self, callback):
        self._on_error = callback

    async def connect(self):
        pass

    async def close(self):
        self.closed = True

    async def send_audio(self, frame: AudioFrame):
        self.frames.append(frame)

    async def start_turn(self):
        if self._on_audio:
            # 24 kHz * 10 ms * 2 bytes/sample = 480 bytes.
            pcm = b"\x01\x00" * 240
            await _maybe_await(self._on_audio(AudioFrame(pcm, 24_000)))
        if self._on_turn_complete:
            await _maybe_await(
                self._on_turn_complete(TurnCompleteEvent(cancelled=False))
            )

    async def end_turn(self):
        pass


class FailingConnectProvider(FakeProvider):
    async def connect(self):
        raise RuntimeError("simulated provider connection failure")


def _default_config(**overrides) -> WebConfig:
    values = {
        "max_concurrent_per_ip": 2,
        "max_sessions_per_ip": 20,
        "rate_window_seconds": 3600.0,
        "max_concurrent_global": 4,
        "max_session_seconds": 30.0,
    }
    values.update(overrides)
    return WebConfig(**values)


class TestWebTwin(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        FakeProvider.instances = []
        self.clients: list[TestClient] = []

    async def asyncTearDown(self):
        for client in self.clients:
            await client.close()

    async def make_client(
        self,
        *,
        config: WebConfig | None = None,
        provider_factory=None,
        state_store=None,
    ):
        app = web.Application()
        register_web_routes(
            app,
            provider_factory=provider_factory or (lambda prompt: FakeProvider(prompt)),
            config=config or _default_config(),
            state_store=state_store,
        )
        client = TestClient(TestServer(app))
        await client.start_server()
        self.clients.append(client)
        return client

    async def recv_json(self, ws, timeout: float = 2.0) -> dict:
        message = await asyncio.wait_for(ws.receive(), timeout=timeout)
        self.assertEqual(message.type, WSMsgType.TEXT, f"expected JSON, got {message.type}")
        return json.loads(message.data)

    async def collect_turn(self, ws, timeout: float = 2.0) -> tuple[list[dict], bytes]:
        controls: list[dict] = []
        audio = bytearray()
        while True:
            message = await asyncio.wait_for(ws.receive(), timeout=timeout)
            if message.type == WSMsgType.BINARY:
                audio.extend(message.data)
            elif message.type == WSMsgType.TEXT:
                control = json.loads(message.data)
                controls.append(control)
                if control.get("type") == "turn_complete":
                    return controls, bytes(audio)
            else:
                self.fail(f"unexpected WebSocket message while awaiting turn: {message.type}")

    async def test_ready_without_ghost_secret(self):
        client = await self.make_client()
        ws = await client.ws_connect("/web/ws")

        ready = await self.recv_json(ws)

        self.assertEqual(ready, {"type": "ready"})
        await ws.close()

    async def test_spanish_ptt_roundtrip_and_prompt(self):
        client = await self.make_client()
        ws = await client.ws_connect("/web/ws")
        self.assertEqual(await self.recv_json(ws), {"type": "ready"})

        await ws.send_json({"type": "hello", "lang": "es"})
        await ws.send_json({"type": "ptt_start"})
        uplink = b"\x10\x00" * 160
        await ws.send_bytes(uplink)
        await ws.send_json({"type": "ptt_end"})
        controls, audio = await self.collect_turn(ws)

        self.assertTrue(any(c.get("type") == "turn_complete" for c in controls))
        self.assertTrue(audio, "browser should receive 24 kHz PCM audio")
        self.assertEqual(len(audio) % 2, 0)

        provider = FakeProvider.instances[-1]
        self.assertEqual([frame.data for frame in provider.frames], [uplink])
        self.assertTrue(all(frame.sample_rate_hz == 16_000 for frame in provider.frames))
        self.assertIn("¡Estás aquí! Soñé contigo todo el día.", provider.system_prompt)
        await ws.close()

    async def test_ptt_prompt_uses_current_store_mood(self):
        from relay.ghost_state import GhostStateStore

        store = GhostStateStore()
        await store.set_state(85.0, "2026-12-03T00:00:00Z")  # crying
        client = await self.make_client(state_store=store)
        ws = await client.ws_connect("/web/ws")
        self.assertEqual(await self.recv_json(ws), {"type": "ready"})
        await ws.send_json({"type": "hello", "lang": "fr"})
        await ws.send_json({"type": "ptt_start"})
        await ws.send_json({"type": "ptt_end"})
        await self.collect_turn(ws)
        provider = FakeProvider.instances[-1]
        self.assertIn(
            "Tu m'as abandonn\u00e9\u2026 j'ai pleur\u00e9 toute la nuit !",
            provider.system_prompt,
        )
        await ws.close()

        # A fresh store defaults to Longing 50 -> Okay.
        okay_client = await self.make_client(state_store=GhostStateStore())
        ws = await okay_client.ws_connect("/web/ws")
        self.assertEqual(await self.recv_json(ws), {"type": "ready"})
        await ws.send_json({"type": "hello", "lang": "fr"})
        await ws.send_json({"type": "ptt_start"})
        await ws.send_json({"type": "ptt_end"})
        await self.collect_turn(ws)
        provider = FakeProvider.instances[-1]
        self.assertIn("\u00c7a fait longtemps\u2026 tu m'as manqu\u00e9, tu sais ?", provider.system_prompt)
        await ws.close()

    async def test_odd_length_binary_is_ignored(self):
        client = await self.make_client()
        ws = await client.ws_connect("/web/ws")
        self.assertEqual(await self.recv_json(ws), {"type": "ready"})

        await ws.send_json({"type": "ptt_start"})
        await ws.send_bytes(b"\x00\x01\x02")  # odd: ignored
        await ws.send_bytes(b"\x00\x01")      # even: forwarded
        await ws.send_json({"type": "ptt_end"})
        await self.collect_turn(ws)

        provider = FakeProvider.instances[-1]
        self.assertEqual([frame.data for frame in provider.frames], [b"\x00\x01"])
        await ws.close()

    async def test_per_ip_concurrent_connection_limit(self):
        client = await self.make_client(
            config=_default_config(max_concurrent_per_ip=1)
        )
        first = await client.ws_connect("/web/ws")
        self.assertEqual(await self.recv_json(first), {"type": "ready"})

        second = await client.ws_connect("/web/ws")
        message = await asyncio.wait_for(second.receive(), timeout=2.0)

        if message.type == WSMsgType.TEXT:
            control = json.loads(message.data)
            self.assertEqual(control.get("state"), "busy")
            self.assertEqual(control.get("reason"), "capacity")
            close_message = await asyncio.wait_for(second.receive(), timeout=2.0)
            self.assertIn(
                close_message.type,
                (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED),
            )
            self.assertEqual(second.close_code, 1013)
        else:
            self.assertIn(message.type, (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED))
            self.assertEqual(second.close_code, 1013)

        await second.close()
        await first.close()

    async def test_per_ip_session_rate_limit(self):
        client = await self.make_client(
            config=_default_config(max_sessions_per_ip=2)
        )
        ws = await client.ws_connect("/web/ws")
        self.assertEqual(await self.recv_json(ws), {"type": "ready"})

        for _ in range(2):
            await ws.send_json({"type": "hello", "lang": "fr"})
            await ws.send_json({"type": "ptt_start"})
            await ws.send_json({"type": "ptt_end"})
            await self.collect_turn(ws)

        await ws.send_json({"type": "ptt_start"})
        message = await asyncio.wait_for(ws.receive(), timeout=2.0)
        self.assertEqual(message.type, WSMsgType.TEXT)
        control = json.loads(message.data)
        self.assertEqual(control.get("state"), "busy")
        self.assertEqual(control.get("reason"), "rate_limited")
        self.assertEqual(len(FakeProvider.instances), 2)
        await ws.close()

    async def test_provider_connect_failure_sends_error(self):
        client = await self.make_client(
            provider_factory=lambda prompt: FailingConnectProvider(prompt)
        )
        ws = await client.ws_connect("/web/ws")
        self.assertEqual(await self.recv_json(ws), {"type": "ready"})

        await ws.send_json({"type": "ptt_start"})
        error = await self.recv_json(ws)

        self.assertEqual(error.get("type"), "state")
        self.assertEqual(error.get("state"), "error")
        self.assertEqual(error.get("message"), "ghost is asleep")
        await ws.close()


if __name__ == "__main__":
    unittest.main()
