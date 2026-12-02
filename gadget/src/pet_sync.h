// Relay ghost-state client (F4): GET/POST http://<RELAY_HOST>:8766/state with a
// Bearer GHOST_SECRET. Each request runs in a short-lived FreeRTOS task with a
// 3 s timeout, so the main loop never blocks. One request at a time.
#pragma once

#include <atomic>

#include "pet.h"

namespace pet {

struct SyncResult {
    enum class Kind : uint8_t { Fetch, Push } kind = Kind::Fetch;
    bool ok = false;      // request succeeded and body parsed
    int httpStatus = 0;   // <=0: transport error / timeout
    PetState remote;      // Fetch: relay copy. Push: relay copy after the POST.
};

class PetSync {
public:
    // False if RELAY_HOST/GHOST_SECRET are not configured (secrets.h missing): run NVS-only.
    bool configured() const;
    bool busy() const { return _busy.load(); }

    // Both return false if busy or unconfigured. The result shows up in poll().
    bool startFetch();
    bool startPush(const PetState& state);  // caller checks isPostable() first

    // True once per finished request; fills `out`.
    bool poll(SyncResult& out);

private:
    static void taskEntry(void* arg);
    bool launch(bool push, const PetState& state);

    std::atomic<bool> _busy{false};
    std::atomic<bool> _ready{false};
    SyncResult _result;
    PetState _pushState;
    bool _push = false;
};

}  // namespace pet
