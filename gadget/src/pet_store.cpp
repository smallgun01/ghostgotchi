#include "pet_store.h"

#include <Preferences.h>

namespace pet {

static const char* kNs = "ghost";

bool PetStore::load(PetState& out, int64_t& lastSyncEpoch) {
    Preferences p;
    if (!p.begin(kNs, true)) return false;  // read-only; fails if the namespace does not exist yet
    const bool has = p.isKey("longing");
    if (has) {
        PetState s;
        s.storedLonging = p.getDouble("longing", kDefaultLonging);
        s.lastFedAt = p.getLong64("fedAt", 0);
        out = sanitized(s);
        lastSyncEpoch = p.getLong64("syncAt", 0);
    }
    p.end();
    return has;
}

void PetStore::save(const PetState& s, int64_t lastSyncEpoch) {
    Preferences p;
    if (!p.begin(kNs, false)) return;
    p.putDouble("longing", clampLonging(s.storedLonging));
    p.putLong64("fedAt", s.lastFedAt);
    p.putLong64("syncAt", lastSyncEpoch);
    p.end();
}

}  // namespace pet
