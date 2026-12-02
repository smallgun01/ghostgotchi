"""
Gemini Live provider construction for the Ghostgotchi relay.

Keeping provider/env wiring here lets both the gadget WebSocket endpoint and
the browser web twin share the exact same production configuration.
"""
from __future__ import annotations

import os

from relay.fast_voice import GeminiLiveProvider


def get_required_env(name: str) -> str:
    """Return a required environment variable without ever logging its value."""
    value = os.environ.get(name, "")
    if not value:
        raise RuntimeError(f"{name} environment variable must be set")
    return value


def default_provider_factory(system_prompt: str) -> GeminiLiveProvider:
    """Build the production Gemini Live provider for one PTT session."""
    try:
        import google.genai as genai
        from google.genai import types as genai_types
    except ImportError:
        raise RuntimeError("google-genai is required; pip install google-genai")

    # The API key is read only here, on the relay. It is never sent to a client.
    api_key = get_required_env("GEMINI_API_KEY")
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash-live-001")
    client = genai.Client(api_key=api_key)
    config = genai_types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=system_prompt,
        speech_config=genai_types.SpeechConfig(
            voice_config=genai_types.VoiceConfig(
                prebuilt_voice_config=genai_types.PrebuiltVoiceConfig(voice_name="Charon")
            )
        ),
    )
    return GeminiLiveProvider(
        client=client,
        model=model,
        config=config,
        sdk_types=genai_types,
    )
