#include "pet_service.h"

#include <Arduino.h>
#include <WiFi.h>
#include <time.h>

#if __has_include("secrets.h")
#include "secrets.h"
#endif
#ifndef WIFI_SSID
#define WIFI_SSID ""
#endif
#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD ""
#endif

namespace pet {

static bool reached(uint32_t now, uint32_t deadline) { return static_cast<int32_t>(now - deadline) >= 0; }

int64_t PetService::nowEpoch() const { return static_cast<int64_t>(time(nullptr)); }

bool PetService::clockValid() const { return hasValidClock(nowEpoch()); }

double PetService::longing() const { return effectiveLonging(_state, nowEpoch()); }

void PetService::saveLocal() { _store.save(_state, _lastSyncEpoch); }

void PetService::begin() {
    if (!_store.load(_state, _lastSyncEpoch)) {
        _state = PetState();
        Serial.println("[pet] no NVS cache, starting at defaults");
    } else {
        Serial.printf("[pet] NVS: stored=%.1f lastFedAt=%lld\n", _state.storedLonging, (long long)_state.lastFedAt);
    }
    // Wi-Fi is started here only because nothing else on the gadget does yet.
    // If the F2 audio path owns Wi-Fi, drop this block; update() just watches WiFi.status().
    if (WIFI_SSID[0] != '\0') {
        WiFi.mode(WIFI_STA);
        WiFi.setAutoReconnect(true);
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
        _wifiStarted = true;
    } else {
        Serial.println("[pet] no WIFI_SSID (secrets.h missing?): offline, NVS only");
    }
}

void PetService::update() {
    const uint32_t ms = millis();

    // Wi-Fi edge: kick NTP once, and resync the relay on every (re)connect.
    const bool connected = _wifiStarted && WiFi.status() == WL_CONNECTED;
    if (connected && !_wasConnected) {
        if (!_ntpStarted) {
            configTime(0, 0, "pool.ntp.org", "time.google.com");
            _ntpStarted = true;
        }
        _nextSyncMs = ms;
    }
    if (!connected && _wasConnected) _synced = false;
    _wasConnected = connected;

    // Conversation ends after a quiet spell (never while the button is held).
    if (_convActive && !_pttHeld && (ms - _lastActivityMs) >= kConversationIdleMs) endConversation();

    SyncResult r;
    if (_sync.poll(r)) handleSyncResult(r);

    // Relay calls only while idle, so a slow request never competes with a conversation.
    if (connected && !_convActive && !_sync.busy() && _sync.configured() && reached(ms, _nextSyncMs)) {
        if (!_sync.startFetch()) _nextSyncMs = ms + kRetryIntervalMs;
        else _nextSyncMs = ms + kResyncIntervalMs;  // replaced by the result handler
    }
}

void PetService::handleSyncResult(const SyncResult& r) {
    const uint32_t ms = millis();
    if (!r.ok) {
        Serial.printf("[pet] relay %s failed (status %d), will retry\n",
                      r.kind == SyncResult::Kind::Fetch ? "GET" : "POST", r.httpStatus);
        _nextSyncMs = ms + kRetryIntervalMs;
        return;
    }
    const int64_t now = nowEpoch();
    if (hasValidClock(now)) _lastSyncEpoch = now;

    if (r.kind == SyncResult::Kind::Push) {
        saveLocal();
        if (r.remote.lastFedAt < _state.lastFedAt) {  // fed again while the POST was in flight
            _synced = false;
            _nextSyncMs = ms;
        } else {
            _synced = true;
            _nextSyncMs = ms + kResyncIntervalMs;
        }
        return;
    }

    // Fetch: last-write-wins by lastFedAt, ties to the relay.
    if (reconcile(_state, r.remote) == SyncAction::AdoptRemote) {
        _state = r.remote;
        _synced = true;
        _nextSyncMs = ms + kResyncIntervalMs;
        saveLocal();
        Serial.printf("[pet] adopted relay state: stored=%.1f lastFedAt=%lld\n", _state.storedLonging,
                      (long long)_state.lastFedAt);
    } else if (isPostable(_state, now) && _sync.startPush(_state)) {
        Serial.println("[pet] local is newer, pushing to relay");
        saveLocal();
    } else {
        // Local is newer but cannot be posted (clock unsynced or lastFedAt too old for the relay).
        // Keep the local copy; the next feeding will be postable.
        Serial.println("[pet] local newer but not postable, keeping local");
        _nextSyncMs = ms + kResyncIntervalMs;
    }
}

void PetService::pttStart() {
    _pttHeld = true;
    conversationActivity();
}

void PetService::pttEnd() {
    _pttHeld = false;
    conversationActivity();
}

void PetService::conversationActivity() {
    const uint32_t ms = millis();
    if (!_convActive) {
        _convActive = true;
        _convStartMs = ms;
    }
    _lastActivityMs = ms;
}

bool PetService::endConversation() {
    if (!_convActive) return false;
    _convActive = false;
    _pttHeld = false;

    // Length is measured on the monotonic clock; only the END is anchored to wall-clock time,
    // and only if the clock is synced. The idle tail after the last activity is not counted.
    const uint32_t durationSec = (_lastActivityMs - _convStartMs) / 1000;
    const int64_t now = nowEpoch();
    const int64_t end = now - static_cast<int64_t>((millis() - _lastActivityMs) / 1000);
    const int64_t start = end - static_cast<int64_t>(durationSec);

    if (!applyFeeding(_state, start, end)) {
        Serial.printf("[pet] conversation of %us did not count as a feeding\n", (unsigned)durationSec);
        return false;
    }
    _synced = false;
    saveLocal();
    _nextSyncMs = millis();  // sync right away (fetch -> local is newer -> push)
    Serial.printf("[pet] fed: %us, stored longing now %.1f\n", (unsigned)durationSec, _state.storedLonging);
    return true;
}

}  // namespace pet
