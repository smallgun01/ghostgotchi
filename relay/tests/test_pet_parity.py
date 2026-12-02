"""
Parity between the gadget pet state machine (C++) and the relay (Python).

Reads gadget/src/pet_config.h and gadget/test/test_pet/vectors.inc (the same files the
C++ tests use), so the constants and the formula cannot drift silently.

Run: python -m unittest relay.tests.test_pet_parity -v
"""
from __future__ import annotations

import re
import unittest
from datetime import datetime, timezone
from pathlib import Path

from relay.ghost_state import _validate_timestamp, derive_mood

ROOT = Path(__file__).resolve().parents[2]
CONFIG_H = ROOT / "gadget" / "src" / "pet_config.h"
VECTORS = ROOT / "gadget" / "test" / "test_pet" / "vectors.inc"


def _load_config() -> dict[str, float]:
    text = CONFIG_H.read_text(encoding="utf-8")
    out: dict[str, float] = {}
    pattern = r"^constexpr\s+\w+\s+(k\w+)\s*=\s*(-?[\d.]+)\s*;"
    for name, value in re.findall(pattern, text, flags=re.M):
        out[name] = float(value)
    return out


CFG = _load_config()


def clamp(v: float) -> float:
    return max(CFG["kLongingMin"], min(CFG["kLongingMax"], v))


def moods_cpp(longing: float) -> str:
    """Python twin of pet::moodFor, built from the C++ header's constants."""
    if longing <= CFG["kContentMax"]:
        return "content"
    if longing <= CFG["kOkayMax"]:
        return "okay"
    return "crying"


def effective(stored: float, fed: int, now: int) -> float:
    stored = clamp(stored)
    if fed <= 0 or now < CFG["kMinValidEpoch"]:
        return stored
    elapsed = max(0, now - fed)
    return clamp(stored + CFG["kRisePerHour"] * elapsed / 3600.0)


def apply_feeding(stored: float, fed: int, start: int, end: int):
    """Returns (counted, stored, fed)."""
    min_epoch = CFG["kMinValidEpoch"]
    if start < min_epoch or end < min_epoch or end < start:
        return False, stored, fed
    duration = end - start
    if duration < CFG["kMinFeedingSeconds"] or end < fed:
        return False, stored, fed
    new_stored = clamp(effective(stored, fed, end) - CFG["kFallPerMinute"] * duration / 60.0)
    return True, new_stored, end


def _vectors(name: str) -> list[list[float]]:
    text = VECTORS.read_text(encoding="utf-8")
    rows = []
    for args in re.findall(rf"^{name}\(([^)]*)\)\s*$", text, flags=re.M):
        rows.append([float(x) for x in args.split(",")])
    return rows


class TestConfigParsed(unittest.TestCase):
    def test_constants_found(self):
        for key in (
            "kRisePerHour", "kFallPerMinute", "kMinFeedingSeconds",
            "kContentMax", "kOkayMax", "kLongingMin", "kLongingMax", "kMinValidEpoch",
        ):
            self.assertIn(key, CFG)
        self.assertEqual(CFG["kMinFeedingSeconds"], 10)
        self.assertEqual(CFG["kLongingMin"], 0)
        self.assertEqual(CFG["kLongingMax"], 100)


class TestMoodParity(unittest.TestCase):
    def test_thresholds_match_relay_derive_mood(self):
        # Integers and half-steps around both thresholds, plus the extremes.
        samples = [0, 1, 32.9, 33, 33.0001, 33.5, 34, 50, 65.9, 66, 66.0001, 66.5, 67, 99, 100]
        for v in samples:
            self.assertEqual(moods_cpp(v), derive_mood(v), f"longing={v}")

    def test_dense_sweep(self):
        for i in range(0, 1001):
            v = i / 10.0
            self.assertEqual(moods_cpp(v), derive_mood(v), f"longing={v}")


class TestSharedVectors(unittest.TestCase):
    def test_vectors_present(self):
        self.assertGreaterEqual(len(_vectors("PET_EFF")), 5)
        self.assertGreaterEqual(len(_vectors("PET_FEED")), 5)

    def test_effective_vectors(self):
        for stored, fed, now, expected in _vectors("PET_EFF"):
            got = effective(stored, int(fed), int(now))
            self.assertAlmostEqual(got, expected, places=6, msg=f"{stored},{fed},{now}")

    def test_feed_vectors(self):
        for stored, fed, start, end, counted, exp_stored, exp_fed in _vectors("PET_FEED"):
            ok, new_stored, new_fed = apply_feeding(stored, int(fed), int(start), int(end))
            msg = f"{stored},{fed},{start},{end}"
            self.assertEqual(ok, bool(counted), msg)
            self.assertAlmostEqual(new_stored, exp_stored, places=6, msg=msg)
            self.assertEqual(new_fed, int(exp_fed), msg)

    def test_effective_stays_in_range(self):
        for stored in (-10.0, 0.0, 61.5, 100.0, 250.0):
            for dt in range(-5000, 400000, 777):
                v = effective(stored, 1790000000, 1790000000 + dt)
                self.assertTrue(0.0 <= v <= 100.0, f"{stored},{dt} -> {v}")


class TestRelayAcceptsDeviceTimestamps(unittest.TestCase):
    def test_device_format_passes_relay_validation(self):
        # Device epochToIso format: YYYY-MM-DDTHH:MM:SSZ
        now = int(datetime.now(timezone.utc).timestamp())
        iso = datetime.fromtimestamp(now - 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        _validate_timestamp(iso)  # must not raise

    def test_post_age_limit_is_inside_relay_limit(self):
        self.assertLess(CFG["kMaxPostAgeSeconds"], 30 * 24 * 3600)


if __name__ == "__main__":
    unittest.main()
