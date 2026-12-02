/*
 * Ghostgotchi shared pet logic (W2).
 *
 * Same Longing/Mood machine as gadget/src/pet.cpp + pet_config.h. The relay's
 * ghost state store is the single source of truth; localStorage is only an
 * offline cache. No framework, no dependencies, no build step.
 *
 * Browser: <script src="/pet.js"></script> then window.GhostPet.
 * Node (if ever available): const GhostPet = require('./pet.js');
 */
(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.GhostPet = api;
  }
}(
  typeof self !== "undefined" ? self
    : (typeof globalThis !== "undefined" ? globalThis : this),
  function () {
    "use strict";

    // Keep these values in sync with gadget/src/pet_config.h.
    // relay/tests/test_pet_js_parity.py parses this object and fails on drift.
    var CONFIG = {
      risePerHour: 4.2,
      fallPerMinute: 20.0,
      minFeedingSeconds: 10,
      contentMax: 33.0,
      okayMax: 66.0,
      longingMin: 0.0,
      longingMax: 100.0,
      defaultLonging: 50.0,
      minValidEpoch: 1700000000,
      maxPostAgeSeconds: 2505600
    };

    function clampLonging(value) {
      if (typeof value !== "number" || value !== value) return CONFIG.longingMin;
      if (value < CONFIG.longingMin) return CONFIG.longingMin;
      if (value > CONFIG.longingMax) return CONFIG.longingMax;
      return value;
    }

    function hasValidClock(nowEpoch) {
      return typeof nowEpoch === "number" && isFinite(nowEpoch) &&
        nowEpoch >= CONFIG.minValidEpoch;
    }

    // Same cut-offs as relay/ghost_state.py derive_mood.
    function moodFor(longing) {
      if (longing <= CONFIG.contentMax) return "content";
      if (longing <= CONFIG.okayMax) return "okay";
      return "crying";
    }

    function effectiveLonging(state, nowEpoch) {
      var stored = clampLonging(state.storedLonging);
      var lastFedAt = state.lastFedAt || 0;
      if (lastFedAt <= 0 || !hasValidClock(nowEpoch)) return stored;
      var elapsed = nowEpoch - lastFedAt;
      if (elapsed < 0) elapsed = 0;
      return clampLonging(stored + CONFIG.risePerHour * (elapsed / 3600.0));
    }

    // Mutates state like pet::applyFeeding. Returns true only when counted.
    function applyFeeding(state, startEpoch, endEpoch) {
      if (!hasValidClock(startEpoch) || !hasValidClock(endEpoch)) return false;
      if (endEpoch < startEpoch) return false;
      var duration = endEpoch - startEpoch;
      if (duration < CONFIG.minFeedingSeconds) return false;
      if (endEpoch < (state.lastFedAt || 0)) return false;

      var minutes = duration / 60.0;
      state.storedLonging = clampLonging(
        effectiveLonging(state, endEpoch) - CONFIG.fallPerMinute * minutes
      );
      state.lastFedAt = endEpoch;
      return true;
    }

    // Last-write-wins by lastFedAt; ties go to the relay (source of truth).
    function reconcile(local, remote) {
      return (remote.lastFedAt || 0) >= (local.lastFedAt || 0)
        ? "adoptRemote"
        : "pushLocal";
    }

    function isPostable(state, nowEpoch) {
      if (!hasValidClock(nowEpoch)) return false;
      if (!(state.lastFedAt > 0)) return false;
      if (state.lastFedAt > nowEpoch) return false;
      return (nowEpoch - state.lastFedAt) <= CONFIG.maxPostAgeSeconds;
    }

    function sanitized(state) {
      return {
        storedLonging: clampLonging(state.storedLonging),
        lastFedAt: state.lastFedAt < 0 ? 0 : state.lastFedAt
      };
    }

    // --- ISO 8601 UTC <-> epoch (same accepted forms as pet.cpp) ------------

    function isLeap(year) {
      return (year % 4 === 0 && year % 100 !== 0) || (year % 400 === 0);
    }

    function daysInMonth(year, month) {
      var days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
      return (month === 2 && isLeap(year)) ? 29 : days[month - 1];
    }

    function daysFromCivil(year, month, day) {
      var y = year - (month <= 2 ? 1 : 0);
      var era = Math.floor(y / 400);
      var yoe = y - era * 400;
      var mp = month + (month > 2 ? -3 : 9);
      var doy = Math.floor((153 * mp + 2) / 5) + day - 1;
      var doe = yoe * 365 + Math.floor(yoe / 4) - Math.floor(yoe / 100) + doy;
      return era * 146097 + doe - 719468;
    }

    function civilFromDays(days) {
      var z = days + 719468;
      var era = Math.floor(z / 146097);
      var doe = z - era * 146097;
      var yoe = Math.floor(
        (doe - Math.floor(doe / 1460) + Math.floor(doe / 36524) -
          Math.floor(doe / 146096)) / 365
      );
      var year = yoe + era * 400;
      var doy = doe - (365 * yoe + Math.floor(yoe / 4) - Math.floor(yoe / 100));
      var mp = Math.floor((5 * doy + 2) / 153);
      var day = doy - Math.floor((153 * mp + 2) / 5) + 1;
      var month = mp < 10 ? mp + 3 : mp - 9;
      year += month <= 2 ? 1 : 0;
      return { year: year, month: month, day: day };
    }

    // Returns epoch seconds, or null on any malformed / non-UTC input.
    function isoToEpoch(iso) {
      if (typeof iso !== "string") return null;
      var match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(\.\d+)?(Z|\+00:00)$/.exec(iso);
      if (!match) return null;
      var year = parseInt(match[1], 10);
      var month = parseInt(match[2], 10);
      var day = parseInt(match[3], 10);
      var hour = parseInt(match[4], 10);
      var minute = parseInt(match[5], 10);
      var second = parseInt(match[6], 10);
      if (month < 1 || month > 12 || day < 1 || day > daysInMonth(year, month) ||
          hour > 23 || minute > 59 || second > 59) {
        return null;
      }
      return daysFromCivil(year, month, day) * 86400 +
        hour * 3600 + minute * 60 + second;
    }

    // Returns "YYYY-MM-DDTHH:MM:SSZ", or null for out-of-range input.
    function epochToIso(epoch) {
      if (typeof epoch !== "number" || !isFinite(epoch) || epoch < 0) return null;
      var seconds = Math.floor(epoch);
      var days = Math.floor(seconds / 86400);
      var rem = seconds % 86400;
      var civil = civilFromDays(days);
      if (civil.year < 0 || civil.year > 9999) return null;

      function pad2(value) {
        return (value < 10 ? "0" : "") + value;
      }
      function pad4(value) {
        var text = "000" + value;
        return text.slice(text.length - 4);
      }

      return pad4(civil.year) + "-" + pad2(civil.month) + "-" + pad2(civil.day) +
        "T" + pad2(Math.floor(rem / 3600)) +
        ":" + pad2(Math.floor((rem % 3600) / 60)) +
        ":" + pad2(rem % 60) + "Z";
    }

    // Edge detector: true only on the first observation and real mood changes.
    function MoodTracker() {
      this._has = false;
      this._mood = "okay";
    }

    MoodTracker.prototype.update = function (longing) {
      var now = moodFor(longing);
      var changed = !this._has || now !== this._mood;
      this._has = true;
      this._mood = now;
      return changed;
    };

    MoodTracker.prototype.current = function () {
      return this._mood;
    };

    function defaultStorage() {
      try {
        return typeof localStorage !== "undefined" ? localStorage : null;
      } catch (error) {
        return null;
      }
    }

    function defaultFetch() {
      if (typeof fetch !== "function") return null;
      return function (url, options) {
        return fetch(url, options);
      };
    }

    function remoteToState(payload) {
      if (!payload || typeof payload.longing !== "number") {
        throw new Error("invalid relay state");
      }
      var lastFedAt = 0;
      if (payload.last_fed_at !== null && payload.last_fed_at !== undefined) {
        var parsed = isoToEpoch(String(payload.last_fed_at));
        if (parsed === null) throw new Error("invalid relay last_fed_at");
        lastFedAt = parsed;
      }
      return sanitized({ storedLonging: payload.longing, lastFedAt: lastFedAt });
    }

    /*
     * PetStore: one ghost's local cache + relay sync.
     *
     * options (all optional):
     *   storageKey  localStorage key (default "ghostgotchi.pet.v1")
     *   baseUrl     "" for same origin
     *   fetchFn     custom fetch (tests)
     *   storage     custom localStorage (tests)
     *   now         milliseconds clock (tests)
     */
    function PetStore(options) {
      options = options || {};
      this.storageKey = options.storageKey || "ghostgotchi.pet.v1";
      this.baseUrl = options.baseUrl || "";
      this._fetch = options.fetchFn || defaultFetch();
      this._storage = options.storage !== undefined ? options.storage : defaultStorage();
      this._now = options.now || function () { return new Date().getTime(); };

      this._state = { storedLonging: CONFIG.defaultLonging, lastFedAt: 0 };
      this._lastSyncAt = 0;
      this._tracker = new MoodTracker();
      this._listeners = [];
      this._conversation = null;
      this._pushChain = null;
    }

    PetStore.prototype._nowEpoch = function () {
      return Math.floor(this._now() / 1000);
    };

    PetStore.prototype._url = function (path) {
      return this.baseUrl + path;
    };

    PetStore.prototype._readCache = function () {
      if (!this._storage) return null;
      try {
        var raw = this._storage.getItem(this.storageKey);
        if (!raw) return null;
        var data = JSON.parse(raw);
        var storedLonging = Number(data.storedLonging);
        var lastFedAt = Number(data.lastFedAt);
        if (!isFinite(storedLonging)) storedLonging = CONFIG.defaultLonging;
        if (!isFinite(lastFedAt) || lastFedAt < 0) lastFedAt = 0;
        return {
          state: sanitized({ storedLonging: storedLonging, lastFedAt: lastFedAt }),
          lastSyncAt: Number(data.lastSyncAt) || 0
        };
      } catch (error) {
        return null;
      }
    };

    PetStore.prototype._writeCache = function () {
      if (!this._storage) return;
      try {
        this._storage.setItem(this.storageKey, JSON.stringify({
          storedLonging: this._state.storedLonging,
          lastFedAt: this._state.lastFedAt,
          lastSyncAt: this._lastSyncAt
        }));
      } catch (error) {
        // Private mode / quota: the relay remains the source of truth.
      }
    };

    PetStore.prototype._fetchRemote = function () {
      if (!this._fetch) return Promise.reject(new Error("fetch unavailable"));
      return this._fetch(this._url("/web/state"), {
        method: "GET",
        cache: "no-store",
        headers: { "Accept": "application/json" }
      }).then(function (response) {
        if (!response || !response.ok) throw new Error("GET /web/state failed");
        return response.json();
      }).then(remoteToState);
    };

    // Sends the current state. Serialized through _pushChain so an older
    // in-flight POST cannot overwrite a newer feeding on the relay.
    PetStore.prototype._pushNow = function () {
      var self = this;
      if (!this._fetch) return Promise.reject(new Error("fetch unavailable"));
      var lastFedAt = this._state.lastFedAt > 0
        ? epochToIso(this._state.lastFedAt)
        : null;
      var body = JSON.stringify({
        longing: clampLonging(this._state.storedLonging),
        last_fed_at: lastFedAt
      });
      return this._fetch(this._url("/web/state"), {
        method: "POST",
        headers: {
          "Accept": "application/json",
          "Content-Type": "application/json"
        },
        body: body
      }).then(function (response) {
        if (!response || !response.ok) throw new Error("POST /web/state failed");
        self._lastSyncAt = self._nowEpoch();
        self._writeCache();
        return true;
      });
    };

    PetStore.prototype._enqueuePush = function () {
      var self = this;
      var run = function () { return self._pushNow(); };
      var base = this._pushChain || Promise.resolve();
      var next = base.then(run, run);
      this._pushChain = next;
      return next;
    };

    /*
     * Load the localStorage cache first, then reconcile with the relay.
     * Offline or failed POST: keep the cache and retry on the next load().
     */
    PetStore.prototype.load = function () {
      var self = this;
      var cached = this._readCache();
      if (cached) {
        this._state = cached.state;
        this._lastSyncAt = cached.lastSyncAt;
      }

      return this._fetchRemote().then(function (remote) {
        if (reconcile(self._state, remote) === "adoptRemote") {
          self._state = remote;
          self._lastSyncAt = self._nowEpoch();
          self._writeCache();
          self._notify();
          return self.snapshot();
        }

        // Local is newer: push it back if the relay would accept it.
        if (isPostable(self._state, self._nowEpoch())) {
          return self._enqueuePush().then(function () {
            return self.snapshot();
          }, function () {
            return self.snapshot();
          });
        }
        self._notify();
        return self.snapshot();
      }, function () {
        // Relay unreachable: local cache is the best we have.
        self._notify();
        return self.snapshot();
      });
    };

    /*
     * Apply a conversation [startMs, endMs]. Persists immediately; a failed
     * POST leaves localStorage intact and the next load() retries the push.
     * Resolves true only if the conversation counted as a feeding.
     */
    PetStore.prototype.feeding = function (startMs, endMs) {
      if (typeof startMs !== "number" || typeof endMs !== "number") {
        return Promise.resolve(false);
      }
      var counted = applyFeeding(
        this._state,
        Math.floor(startMs / 1000),
        Math.floor(endMs / 1000)
      );
      if (!counted) return Promise.resolve(false);

      this._writeCache();
      this._notify();
      return this._enqueuePush().then(function () {
        return true;
      }, function () {
        return true;
      });
    };

    // --- Conversation tracking ---------------------------------------------
    // startConversation() at PTT start; conversationActivity() on each audio
    // chunk / turn_complete; endConversation() when playback finishes or the
    // turn ends. The idle tail after the last activity is not counted.

    PetStore.prototype.startConversation = function (nowMs) {
      var now = typeof nowMs === "number" ? nowMs : this._now();
      this._conversation = { startMs: now, lastActivityMs: now };
    };

    PetStore.prototype.conversationActivity = function (nowMs) {
      var now = typeof nowMs === "number" ? nowMs : this._now();
      if (!this._conversation) {
        this._conversation = { startMs: now, lastActivityMs: now };
      } else {
        this._conversation.lastActivityMs = now;
      }
    };

    PetStore.prototype.inConversation = function () {
      return this._conversation !== null;
    };

    PetStore.prototype.endConversation = function () {
      var conversation = this._conversation;
      this._conversation = null;
      if (!conversation) return Promise.resolve(false);
      return this.feeding(conversation.startMs, conversation.lastActivityMs);
    };

    // --- Read-side API ------------------------------------------------------

    PetStore.prototype.longing = function () {
      return effectiveLonging(this._state, this._nowEpoch());
    };

    PetStore.prototype.mood = function () {
      return moodFor(this.longing());
    };

    PetStore.prototype.state = function () {
      return {
        storedLonging: this._state.storedLonging,
        lastFedAt: this._state.lastFedAt
      };
    };

    PetStore.prototype.snapshot = function () {
      var longing = this.longing();
      return {
        storedLonging: this._state.storedLonging,
        lastFedAt: this._state.lastFedAt,
        lastSyncAt: this._lastSyncAt,
        longing: longing,
        mood: moodFor(longing)
      };
    };

    // callback(mood, longing) fires only on a confirmed mood change (and once
    // after the first load), so faces never flicker on every Longing tick.
    PetStore.prototype.onChange = function (callback) {
      if (typeof callback !== "function") return function () {};
      this._listeners.push(callback);
      var self = this;
      return function () {
        for (var i = 0; i < self._listeners.length; i += 1) {
          if (self._listeners[i] === callback) {
            self._listeners.splice(i, 1);
            return;
          }
        }
      };
    };

    PetStore.prototype._notify = function () {
      var longing = this.longing();
      if (!this._tracker.update(longing)) return;
      var mood = moodFor(longing);
      for (var i = 0; i < this._listeners.length; i += 1) {
        try {
          this._listeners[i](mood, longing);
        } catch (error) {
          // A face renderer must not break state sync.
        }
      }
    };

    return {
      config: CONFIG,
      clampLonging: clampLonging,
      hasValidClock: hasValidClock,
      moodFor: moodFor,
      effectiveLonging: effectiveLonging,
      applyFeeding: applyFeeding,
      reconcile: reconcile,
      isPostable: isPostable,
      sanitized: sanitized,
      isoToEpoch: isoToEpoch,
      epochToIso: epochToIso,
      MoodTracker: MoodTracker,
      PetStore: PetStore
    };
  }
));