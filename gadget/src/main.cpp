#include <Arduino.h>
#include <M5Unified.h>

#include "pet_service.h"

static const char* TAG = "ghostgotchi";

static pet::PetService ghost;
static uint32_t lastLogMs = 0;

void setup() {
    auto cfg = M5.config();
    M5.begin(cfg);
    M5.Lcd.setTextSize(2);
    M5.Lcd.println("Ghostgotchi");
    Serial.println("[ghostgotchi] booting...");
    ghost.begin();
}

void loop() {
    M5.update();

    // Push-to-talk on the A button. Once F2 drives the real Listening/Thinking states,
    // call pttStart()/pttEnd() from those transitions instead of from the raw button.
    if (M5.BtnA.wasPressed()) ghost.pttStart();
    if (M5.BtnA.wasReleased()) ghost.pttEnd();

    ghost.update();

    // F5 will draw faces from this edge; for now just log it.
    pet::Mood mood;
    if (ghost.moodChanged(mood)) {
        Serial.printf("[pet] mood -> %s (longing %.1f)\n", pet::moodName(mood), ghost.longing());
    }

    if (millis() - lastLogMs >= 10000) {
        lastLogMs = millis();
        Serial.printf("[pet] longing %.1f clock=%d synced=%d\n", ghost.longing(), ghost.clockValid(), ghost.synced());
    }
    delay(10);
}
