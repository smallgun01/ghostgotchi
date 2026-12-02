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

## Web twin (W1 + W2)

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

### Shared pet state (W2)

The web twin runs the same Longing/Mood machine as the gadget: `web/pet.js`
mirrors `gadget/src/pet.cpp`, and `relay/tests/test_pet_js_parity.py` checks
its constants against `gadget/src/pet_config.h` and re-runs the C++
`vectors.inc` cases.

- The relay's ghost state store is the single source of truth. The browser
  reads/writes it through `GET /web/state` and `POST /web/state`.
- `localStorage["ghostgotchi.pet.v1"]` is only an offline cache holding
  `{storedLonging, lastFedAt, lastSyncAt}`. On page load and every WebSocket
  reconnect, the page GETs the relay copy and reconciles last-write-wins by
  `lastFedAt`; ties go to the relay. If the local copy is newer and postable,
  it is pushed back to the relay.
- Mood is always derived from Longing (`content <= 33`, `okay <= 66`, else
  `crying`), never stored. The page recomputes Longing once a second; the
  mood callback fires only on a real mood change so a future face will not
  flicker.
- A feeding is one conversation measured from PTT start to the last received
  audio / `turn_complete` (or playback end). Under 10 seconds does not count,
  and the idle tail after the ghost finishes is not counted.

**`/web/state` is a demo endpoint with no authentication.** Anyone who can
reach the relay can read or overwrite the one ghost's Longing/lastFedAt. The
per-IP rate limit (20 requests / 10 s) is the only protection; it is not a
login and does not make the endpoint trustworthy. Do not store private data
in the ghost state.

Manual sync check: open the twin in two browsers (or gadget + browser) and
compare the `Longing N · mood` line. Feed the ghost in one (hold PTT for at
least 10 seconds and get a reply); the other shows the same Longing after a
reload or WebSocket reconnect. Console helpers: `ghostPet.snapshot()`,
`await ghostPet.load()`, `ghostPet.longing()`, `ghostPet.mood()`. A feeding
can be simulated with `ghostPet.feeding(startMs, endMs)`.

Node is not required. The Python parity test covers the JS constants and
shared vectors; the browser-only parts (localStorage, fetch, audio timing)
need the manual check above.

## Project layout

```
gadget/          PlatformIO firmware (StickS3, Arduino framework)
  src/           app entry point (main.cpp)
  include/       shared headers; secrets.h.example → copy to secrets.h

web/             browser twin (index.html, app.js, pet.js, worklet.js)
relay/           Python relay: Gemini Live, ghost state store, web endpoints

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
