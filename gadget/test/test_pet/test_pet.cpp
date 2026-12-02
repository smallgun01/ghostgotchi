// Host-side unit tests for the pure pet logic (gadget/src/pet.cpp).
// Run: pio test -e native -d gadget      (needs a host C/C++ compiler)
#include <unity.h>

#include <math.h>
#include <string.h>

#include "pet.h"

using namespace pet;

// Unity's double asserts depend on build flags; plain comparisons work everywhere.
#define ASSERT_NEAR(eps, expected, actual) \
    TEST_ASSERT_TRUE_MESSAGE(fabs((double)(expected) - (double)(actual)) <= (eps), "double mismatch")
#define ASSERT_DBL(expected, actual) ASSERT_NEAR(0.0, expected, actual)

void setUp() {}
void tearDown() {}

static const int64_t T0 = 1790000000;

// --- mood thresholds --------------------------------------------------------

void test_mood_boundaries() {
    TEST_ASSERT_EQUAL(Mood::Content, moodFor(0));
    TEST_ASSERT_EQUAL(Mood::Content, moodFor(33));
    TEST_ASSERT_EQUAL(Mood::Okay, moodFor(34));
    TEST_ASSERT_EQUAL(Mood::Okay, moodFor(66));
    TEST_ASSERT_EQUAL(Mood::Crying, moodFor(67));
    TEST_ASSERT_EQUAL(Mood::Crying, moodFor(100));
}

void test_mood_between_integers_matches_relay() {
    // relay derive_mood: <= 33 content, <= 66 okay, else crying (floats compare directly).
    TEST_ASSERT_EQUAL(Mood::Okay, moodFor(33.5));
    TEST_ASSERT_EQUAL(Mood::Crying, moodFor(66.5));
}

// --- clamp ------------------------------------------------------------------

void test_clamp() {
    ASSERT_DBL(0.0, clampLonging(-1.0));
    ASSERT_DBL(100.0, clampLonging(101.0));
    ASSERT_DBL(42.0, clampLonging(42.0));
    ASSERT_DBL(0.0, clampLonging(NAN));
}

void test_effective_never_leaves_range_for_extreme_inputs() {
    PetState s;
    s.storedLonging = 99.0;
    s.lastFedAt = T0;
    ASSERT_DBL(100.0, effectiveLonging(s, T0 + 10LL * 365 * 86400));
    s.storedLonging = -50.0;
    ASSERT_DBL(0.0, effectiveLonging(s, T0));
}

// --- shared vectors (also checked by relay/tests/test_pet_parity.py) ---------

void test_effective_vectors() {
#define PET_EFF(stored, fed, now, expected)                       \
    {                                                             \
        PetState s;                                               \
        s.storedLonging = (stored);                               \
        s.lastFedAt = (fed);                                      \
        ASSERT_NEAR(1e-6, (expected), effectiveLonging(s, (now))); \
    }
#define PET_FEED(...)
#include "vectors.inc"
#undef PET_EFF
#undef PET_FEED
}

void test_feed_vectors() {
#define PET_EFF(...)
#define PET_FEED(stored, fed, start, end, counted, expStored, expFed)         \
    {                                                                          \
        PetState s;                                                            \
        s.storedLonging = (stored);                                            \
        s.lastFedAt = (fed);                                                   \
        TEST_ASSERT_EQUAL((counted) != 0, applyFeeding(s, (start), (end)));    \
        ASSERT_NEAR(1e-6, (expStored), s.storedLonging);         \
        TEST_ASSERT_EQUAL_INT64((expFed), s.lastFedAt);                        \
    }
#include "vectors.inc"
#undef PET_EFF
#undef PET_FEED
}

// --- feeding minimum --------------------------------------------------------

void test_nine_seconds_is_not_a_feeding() {
    PetState s;
    s.storedLonging = 80;
    s.lastFedAt = T0;
    TEST_ASSERT_FALSE(applyFeeding(s, T0 + 100, T0 + 109));
    ASSERT_DBL(80.0, s.storedLonging);
    TEST_ASSERT_EQUAL_INT64(T0, s.lastFedAt);
}

void test_ten_seconds_is_a_feeding() {
    PetState s;
    s.storedLonging = 80;
    s.lastFedAt = T0;
    TEST_ASSERT_TRUE(applyFeeding(s, T0 + 100, T0 + 110));
    TEST_ASSERT_EQUAL_INT64(T0 + 110, s.lastFedAt);
    TEST_ASSERT_TRUE(s.storedLonging < 80.0);
}

