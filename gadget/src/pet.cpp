#include "pet.h"

namespace pet {

const char* moodName(Mood m) {
    switch (m) {
        case Mood::Content: return "content";
        case Mood::Okay: return "okay";
        case Mood::Crying: return "crying";
    }
    return "okay";
}

double clampLonging(double v) {
    if (v != v) return kLongingMin;  // NaN
    if (v < kLongingMin) return kLongingMin;
    if (v > kLongingMax) return kLongingMax;
    return v;
}

bool hasValidClock(int64_t nowEpoch) { return nowEpoch >= kMinValidEpoch; }

Mood moodFor(double longing) {
    // Same comparisons as relay/ghost_state.py derive_mood.
    if (longing <= kContentMax) return Mood::Content;
    if (longing <= kOkayMax) return Mood::Okay;
    return Mood::Crying;
}

double effectiveLonging(const PetState& s, int64_t nowEpoch) {
    const double stored = clampLonging(s.storedLonging);
    if (s.lastFedAt <= 0 || !hasValidClock(nowEpoch)) return stored;
    int64_t elapsed = nowEpoch - s.lastFedAt;
    if (elapsed < 0) elapsed = 0;
    return clampLonging(stored + kRisePerHour * (static_cast<double>(elapsed) / 3600.0));
}

bool applyFeeding(PetState& s, int64_t startEpoch, int64_t endEpoch) {
    if (!hasValidClock(startEpoch) || !hasValidClock(endEpoch)) return false;
    if (endEpoch < startEpoch) return false;
    const int64_t duration = endEpoch - startEpoch;
    if (duration < kMinFeedingSeconds) return false;
    if (endEpoch < s.lastFedAt) return false;

    const double minutes = static_cast<double>(duration) / 60.0;
    s.storedLonging = clampLonging(effectiveLonging(s, endEpoch) - kFallPerMinute * minutes);
    s.lastFedAt = endEpoch;
    return true;
}

SyncAction reconcile(const PetState& local, const PetState& remote) {
    return (remote.lastFedAt >= local.lastFedAt) ? SyncAction::AdoptRemote : SyncAction::PushLocal;
}

bool isPostable(const PetState& s, int64_t nowEpoch) {
    if (!hasValidClock(nowEpoch)) return false;
    if (s.lastFedAt <= 0) return false;
    if (s.lastFedAt > nowEpoch) return false;
    return (nowEpoch - s.lastFedAt) <= kMaxPostAgeSeconds;
}

PetState sanitized(PetState s) {
    s.storedLonging = clampLonging(s.storedLonging);
    if (s.lastFedAt < 0) s.lastFedAt = 0;
    return s;
}

// --- ISO 8601 <-> epoch (Howard Hinnant's civil-date algorithms) --------------

static int64_t daysFromCivil(int64_t y, int m, int d) {
    y -= (m <= 2);
    const int64_t era = (y >= 0 ? y : y - 399) / 400;
    const int64_t yoe = y - era * 400;
    const int64_t mp = (m + (m > 2 ? -3 : 9));
    const int64_t doy = (153 * mp + 2) / 5 + d - 1;
    const int64_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

static void civilFromDays(int64_t z, int64_t& y, int& m, int& d) {
    z += 719468;
    const int64_t era = (z >= 0 ? z : z - 146096) / 146097;
    const int64_t doe = z - era * 146097;
    const int64_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    y = yoe + era * 400;
    const int64_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    const int64_t mp = (5 * doy + 2) / 153;
    d = static_cast<int>(doy - (153 * mp + 2) / 5 + 1);
    m = static_cast<int>(mp < 10 ? mp + 3 : mp - 9);
    y += (m <= 2);
}

static bool isLeap(int64_t y) { return (y % 4 == 0 && y % 100 != 0) || (y % 400 == 0); }

static int daysInMonth(int64_t y, int m) {
    static const int kDays[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    return (m == 2 && isLeap(y)) ? 29 : kDays[m - 1];
}

// Reads exactly `n` digits at p; advances p. Returns false on any non-digit.
static bool readDigits(const char*& p, int n, int& out) {
    int v = 0;
    for (int i = 0; i < n; ++i) {
        if (p[i] < '0' || p[i] > '9') return false;
        v = v * 10 + (p[i] - '0');
    }
    p += n;
    out = v;
    return true;
}

static bool expectChar(const char*& p, char c) {
    if (*p != c) return false;
    ++p;
    return true;
}

bool isoToEpoch(const char* iso, int64_t& outEpoch) {
    if (!iso) return false;
    const char* p = iso;
    int Y, M, D, h, mi, s;
    if (!readDigits(p, 4, Y) || !expectChar(p, '-') || !readDigits(p, 2, M) || !expectChar(p, '-') ||
        !readDigits(p, 2, D) || !expectChar(p, 'T') || !readDigits(p, 2, h) || !expectChar(p, ':') ||
        !readDigits(p, 2, mi) || !expectChar(p, ':') || !readDigits(p, 2, s)) {
        return false;
    }
    if (*p == '.') {  // fractional seconds: require >=1 digit, ignore the value
        ++p;
        if (*p < '0' || *p > '9') return false;
        while (*p >= '0' && *p <= '9') ++p;
    }
    if (*p == 'Z') {
        ++p;
    } else if (p[0] == '+' && p[1] == '0' && p[2] == '0' && p[3] == ':' && p[4] == '0' && p[5] == '0') {
        p += 6;
    } else {
        return false;
    }
    if (*p != '\0') return false;

    if (M < 1 || M > 12 || D < 1 || D > daysInMonth(Y, M) || h > 23 || mi > 59 || s > 59) return false;
    outEpoch = daysFromCivil(Y, M, D) * 86400LL + h * 3600 + mi * 60 + s;
    return true;
}

bool epochToIso(int64_t epoch, char* buf, unsigned bufLen) {
    if (!buf || bufLen < 21 || epoch < 0) return false;
    int64_t days = epoch / 86400;
    int64_t rem = epoch % 86400;
    int64_t y;
    int m, d;
    civilFromDays(days, y, m, d);
    if (y < 0 || y > 9999) return false;
    const int h = static_cast<int>(rem / 3600);
    const int mi = static_cast<int>((rem % 3600) / 60);
    const int s = static_cast<int>(rem % 60);

    auto put2 = [](char* o, int v) {
        o[0] = static_cast<char>('0' + v / 10);
        o[1] = static_cast<char>('0' + v % 10);
    };
    const int yi = static_cast<int>(y);
    buf[0] = static_cast<char>('0' + yi / 1000);
    buf[1] = static_cast<char>('0' + (yi / 100) % 10);
    buf[2] = static_cast<char>('0' + (yi / 10) % 10);
    buf[3] = static_cast<char>('0' + yi % 10);
    buf[4] = '-';
    put2(buf + 5, m);
    buf[7] = '-';
    put2(buf + 8, d);
    buf[10] = 'T';
    put2(buf + 11, h);
    buf[13] = ':';
    put2(buf + 14, mi);
    buf[16] = ':';
    put2(buf + 17, s);
    buf[19] = 'Z';
    buf[20] = '\0';
    return true;
}

bool MoodTracker::update(double longing, Mood& outMood) {
    const Mood now = moodFor(longing);
    outMood = now;
    if (_has && now == _mood) return false;
    _has = true;
    _mood = now;
    return true;
}

}  // namespace pet
