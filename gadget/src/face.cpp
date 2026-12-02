#include "face.h"

#include <Arduino.h>
#include <M5Unified.h>

#include <math.h>
#include <stdio.h>

// The screen is split in two: the ghost on top, the Longing bar in a fixed
// strip along the bottom. Separate sprites mean a 1 Hz bar refresh never
// repaints (or flickers) the face.
namespace {

constexpr int kBarHeight = 46;
constexpr uint32_t kBarIntervalMs = 1000;
constexpr int kPixel = 4;  // one "pixel" of the pixel-art face

M5Canvas faceCanvas(&M5.Lcd);
M5Canvas barCanvas(&M5.Lcd);

bool faceReady = false;
bool barReady = false;
int screenW = 0;
int faceH = 0;

uint16_t colBg;
uint16_t colGhost;
uint16_t colInk;
uint16_t colTear;
uint16_t colBlush;
uint16_t colFrame;
uint16_t colFill;
uint16_t colText;

uint32_t lastBarMs = 0;
bool barDrawn = false;
int lastBarValue = -1;

void makePalette() {
    colBg = M5.Lcd.color565(16, 14, 34);       // haunted midnight blue
    colGhost = M5.Lcd.color565(244, 244, 255);  // pale ghost white
    colInk = M5.Lcd.color565(35, 28, 54);       // near-black purple
    colTear = M5.Lcd.color565(96, 180, 255);    // ghost tears
    colBlush = M5.Lcd.color565(244, 158, 180);
    colFrame = M5.Lcd.color565(112, 100, 150);
    colFill = M5.Lcd.color565(178, 148, 244);   // lavender
    colText = M5.Lcd.color565(214, 206, 238);
}

// One chunky pixel of the face.
template <typename G>
void block(G& g, int x, int y, uint16_t color) {
    g.fillRect(x, y, kPixel, kPixel, color);
}

// Shared ghost body: round head, straight sides, wavy pointed tail.
template <typename G>
void paintGhostBody(G& g, int cx, int cy) {
    g.fillEllipse(cx, cy, 44, 38, colGhost);
    g.fillRect(cx - 44, cy, 88, 50, colGhost);
    for (int i = 0; i < 4; ++i) {
        const int x0 = cx - 44 + i * 22;
        g.fillTriangle(x0, cy + 42, x0 + 22, cy + 42, x0 + 11, cy + 62, colGhost);
    }
}

// Content: closed happy eyes (∩), a pixel smile and blush.
template <typename G>
void paintContentFace(G& g, int cx, int cy) {
    static const int8_t kHappyEye[5][2] = {
        {-2, 0}, {-1, -1}, {0, -2}, {1, -1}, {2, 0},
    };
    for (int eye = -1; eye <= 1; eye += 2) {
        const int ex = cx + eye * 20;
        const int ey = cy - 10;
        for (const auto& p : kHappyEye) block(g, ex + p[0] * kPixel, ey + p[1] * kPixel, colInk);
    }
    static const int8_t kSmile[7][2] = {
        {-3, 0}, {-2, 1}, {-1, 2}, {0, 2}, {1, 2}, {2, 1}, {3, 0},
    };
    for (const auto& p : kSmile) block(g, cx + p[0] * kPixel, cy + 12 + p[1] * kPixel, colInk);
    g.fillRect(cx - 35, cy + 7, 10, 4, colBlush);
    g.fillRect(cx + 25, cy + 7, 10, 4, colBlush);
}

// Okay: open, quietly expectant eyes and a small flat mouth.
template <typename G>
void paintOkayFace(G& g, int cx, int cy) {
    for (int eye = -1; eye <= 1; eye += 2) {
        const int ex = cx + eye * 20;
        const int ey = cy - 10;
        g.fillRect(ex - 4, ey - 7, 8, 13, colInk);
        g.fillRect(ex - 2, ey - 5, 2, 3, colGhost);  // tiny glint
    }
    g.fillRect(cx - 7, cy + 16, 14, 3, colInk);
}

// Crying: squeezed eyes, two tear tracks and an open wailing mouth.
template <typename G>
void paintCryingFace(G& g, int cx, int cy) {
    static const int8_t kSadEye[5][2] = {
        {-2, -1}, {-1, 0}, {0, 1}, {1, 0}, {2, -1},
    };
    for (int eye = -1; eye <= 1; eye += 2) {
        const int ex = cx + eye * 20;
        const int ey = cy - 10;
        for (const auto& p : kSadEye) block(g, ex + p[0] * kPixel, ey + p[1] * kPixel, colInk);
        g.fillRect(ex - 2, ey + 6, 4, 20, colTear);
        g.fillRect(ex - 4, ey + 26, 8, 4, colTear);  // droplet at the end
    }
    g.fillEllipse(cx, cy + 20, 12, 10, colInk);
    g.fillEllipse(cx, cy + 25, 6, 3, colBlush);  // tongue
}

template <typename G>
void paintFace(G& g, pet::Mood mood) {
    g.fillRect(0, 0, screenW, faceH, colBg);
    const int cx = screenW / 2;
    const int cy = faceH / 2 - 12;
    paintGhostBody(g, cx, cy);
    switch (mood) {
        case pet::Mood::Content: paintContentFace(g, cx, cy); break;
        case pet::Mood::Okay: paintOkayFace(g, cx, cy); break;
        case pet::Mood::Crying: paintCryingFace(g, cx, cy); break;
    }
}

template <typename G>
void paintBar(G& g, int value) {
    g.fillRect(0, 0, screenW, kBarHeight, colBg);

    g.setTextSize(1);
    g.setTextColor(colText, colBg);
    g.setTextDatum(lgfx::textdatum_t::top_left);
    g.drawString("LONGING", 6, 3);
    char buf[8];
    snprintf(buf, sizeof(buf), "%d", value);
    g.setTextDatum(lgfx::textdatum_t::top_right);
    g.drawString(buf, screenW - 6, 3);

    const int x = 6;
    const int y = 19;
    const int w = screenW - 12;
    const int h = 14;
    g.drawRect(x, y, w, h, colFrame);
    const int inner = w - 4;
    const int fillW = (inner * value + 50) / 100;  // rounded, value is 0..100
    if (fillW > 0) g.fillRect(x + 2, y + 2, fillW, h - 4, colFill);
}

}  // namespace