void test_unsynced_clock_never_writes_state() {
    PetState s;
    s.storedLonging = 70;
    s.lastFedAt = 0;
    TEST_ASSERT_FALSE(applyFeeding(s, 0, 600));       // 1970
    TEST_ASSERT_FALSE(applyFeeding(s, 5, T0));        // start unsynced
    ASSERT_DBL(70.0, s.storedLonging);
    TEST_ASSERT_EQUAL_INT64(0, s.lastFedAt);
}

// --- convergence ------------------------------------------------------------

void test_two_ends_converge_from_same_stored_fields() {
    // Gadget feeds; the relay copy is the same two fields. A second "front end" that
    // adopts them must report the identical Longing at any later time.
    PetState gadget;
    gadget.storedLonging = 90;
    gadget.lastFedAt = T0;
    TEST_ASSERT_TRUE(applyFeeding(gadget, T0 + 7200, T0 + 7320));

    PetState web;
    web.storedLonging = gadget.storedLonging;  // what GET /state returns
    web.lastFedAt = gadget.lastFedAt;
    for (int64_t dt = 0; dt <= 90000; dt += 4321) {
        const int64_t now = gadget.lastFedAt + dt;
        ASSERT_DBL(effectiveLonging(gadget, now), effectiveLonging(web, now));
    }
}

void test_reconcile_last_write_wins() {
    PetState local, remote;
    local.lastFedAt = T0 + 10;
    remote.lastFedAt = T0;
    TEST_ASSERT_EQUAL(SyncAction::PushLocal, reconcile(local, remote));
    remote.lastFedAt = T0 + 20;
    TEST_ASSERT_EQUAL(SyncAction::AdoptRemote, reconcile(local, remote));
    remote.lastFedAt = local.lastFedAt;  // tie -> relay wins
    TEST_ASSERT_EQUAL(SyncAction::AdoptRemote, reconcile(local, remote));
}

void test_is_postable() {
    PetState s;
    s.lastFedAt = T0;
    TEST_ASSERT_TRUE(isPostable(s, T0));
    TEST_ASSERT_TRUE(isPostable(s, T0 + 28LL * 86400));
    TEST_ASSERT_FALSE(isPostable(s, T0 + 30LL * 86400));  // relay would 400
    TEST_ASSERT_FALSE(isPostable(s, T0 - 1));             // future
    TEST_ASSERT_FALSE(isPostable(s, 1000));               // clock unsynced
    s.lastFedAt = 0;
    TEST_ASSERT_FALSE(isPostable(s, T0));
}

// --- mood edge detector -----------------------------------------------------

void test_mood_tracker_reports_only_changes() {
    MoodTracker t;
    Mood m;
    TEST_ASSERT_TRUE(t.update(50, m));  // first observation: draw the first face
    TEST_ASSERT_EQUAL(Mood::Okay, m);
    TEST_ASSERT_FALSE(t.update(50.1, m));
    TEST_ASSERT_FALSE(t.update(66, m));  // still Okay at the edge
    TEST_ASSERT_TRUE(t.update(67, m));
    TEST_ASSERT_EQUAL(Mood::Crying, m);
    TEST_ASSERT_FALSE(t.update(99, m));
    TEST_ASSERT_FALSE(t.update(100, m));
    TEST_ASSERT_TRUE(t.update(20, m));
    TEST_ASSERT_EQUAL(Mood::Content, m);
    TEST_ASSERT_FALSE(t.update(21, m));
}

// --- ISO 8601 ---------------------------------------------------------------

void test_iso_known_values() {
    int64_t e = -1;
    TEST_ASSERT_TRUE(isoToEpoch("1970-01-01T00:00:00Z", e));
    TEST_ASSERT_EQUAL_INT64(0, e);
    TEST_ASSERT_TRUE(isoToEpoch("2026-11-25T10:30:00Z", e));
    TEST_ASSERT_EQUAL_INT64(1795602600, e);
    TEST_ASSERT_TRUE(isoToEpoch("2028-02-29T23:59:59Z", e));  // leap day
    TEST_ASSERT_EQUAL_INT64(1835481599, e);
    TEST_ASSERT_TRUE(isoToEpoch("2000-03-01T00:00:00Z", e));
    TEST_ASSERT_EQUAL_INT64(951868800, e);
    TEST_ASSERT_TRUE(isoToEpoch("2038-01-19T03:14:08Z", e));  // past 32-bit time_t
    TEST_ASSERT_EQUAL_INT64(2147483648LL, e);
}

