# Ghostgotchi

A ghost Tamagotchi that runs on an M5Stack StickS3 (ESP32-S3) and
mirrors to a web twin. One ghost, two bodies — both talk to Gemini Live
for voice conversation (French/Spanish only) and sync pet state through
a tiny cloud store.

## Build the gadget firmware

Requires [PlatformIO Core](https://docs.platformio.org/en/latest/core/installation/index.html) or the PlatformIO IDE extension for VS Code.

```sh
cd gadget
cp include/secrets.h.example include/secrets.h
# Edit secrets.h with your Wi-Fi credentials
pio run -e sticks3           # compile
pio run -e sticks3 -t upload # flash (hold side button ~2 s first)
pio device monitor           # serial monitor
```

## Web twin (W1)

The browser twin is served by the same relay process as the gadget. It uses
plain WebSocket PCM audio (16 kHz mono PCM16LE up, 24 kHz mono PCM16LE down)
and push-to-talk; no Opus, wasm, CDN assets, or ephemeral-token layer.

Run the relay, then open `http://localhost:8766/`:

```sh
GHOST_SECRET=... GEMINI_API_KEY=... python -m relay.server
```

PowerShell:

```powershell
$env:GHOST_SECRET="..."; $env:GEMINI_API_KEY="..."; python -m relay.server
```

The gadget WebSocket stays on port `8765`; the state API and web twin share
port `8766`.

`GEMINI_API_KEY` is read only by the relay and is never sent to the browser.
The browser endpoint does not use `GHOST_SECRET`; it is protected by per-IP
rate limits instead:

| Environment variable | Default | Meaning |
| --- | ---: | --- |
| `WEB_MAX_CONCURRENT_PER_IP` | 1 | Simultaneous browser WebSockets per IP |
| `WEB_MAX_SESSIONS_PER_IP` | 20 | PTT sessions per IP per rate window |
| `WEB_RATE_WINDOW_SECONDS` | 3600 | Session rate-limit window |
| `WEB_MAX_CONCURRENT_GLOBAL` | 4 | Simultaneous browser WebSockets, all IPs |
| `WEB_MAX_SESSION_SECONDS` | 120 | Maximum lifetime of one browser WebSocket |

Browsers require a secure context for microphone capture. `localhost` is
allowed for development; production must sit behind an HTTPS reverse proxy.
The client derives `wss://` from an `https:` page automatically, so no
client-side URL configuration is needed.

## Project layout

```
gadget/          PlatformIO firmware (StickS3, Arduino framework)
  src/           app entry point (main.cpp)
  include/       shared headers; secrets.h.example → copy to secrets.h

.kiro/
  specs/ghostgotchi/   requirements, design, tasks
  steering/
    product.md   ghost persona bible (source of truth for the prompt)
    tech.md      Gemini Live + state-machine constraints
  hooks/
    on-save-build-check.md   Kiro hook: build check on firmware save
```

## Licence

MIT — see `LICENSE`.