void faceBegin() {
    makePalette();
    M5.Lcd.setRotation(0);  // portrait 135x240, the orientation the layout assumes
    screenW = M5.Lcd.width();
    faceH = M5.Lcd.height() - kBarHeight;

    faceCanvas.setColorDepth(16);
    faceReady = faceCanvas.createSprite(screenW, faceH) != nullptr;
    barCanvas.setColorDepth(16);
    barReady = barCanvas.createSprite(screenW, kBarHeight) != nullptr;
    if (!faceReady || !barReady) {
        // Still usable, just without the off-screen buffer. Not expected on the
        // StickS3 (8 MB PSRAM), but a blank screen would be worse than a flicker.
        Serial.println("[face] sprite alloc failed; drawing straight to the LCD");
    }
}

void face::drawFace(pet::Mood mood) {
    if (faceReady) {
        paintFace(faceCanvas, mood);
        faceCanvas.pushSprite(0, 0);
    } else {
        paintFace(M5.Lcd, mood);
    }
}

void face::drawLonging(double longing) {
    const int value = static_cast<int>(lround(pet::clampLonging(longing)));
    const uint32_t now = millis();
    if (barDrawn && (uint32_t)(now - lastBarMs) < kBarIntervalMs) return;
    lastBarMs = now;
    if (barDrawn && value == lastBarValue) return;  // nothing visible changed
    barDrawn = true;
    lastBarValue = value;

    if (barReady) {
        paintBar(barCanvas, value);
        barCanvas.pushSprite(0, faceH);
    } else {
        paintBar(M5.Lcd, value);
    }
}
