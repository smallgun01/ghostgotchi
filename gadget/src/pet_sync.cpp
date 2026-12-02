#include "pet_sync.h"

#include <Arduino.h>
#include <ArduinoJson.h>
#include <HTTPClient.h>
#include <WiFi.h>

#if __has_include("secrets.h")
#include "secrets.h"
#endif
#ifndef RELAY_HOST
#define RELAY_HOST ""
#endif
#ifndef GHOST_SECRET
#define GHOST_SECRET ""
#endif
#ifndef RELAY_STATE_PORT
#define RELAY_STATE_PORT 8766
#endif

namespace pet {

bool PetSync::configured() const { return RELAY_HOST[0] != '\0' && GHOST_SECRET[0] != '\0'; }

bool PetSync::launch(bool push, const PetState& state) {
    if (!configured()) return false;
    bool expected = false;
    if (!_busy.compare_exchange_strong(expected, true)) return false;
    _ready.store(false);
    _push = push;
    _pushState = state;
    if (xTaskCreate(&PetSync::taskEntry, "pet_sync", 8192, this, 1, nullptr) != pdPASS) {
        _busy.store(false);
        return false;
    }
    return true;
}

bool PetSync::startFetch() { return launch(false, PetState()); }
bool PetSync::startPush(const PetState& state) { return launch(true, state); }

bool PetSync::poll(SyncResult& out) {
    if (!_ready.load()) return false;
    out = _result;
    _ready.store(false);
    _busy.store(false);
    return true;
}

void PetSync::taskEntry(void* arg) {
    PetSync* self = static_cast<PetSync*>(arg);
    SyncResult r;
    r.kind = self->_push ? SyncResult::Kind::Push : SyncResult::Kind::Fetch;

    if (WiFi.status() == WL_CONNECTED) {
        char url[96];
        snprintf(url, sizeof(url), "http://%s:%d/state", RELAY_HOST, (int)RELAY_STATE_PORT);

        WiFiClient client;
        HTTPClient http;
        http.setConnectTimeout(kHttpTimeoutMs);
        http.setTimeout(kHttpTimeoutMs);
        if (http.begin(client, url)) {
            http.addHeader("Authorization", String("Bearer ") + GHOST_SECRET);
            if (self->_push) {
                char iso[24];
                if (epochToIso(self->_pushState.lastFedAt, iso, sizeof(iso))) {
                    JsonDocument body;
                    body["longing"] = clampLonging(self->_pushState.storedLonging);
                    body["last_fed_at"] = iso;
                    String payload;
                    serializeJson(body, payload);
                    http.addHeader("Content-Type", "application/json");
                    r.httpStatus = http.POST(payload);
                }
            } else {
                r.httpStatus = http.GET();
            }

            if (r.httpStatus == 200) {
                JsonDocument doc;
                if (!deserializeJson(doc, http.getString()) && doc["longing"].is<double>()) {
                    PetState remote;
                    remote.storedLonging = doc["longing"].as<double>();
                    remote.lastFedAt = 0;  // null on the relay = never fed
                    const char* iso = doc["last_fed_at"] | static_cast<const char*>(nullptr);
                    int64_t epoch = 0;
                    if (iso == nullptr || isoToEpoch(iso, epoch)) {
                        remote.lastFedAt = iso ? epoch : 0;
                        r.remote = sanitized(remote);
                        r.ok = true;
                    }
                }
            }
            http.end();
        }
    }

    self->_result = r;
    self->_ready.store(true);
    vTaskDelete(nullptr);
}

}  // namespace pet
