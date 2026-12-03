# Ghostgotchi

**Tagline:** A Tamagotchi that died in 1997, still haunting our electronics — and the only way to feed it is to speak French or Spanish to it.

## Inspiration

Ghostgotchi starts from a simple what-if: the Tamagotchi you forgot in a drawer did not disappear, it died and came back as a ghost. It has lived inside radios, phones, and finally an M5Stack StickS3 ever since. It is sweet, a little clingy, and extremely dramatic when neglected.

It is also a language-practice pet, not a tutor. There is no lesson and no score screen. You feed it by having a short spoken conversation in French or Spanish. Ignore it, and its one stat, Longing, climbs until it cries. The same ghost can live in the desk gadget and in a browser tab: one ghost, two bodies.

## What it does

On the web twin, press and hold talk, speak, and the ghost answers by voice; the gadget shows the same pet face and Longing today, with its voice link in progress. It understands French and Spanish (and can understand Chinese input), but it only ever replies in the session language. When a sentence comes out wrong, it recasts the correct version inside the conversation — “Ah, tu veux dire…” — instead of stopping to teach grammar.

The gadget has three deliberately crude-cute pixel faces, Content, Okay, and Crying, plus a Longing bar. The web twin mirrors the same pet in a haunted egg-shaped shell, with browser push-to-talk over the microphone.

Both bodies talk to one Python relay. It owns the Gemini Live session and API key, translates the gadget's Kai protocol (`ptt_start`, Opus frames, `ptt_end`) and the browser's PCM WebSocket stream, and stores the one shared Longing + `lastFedAt` pair. Longing rises with time and falls with real conversation; under 10 seconds is not a feeding. Mood is always derived, never stored. NVS and `localStorage` are offline caches only, reconciled to the relay on reconnect, last-write-wins by `lastFedAt`.

## How we built it

This is a Frankenstein project in the literal sense: a 1997 virtual pet, a modern ESP32-S3 board, a relay adapted from a voice project, and a browser twin stitched into one creature.

The gadget side is PlatformIO/Arduino on an M5StickS3 (ESP32-S3, 8 MB flash, 8 MB PSRAM), with M5Unified/M5GFX for the screen. The pet logic is plain C++ with no Arduino dependency, so it can be host-tested, and faces are drawn in code with no image assets. The Kai audio transport dependencies (WebSockets, ArduinoJson, a pinned fixed-point `codec-opus`) are in `platformio.ini`; wiring them into the firmware is the remaining gadget task.

The relay is Python 3.13. One process serves the gadget WebSocket on 8765, the state API and web twin on 8766, the Gemini Live provider, and the ghost state store. The browser client is vanilla JavaScript: an AudioWorklet captures 16 kHz PCM and plays back 24 kHz PCM, with no framework, CDN, wasm Opus, or build step. Per-IP/global concurrency limits and a per-IP session rate limit protect the relay; failures surface as “ghost is asleep,” not a stack trace.

The same pet formula exists in three places — C++ on the gadget, JavaScript in the browser, and Python in the relay — with the constants kept in `gadget/src/pet_config.h` and `web/pet.js` and checked against each other by tests.

## How we used Kiro

### Specs

The project lives in `.kiro/specs/ghostgotchi/` as `requirements.md`, `design.md`, and `tasks.md`, with twelve tasks (F1–F5, B1, W1–W3, S1–S3) and an execution history in `tasks.meta.json`. These are living documents. When F2, “port the Gemini Live transport,” proved too big for one honest pass, we split it: relay transport landed first (commit `c37677e`), and gadget-side transport stayed separate instead of being marked done by association. The 2026-11-25 relay decision rewrote `design.md` and updated `tasks.md` for F2, F4, W1, B1, and S1. A follow-up changed Requirement 4.2 from “mint ephemeral Gemini tokens” to “hold the Gemini Live session and API key on the relay,” so the criteria matched the implementation.

### Steering

`.kiro/steering/product.md` is the persona bible. `relay/prompt.py` derives the Gemini Live prompt from it: three moods × two languages, six openings, and nine prompt tests covering combinations, forbidden assistant-style wording, and prompt size. `.kiro/steering/tech.md` records Toolchain and Architecture as hard constraints — PlatformIO, never ESP-IDF; relay-held Gemini sessions, no ephemeral-token layer — so later sessions do not re-open settled decisions. It also defines the Longing/Mood invariants. Those are not just prose: C++ and JavaScript are checked against `pet_config.h`, `ghost_state.py`, and shared `vectors.inc` cases by parity tests.

### Hooks

`ghostgotchi-on-save-build` is a real v2 hook in `.kiro/hooks/ghostgotchi-on-save-build.json`. When Kiro saves a firmware source (`gadget/src/**/*.cpp`, `gadget/src/**/*.h`, `gadget/include/**/*.h`), it runs `.kiro/hooks/build.ps1`, which calls PlatformIO (`pio run -e sticks3 -d gadget`) and reports the tail of the build plus `BUILD PASS` or `BUILD FAIL` in the chat. It never commits. Verified on 2026-12-03: a Kiro `str_replace` edit to `gadget/src/face.cpp` triggered a build that finished `[SUCCESS]` in 45.6 seconds. In this Kiro version the file-save trigger fires on Kiro/agent file writes; manual editor saves are not observed.

### Custom agents

Most implementation ran through Kiro's spec task execution subagent rather than one long chat. The orchestrator read `tasks.md`, marked a task `in_progress`, and dispatched the subagent with the exact task ID and spec path; the subagent implemented, tested, and committed, then the task was marked complete. That loop built F2's relay, B1, W1-W3, and the pet work, with the task metadata acting as the handoff between sessions. Kiro's pre-task hook also blocked a premature dispatch until the status update succeeded, which kept the DAG honest. We did not need MCP for this project; the value came from specs, steering, and delegated task execution. The official rules list MCP as an example, not a requirement.

