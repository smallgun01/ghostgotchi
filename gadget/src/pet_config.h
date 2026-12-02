// Ghostgotchi pet tuning constants (F4).
//
// Single place for every number the pet state machine uses. The UI must NOT
// hard-code mood thresholds; it asks pet::moodFor() / MoodTracker.
// All values are F4 tuning values: change them here only, then run the host
// tests and relay/tests/test_pet_parity.py (which parses this file).
//
// Keep the `constexpr <type> kName = <number>;` one-per-line format: the parity
// test reads it with a regex.
#pragma once

#include <stdint.h>

namespace pet {

// --- Longing dynamics -------------------------------------------------------
// Longing rises with wall-clock time since the last feeding. ~4.2/hour means
// roughly 24 h from 0 to maxed, so a daily visit keeps the ghost needy but alive.
constexpr double kRisePerHour = 4.2;
// Longing falls per minute of real conversation. 20/min: a 1-minute chat moves a
// crying ghost (100) to 80, a 2-minute chat to 60 (Okay), 3.4+ minutes reaches
// Content. (The 12/min first guess left a 2-minute feeding still Crying.)
constexpr double kFallPerMinute = 20.0;

// A conversation shorter than this is not a feeding (no Longing / lastFedAt change).
constexpr int64_t kMinFeedingSeconds = 10;

// --- Mood thresholds (relay/ghost_state.py derive_mood uses the same cut-offs) ---
// Content: longing <= kContentMax; Okay: <= kOkayMax; Crying: above.
constexpr double kContentMax = 33.0;
constexpr double kOkayMax = 66.0;

constexpr double kLongingMin = 0.0;
constexpr double kLongingMax = 100.0;
// A fresh ghost (nothing in NVS, nothing on the relay) starts here; same as the relay default.
constexpr double kDefaultLonging = 50.0;

// --- Clock / sync policy ----------------------------------------------------
// Epochs below this (2023-11-14) mean "clock not synced yet": never write
// Longing or lastFedAt from them.
constexpr int64_t kMinValidEpoch = 1700000000;
// The relay rejects last_fed_at older than 30 days; stay a day inside that.
// (29 days = 2505600 s; a plain literal so the parity test can read it.)
constexpr int64_t kMaxPostAgeSeconds = 2505600;

// --- Gadget runtime policy (used by pet_service / pet_sync) -------------------
// A conversation = PTT turns until this much quiet follows (covers the ghost's
// spoken reply). The idle tail is NOT counted in the conversation length.
constexpr uint32_t kConversationIdleMs = 20000;
// Re-fetch the relay copy this often while idle, so a feeding done on the web
// twin shows up here.
constexpr uint32_t kResyncIntervalMs = 300000;
// Retry delay after a failed relay request.
constexpr uint32_t kRetryIntervalMs = 30000;
// Short on purpose: the relay may be down. Requests run in a background task.
constexpr uint32_t kHttpTimeoutMs = 3000;
constexpr uint16_t kRelayStatePort = 8766;

static_assert(kContentMax < kOkayMax, "mood thresholds must be ordered");
static_assert(kOkayMax < kLongingMax, "Crying band must be non-empty");

}  // namespace pet
