// NVS offline cache for the pet (F4). The relay is the source of truth; this only
// lets the gadget show a sensible Longing after a reboot while offline.
// Mood is deliberately NOT stored: it is always derived.
#pragma once

#include "pet.h"

namespace pet {

class PetStore {
public:
    // Loads the cached state. Returns false (and leaves `out` at defaults) if nothing is cached.
    // Values read back are sanitized (Longing clamped to 0..100).
    bool load(PetState& out, int64_t& lastSyncEpoch);
    void save(const PetState& s, int64_t lastSyncEpoch);
};

}  // namespace pet
