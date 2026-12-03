# Tasks — Ghostgotchi

Sizes are the user's hands-on hours with Kiro doing the typing.
Phasing: v1 = the ghost talks (F1–F3 + W1). v2 = it longs for you
(F4–F5 + B1 + W2–W3). Submission: S1–S2. S3 is optional.
Submission deadline: 2026-12-05 06:00 (Taipei time).

- [x] **F1 — New repo + Kiro setup.** Fresh public GitHub repo,
  MIT licence, `/.kiro/` from this pack at the root (NOT in
  .gitignore), gadget project skeleton builds. Kiro warm-up.
  Size S (~1 h). _Requirements: 5.1, 5.2, 5.3_
- [x] **F2 — Port the Gemini Live transport.** Adapt Grok-Amusant's
  `fast_voice/gemini.py` into the Ghostgotchi relay; gadget speaks
  the Kai device protocol (ptt_start / Opus / ptt_end) unchanged;
  relay holds the Gemini session and API key. Push-to-talk round
  trip works end to end on the gadget. Disclose Grok-Amusant reuse
  in the submission.
  Size M (~3–4 h). _Requirements: 1.1, 1.4, 6.2_
- [x] **F3 — Ghost persona prompt.** System prompt per design §2 /
  steering/product.md: FR/ES only, in-character, gentle recasting.
  Tune until it feels like a pet, not a tutor.
  Size S (~1 h incl. tuning). _Requirements: 1.2, 1.3_
- [x] **F4 — Pet state machine.** Longing rises over time, drops on
  conversation; mood thresholds; 10-second minimum for a feeding;
  invariants from design §3. Syncs with the relay state store
  (B1 merged into relay); NVS is the offline cache, not the source
  of truth.
  Size S–M (~2 h). _Requirements: 2.1, 2.2, 2.3, 2.4_
- [x] **F5 — Faces.** Three mood faces + Longing indicator on the
  gadget screen. Pixel art in code, no assets; face changes only on
  confirmed Mood change.
  Size S (~1–2 h). _Requirements: 3.1, 3.2, 3.3_
- [x] **W1 — Web twin shell.** Browser connects to the relay via
  WebSocket (same service as the gadget); mic capture, push-to-talk
  in the browser. Gemini key lives only on the relay — no
  ephemeral-token layer. Per-IP/session rate limit on the relay.
  Size M (~3 h). _Requirements: 4.1, 4.2, 4.3_
- [x] **B1 — Ghost state store (in relay).** Add get/set Longing +
  lastFedAt endpoints to the relay service; per-ghost secret; rate
  limit. No separate cloud deployment — lives in the same relay
  process as F2/W1.
  Size S (~1–2 h). _Requirements: 2.1, 2.4_
- [x] **W2 — Shared pet logic in web.** Same Longing/Mood machine,
  reads/writes the shared relay state (B1); localStorage is only a
  cache. Same persona prompt.
  Size S (~1–2 h). _Requirements: 2.1, 2.2, 2.3, 4.1_
- [x] **W3 — Haunted Tamagotchi UI.** Spooky-cute shell: egg-shaped
  frame, dark room, floating ghost; mood face + Longing meter.
  Size S–M (~2 h). _Requirements: 3.1, 3.2, 4.1_
- [-] **S1 — Devpost texts.** English description, "How I used Kiro"
  write-up (concrete examples: specs, steering, hooks, custom
  agents), Grok-Amusant reuse disclosure. Fluffy drafts, user
  approves. MCP is optional per the official rules.
  Size S–M (~2 h). _Requirements: 6.1, 6.2, 6.3_
- [ ] **S2 — Demo video ≤ 3 min.** Script: ghost cries in French →
  user feeds it a conversation → ghost happy; web twin shown for
  judges. Film, light edit, YouTube upload.
  Size M (~3 h). _Requirements: 6.1, 6.3_
- [ ] **S3 — (Optional) Blog post** for the Bonus Blog Prize +
  a #KiroweenHackathon26 social post. Size S (~1 h).

**Total: 11 core tasks + 1 optional ≈ 20–26 hands-on hours.**
**v1-only cut** (F1–F3 + W1 + S1–S2, pet loop faked by mood prompt):
roughly half that, still submittable if life intervenes.
