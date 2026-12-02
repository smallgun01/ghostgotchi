// Pet runtime for the gadget (F4): owns the PetState, the NVS cache, the relay
// sync and the mood edge detector. main.cpp (and later F5 faces) only use this API.
//
//   begin()                 once in setup(): loads NVS, starts Wi-Fi + NTP
//   update()                every loop(): non-blocking (relay calls run in a task)
//   pttStart()/pttEnd()     push-to-talk edges; they delimit a "conversation"
//   conversationActivity()  call on other conversation events (e.g. the ghost's
//                           reply finishing) so the idle timer does not cut it short
//   endConversation()       optional explicit end; otherwise it ends after
//                           kConversationIdleMs of silence
//   longing()/mood()        current values, derived from the stored fields + clock
//   moodChanged(m)          true only on the first call and on a real Mood change
#pragma once

#include "pet.h"
#include "pet_store.h"
#include "pet_sync.h"

namespace pet {

class PetService {
public:
    void begin();
    void update();

    void pttStart();
    void pttEnd();
    void conversationActivity();
    // Returns true if the finished conversation counted as a feeding.
    bool endConversation();

    double longing() const;
    Mood mood() const { return moodFor(longing()); }
    bool moodChanged(Mood& out) { return _tracker.update(longing(), out); }

    bool clockValid() const;
    bool synced() const { return _synced; }  // relay and local agree as of the last exchange
    const PetState& state() const { return _state; }

private:
    int64_t nowEpoch() const;
    void handleSyncResult(const SyncResult& r);
    void saveLocal();

    PetState _state;
    PetStore _store;
    PetSync _sync;
    MoodTracker _tracker;

    int64_t _lastSyncEpoch = 0;
    bool _synced = false;
    bool _wifiStarted = false;
    bool _wasConnected = false;
    bool _ntpStarted = false;
    uint32_t _nextSyncMs = 0;

    bool _convActive = false;
    bool _pttHeld = false;
    uint32_t _convStartMs = 0;
    uint32_t _lastActivityMs = 0;
};

}  // namespace pet
