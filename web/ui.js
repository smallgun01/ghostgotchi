/*
 * Ghostgotchi W3 haunted shell.
 *
 * Owns the mood face, the mood name and the Longing meter. The pet state
 * machine stays in pet.js; this file only renders it.
 *
 * - Face: changes only on a confirmed mood change (pet.js onChange, plus a
 *   1 Hz edge check against petStore.mood() for time-driven Longing drift).
 *   The per-second Longing refresh never repaints the face.
 * - Meter: role="meter" with aria-valuenow/min/max, refreshed at most 1 Hz.
 *
 * No framework, no dependencies, no external assets.
 */
(function (root) {
  "use strict";

  var MOOD_NAMES = {
    content: "Content",
    okay: "Okay",
    crying: "Crying"
  };

  var ghostElement = document.getElementById("ghost");
  var moodElement = document.getElementById("mood");
  var meterElement = document.getElementById("longing-meter");
  var fillElement = document.getElementById("longing-fill");
  var valueElement = document.getElementById("longing-value");
  var deviceElement = document.querySelector(".device");

  var store = null;
  var currentMood = null;
  var lastValue = null;

  function normalizeMood(mood) {
    return Object.prototype.hasOwnProperty.call(MOOD_NAMES, mood) ? mood : "okay";
  }

  // Called only when the mood actually changes; the first call draws the
  // initial face (same edge semantics as the gadget's MoodTracker).
  function applyMood(mood) {
    var next = normalizeMood(mood);
    if (next === currentMood) {
      return;
    }
    currentMood = next;

    if (ghostElement) {
      ghostElement.setAttribute("data-mood", next);
    }
    if (moodElement) {
      moodElement.setAttribute("data-mood", next);
      moodElement.textContent = MOOD_NAMES[next];
    }
    if (deviceElement) {
      deviceElement.setAttribute("data-mood", next);
    }
  }

  function clampValue(value) {
    if (typeof value !== "number" || value !== value) {
      return 0;
    }
    if (value < 0) return 0;
    if (value > 100) return 100;
    return Math.round(value);
  }

  // Repaints the meter only when the integer Longing changes. At most 1 Hz.
  function renderMeter(force) {
    if (!store) {
      return;
    }
    var value = clampValue(store.longing());
    if (!force && value === lastValue) {
      return;
    }
    lastValue = value;

    if (meterElement) {
      meterElement.setAttribute("aria-valuenow", String(value));
      meterElement.setAttribute(
        "aria-valuetext",
        value + " of 100, " + MOOD_NAMES[normalizeMood(store.mood())]
      );
    }
    if (fillElement) {
      fillElement.style.width = value + "%";
    }
    if (valueElement) {
      valueElement.textContent = String(value);
    }
  }

  function syncFromStore() {
    if (!store) {
      return;
    }
    // The pet store's onChange covers sync/feeding events; this edge check
    // also catches Longing crossing a mood threshold while the page sits open.
    applyMood(store.mood());
    renderMeter(false);
  }

  function attach(petStore) {
    store = petStore;
    applyMood(store.mood());
    renderMeter(true);
    store.onChange(function (mood) {
      applyMood(mood);
      renderMeter(true);
    });
  }

  function findStore() {
    var candidate = root.ghostPet;
    if (
      candidate &&
      typeof candidate.longing === "function" &&
      typeof candidate.mood === "function" &&
      typeof candidate.onChange === "function"
    ) {
      return candidate;
    }
    return null;
  }

  function boot() {
    var petStore = findStore();
    if (!petStore) {
      return false;
    }
    attach(petStore);
    return true;
  }

  // defer order is pet.js -> app.js -> ui.js today, so the store normally
  // exists already. Poll anyway to stay safe if the order ever changes.
  if (!boot()) {
    var attempts = 0;
    var poll = window.setInterval(function () {
      attempts += 1;
      if (boot() || attempts >= 200) {
        window.clearInterval(poll);
      }
    }, 50);
  }

  window.setInterval(syncFromStore, 1000);
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) {
      syncFromStore();
    }
  });
})(window);