void test_iso_accepts_relay_and_js_forms() {
    int64_t e = 0;
    TEST_ASSERT_TRUE(isoToEpoch("2026-11-25T10:30:00+00:00", e));
    TEST_ASSERT_EQUAL_INT64(1795602600, e);
    TEST_ASSERT_TRUE(isoToEpoch("2026-11-25T10:30:00.123Z", e));  // JS toISOString
    TEST_ASSERT_EQUAL_INT64(1795602600, e);
    TEST_ASSERT_TRUE(isoToEpoch("2026-11-25T10:30:00.123456+00:00", e));  // Python isoformat
    TEST_ASSERT_EQUAL_INT64(1795602600, e);
}

void test_iso_rejects_garbage() {
    int64_t e = 7;
    TEST_ASSERT_FALSE(isoToEpoch(nullptr, e));
    TEST_ASSERT_FALSE(isoToEpoch("", e));
    TEST_ASSERT_FALSE(isoToEpoch("2026-11-25T10:30:00", e));        // no zone
    TEST_ASSERT_FALSE(isoToEpoch("2026-11-25T10:30:00+08:00", e));  // not UTC
    TEST_ASSERT_FALSE(isoToEpoch("2026-11-25 10:30:00Z", e));
    TEST_ASSERT_FALSE(isoToEpoch("2026-02-30T00:00:00Z", e));       // no such day
    TEST_ASSERT_FALSE(isoToEpoch("2027-02-29T00:00:00Z", e));       // not a leap year
    TEST_ASSERT_FALSE(isoToEpoch("2026-13-01T00:00:00Z", e));
    TEST_ASSERT_FALSE(isoToEpoch("2026-11-25T24:00:00Z", e));
    TEST_ASSERT_FALSE(isoToEpoch("2026-11-25T10:30:00Zjunk", e));
    TEST_ASSERT_FALSE(isoToEpoch("2026-11-25T10:30:00.Z", e));
    TEST_ASSERT_EQUAL_INT64(7, e);  // untouched on failure
}

void test_iso_round_trip() {
    char buf[24];
    TEST_ASSERT_TRUE(epochToIso(1795602600, buf, sizeof(buf)));
    TEST_ASSERT_EQUAL_STRING("2026-11-25T10:30:00Z", buf);
    TEST_ASSERT_TRUE(epochToIso(0, buf, sizeof(buf)));
    TEST_ASSERT_EQUAL_STRING("1970-01-01T00:00:00Z", buf);
    TEST_ASSERT_FALSE(epochToIso(T0, buf, 20));  // buffer too small

    for (int64_t e = 0; e < 4102444800LL; e += 7919LL * 3607) {  // sweep 1970..2100
        int64_t back = -1;
        TEST_ASSERT_TRUE(epochToIso(e, buf, sizeof(buf)));
        TEST_ASSERT_TRUE(isoToEpoch(buf, back));
        TEST_ASSERT_EQUAL_INT64(e, back);
    }
}

int main(int, char**) {
    UNITY_BEGIN();
    RUN_TEST(test_mood_boundaries);
    RUN_TEST(test_mood_between_integers_matches_relay);
    RUN_TEST(test_clamp);
    RUN_TEST(test_effective_never_leaves_range_for_extreme_inputs);
    RUN_TEST(test_effective_vectors);
    RUN_TEST(test_feed_vectors);
    RUN_TEST(test_nine_seconds_is_not_a_feeding);
    RUN_TEST(test_ten_seconds_is_a_feeding);
    RUN_TEST(test_unsynced_clock_never_writes_state);
    RUN_TEST(test_two_ends_converge_from_same_stored_fields);
    RUN_TEST(test_reconcile_last_write_wins);
    RUN_TEST(test_is_postable);
    RUN_TEST(test_mood_tracker_reports_only_changes);
    RUN_TEST(test_iso_known_values);
    RUN_TEST(test_iso_accepts_relay_and_js_forms);
    RUN_TEST(test_iso_rejects_garbage);
    RUN_TEST(test_iso_round_trip);
    return UNITY_END();
}