## Built with

PlatformIO, pioarduino 55.03.312-1, ESP32-S3 (M5StickS3), Arduino framework, M5Unified, M5GFX, WebSockets, ArduinoJson, codec-opus (fixed-point), Python 3.13, aiohttp, websockets, google-genai, Gemini Live, vanilla JavaScript, Web Audio API, AudioWorklet.

## Challenges

**One ghost, two bodies.** A browser feeding has to be the same feeding on the gadget, with no mood drift. We kept one formula and constant file, then made the web and relay tests parse those constants and re-run the same 18 shared vectors as the C++ tests. Mood thresholds are checked at integer, fractional, and boundary values; the JS suite also sweeps 1,001 Longing values against the relay's `derive_mood`.

**No key in the client.** The browser never receives a Gemini key or a ghost-state admin secret. The relay owns the Live session; the browser endpoint has per-IP/global limits, and the unauthenticated demo state endpoint is documented as exactly that — a demo trade-off, not a login system.

**Persona drift.** A voice pet becomes a tutor very easily. Keeping the persona bible as the source of truth, generating the prompt from it, and testing all six mood/language variants makes the character a build artifact instead of a vibe.

## Accomplishments

- 68 Python/relay tests, all passing in the offline suite (including 9 prompt tests).
- 17 native C++ Unity tests for the pet logic; the F4 commit records them passing with a `zig c++` host build.
- 66 JS/C++ constant-and-vector parity checks, plus the 1,001-point mood-threshold sweep.
- F1, F3, F4, F5, B1, W1, W2, and W3 implemented, plus the relay side of F2: Gemini Live session service, Kai/Opus framing, web twin, shared state store, pixel faces, and haunted browser shell.
- A documented failure mode: relay/session errors surface as a sad “ghost is asleep” state in the web twin, not a stack trace.

## What we learned

Writing the invariants down before the UI saved us. “Mood is derived, never stored” and “under 10 seconds is not a feeding” are easy to violate in three languages at once, so the useful artifact turned out to be the shared vectors, not the formula. We also learned that a spec is most valuable when it changes: the ephemeral-token requirement was wrong for this project, and updating it made the key-handling story simpler for both clients.

## What's next

Finish the gadget voice transport end to end (PTT → relay → Gemini → spoken reply on the StickS3), verify a real Gemini Live session with a relay-side key, put the web twin behind a public HTTPS reverse proxy, tune persona and Longing constants with real conversations, create the on-save build hook and record the ≤3-minute demo video. The web twin remains the judge-testable path if the firmware integration runs out of time.

## Pre-existing code disclosure

The relay's `fast_voice/contracts.py`, `fast_voice/gemini.py`, and `device_opus.py` are adapted from the entrant's own pre-hackathon Grok-Amusant project (https://github.com/smallgun01/Grok-Amusant). `device_opus.py` also incorporates Opus framing from Kai v0.12.0 (https://github.com/zbruceli/kai). The gadget's remaining audio transport is being integrated from Kai v0.12.0's `audio` and `voice_codec` modules; it is not yet wired into this firmware. These are the entrant's own pre-hackathon work or upstream MIT-licensed code; see `third_party/NOTICE.md`. The earlier plan named `poc/gemini-live-transport-p1a`; the lineage that actually landed is Grok-Amusant/Kai above. All new Ghostgotchi code, specs, and submission materials were created during the hackathon.

---

## 12. Current build status / submission checklist — INTERNAL, DELETE BEFORE SUBMISSION

**Verified in the repository or in this session**

- [x] `python -m unittest discover -s relay/tests -t .` → 68 tests, OK (offline; provider fakes, no real Gemini call).
- [x] `relay/tests/test_prompt.py` contains 9 tests; `test_pet_js_parity.py` has 6 test methods. The “66” figure counts its 66 constant/vector assertions: 30 constant checks + 2 vector-presence + 10 effective-vector + 24 feed-vector. The separate API-surface checks (9) and the 1,001-point mood sweep are not included in 66.
- [x] `gadget/test/test_pet/test_pet.cpp` contains 17 `RUN_TEST` cases. The F4 commit records them passing with `zig c++`; a native run in this session could not build because `gcc`/`g++` are not on PATH.
- [x] F1 commit records `pio run -e sticks3` success; F4/F5 contain the pet machine and face implementation.
- [x] Relay-side F2 commit `c37677e` contains the Gemini Live session service and Kai/Opus framing.
- [x] Web twin code and tests exist for W1/W2/W3; rate limits and no-key design are covered by tests.

**Not verified / still to do**

- [ ] Gadget voice transport end to end. F2 is relay-side only; `gadget/src` does not yet contain the Kai `audio`/`voice_codec` integration or a working speak → relay → Gemini → spoken-reply path. Do not claim it does.
- [ ] No real Gemini API key has been exercised, and no hardware-in-the-loop run has been recorded. Python tests use fakes.
- [ ] No public HTTPS deployment exists yet; the README describes local ports 8765/8766 and the HTTPS requirement only.
- [x] Hook: created `.kiro/hooks/ghostgotchi-on-save-build.json` + `build.ps1`; verified 2026-12-03 with a Kiro `str_replace` edit to `gadget/src/face.cpp` (build SUCCESS, 45.6 s). File-save trigger fires on Kiro/agent writes in this Kiro version; manual editor saves are not observed.
- [x] MCP is optional in the official rules (an example, not a requirement); the write-up uses the real custom-agent/subagent workflow instead.
- [ ] Demo video (≤3 min, public YouTube, English narration or subtitles), final Devpost review, and submission by 2026-12-03.
- [ ] Delete this entire section 12 before pasting into Devpost.
