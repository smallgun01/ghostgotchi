// F5 faces: three mood ghosts + a Longing indicator on the StickS3 LCD.
//
// Pixel art is drawn in code (no image assets) into M5Canvas sprites and then
// pushed, so a repaint never flickers. The face sprite is only touched by
// drawFace(), which main.cpp calls from the PetService::moodChanged() edge.
// The Longing bar lives in its own sprite and throttles itself to 1 Hz.
#pragma once

#include "pet.h"

// Call once in setup() after M5.begin(). Creates the sprites and the palette.
void faceBegin();

namespace face {

// Redraws the whole ghost for `mood`. Call only on a confirmed mood change.
void drawFace(pet::Mood mood);

// Updates the Longing bar (0..100). Safe to call every loop(): it redraws at
// most once per second, and only when the shown integer value changes.
void drawLonging(double longing);

}  // namespace face
