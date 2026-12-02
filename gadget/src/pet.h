// Pure pet state machine (F4). No Arduino / M5 / ESP headers, so it compiles on
// the host for unit tests. Time is passed in as int64_t epoch seconds.
//
// Model (identical on the relay clients, derives from two stored fields only):
//   effective = clamp(stored + kRisePerHour * hoursSince(lastFedAt))
//   feeding   = stored' = clamp(effective(end) - kFallPerMinute * minutes), lastFedAt' = end
// Mood is never stored: it is always moodFor(effective).
#pragma once

#include <stdint.h>

#include "pet_config.h"

namespace pet {

enum class Mood : uint8_t { Content = 0, Okay = 1, Crying = 2 };

const char* moodName(Mood m);

struct PetState {
    double storedLonging = kDefaultLonging;  // value at lastFedAt
    int64_t lastFedAt = 0;                   // epoch seconds; 0 = never fed / unknown
};

double clampLonging(double v);                              // NaN -> kLongingMin
bool hasValidClock(int64_t nowEpoch);                       // nowEpoch >= kMinValidEpoch
Mood moodFor(double longing);

// Longing right now. Without a lastFedAt or a valid clock it is just the stored
// value (nothing to measure elapsed time against). A lastFedAt in the future
// (clock skew / backwards time) counts as zero elapsed, never negative.
double effectiveLonging(const PetState& s, int64_t nowEpoch);

// Applies a conversation [startEpoch, endEpoch]. Returns true only if it counted
// as a feeding. Rejected (state untouched): unsynced clock, end < start, shorter
// than kMinFeedingSeconds, or end earlier than the stored lastFedAt (clock went
// backwards; lastFedAt must never move back or last-write-wins would undo it).
bool applyFeeding(PetState& s, int64_t startEpoch, int64_t endEpoch);

// Last-write-wins by lastFedAt. Ties go to the relay (the source of truth).
enum class SyncAction : uint8_t { AdoptRemote, PushLocal };
SyncAction reconcile(const PetState& local, const PetState& remote);

// True if the relay would accept this lastFedAt in a POST (not future, not too old).
bool isPostable(const PetState& s, int64_t nowEpoch);

// Returns a copy with longing clamped to 0..100 (for untrusted remote/NVS values).
PetState sanitized(PetState s);

// ISO 8601 UTC <-> epoch. Parse accepts "YYYY-MM-DDTHH:MM:SS[.fff]" followed by
// "Z" or "+00:00" (what the relay and JS toISOString produce); anything else fails.
// format writes "YYYY-MM-DDTHH:MM:SSZ" and needs a buffer of >= 21 bytes.
bool isoToEpoch(const char* iso, int64_t& outEpoch);
bool epochToIso(int64_t epoch, char* buf, unsigned bufLen);

// Edge detector so the face changes only on a confirmed Mood change (F5).
// update() is safe to call every tick: it returns true only on the first
// observation (so the first face gets drawn) and when the derived mood differs
// from the previous one.
class MoodTracker {
public:
    bool update(double longing, Mood& outMood);
    bool hasMood() const { return _has; }
    Mood current() const { return _mood; }

private:
    bool _has = false;
    Mood _mood = Mood::Okay;
};

}  // namespace pet
