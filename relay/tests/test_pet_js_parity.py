"""
Parity between the web twin's pet.js constants and the gadget pet machine.

Node is not guaranteed in this repo, so this test does not execute JavaScript.
It parses web/pet.js's CONFIG object, checks it against gadget/src/pet_config.h,
then re-runs the SAME vectors.inc cases the C++ tests use with those parsed
values. If the JS constants or the shared formula drift, this fails.

The browser-side PetStore/localStorage/fetch behaviour is covered by the
manual checks in README.md (web twin section).

Run: python -m unittest relay.tests.test_pet_js_parity -v
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_H = ROOT / "gadget" / "src" / "pet_config.h"
PET_JS = ROOT / "web" / "pet.js"
VECTORS = ROOT / "gadget" / "test" / "test_pet" / "vectors.inc"


def _load_cpp_config() -> dict[str, float]:
    text = CONFIG_H.read_text(encoding="utf-8")
    pattern = r"^constexpr\s+\w+\s+(k\w+)\s*=\s*(-?[\d.]+)\s*;"
    return {name: float(value) for name, value in re.findall(pattern, text, flags=re.M)}


def _load_js_config() -> dict[str, float]:
    text = PET_JS.read_text(encoding="utf-8")
    match = re.search(r"var\s+CONFIG\s*=\s*\{(.*?)\}\s*;", text, flags=re.S)
    if match is None:
        raise AssertionError("web/pet.js has no CONFIG object")
    return {
        name: float(value)
        for name, value in re.findall(r"(\w+)\s*:\s*(-?[\d.]+)", match.group(1))
    }


CPP = _load_cpp_config()
JS = _load_js_config()

# JS CONFIG key -> pet_config.h constant name.
SHARED = {
    "risePerHour": "kRisePerHour",
    "fallPerMinute": "kFallPerMinute",
    "minFeedingSeconds": "kMinFeedingSeconds",
    "contentMax": "kContentMax",
    "okayMax": "kOkayMax",
    "longingMin": "kLongingMin",
    "longingMax": "kLongingMax",
    "defaultLonging": "kDefaultLonging",
    "minValidEpoch": "kMinValidEpoch",
    "maxPostAgeSeconds": "kMaxPostAgeSeconds",
}


def clamp(value: float) -> float:
    if value != value:  # NaN -> min, like pet::clampLonging
        return JS["longingMin"]
    return max(JS["longingMin"], min(JS["longingMax"], value))


def mood_for(longing: float) -> str:
    if longing <= JS["contentMax"]:
        return "content"
    if longing <= JS["okayMax"]:
        return "okay"
    return "crying"


def effective(stored: float, fed: int, now: int) -> float:
    stored = clamp(stored)
    if fed <= 0 or now < JS["minValidEpoch"]:
        return stored
    elapsed = max(0, now - fed)
    return clamp(stored + JS["risePerHour"] * elapsed / 3600.0)


def apply_feeding(stored: float, fed: int, start: int, end: int):
    """Returns (counted, stored, fed), mirroring pet::applyFeeding."""
    if start < JS["minValidEpoch"] or end < JS["minValidEpoch"] or end < start:
        return False, stored, fed
    duration = end - start
    if duration < JS["minFeedingSeconds"] or end < fed:
        return False, stored, fed
    new_stored = clamp(effective(stored, fed, end) - JS["fallPerMinute"] * duration / 60.0)
    return True, new_stored, end


def _vectors(name: str) -> list[list[float]]:
    text = VECTORS.read_text(encoding="utf-8")
    return [
        [float(value) for value in args.split(",")]
        for args in re.findall(rf"^{name}\(([^)]*)\)\s*$", text, flags=re.M)
    ]


class TestJsConstantsMatchCpp(unittest.TestCase):
    def test_all_shared_constants_present_and_equal(self):
        for js_name, cpp_name in SHARED.items():
            self.assertIn(js_name, JS, f"web/pet.js CONFIG missing {js_name}")
            self.assertIn(cpp_name, CPP, f"pet_config.h missing {cpp_name}")
            self.assertAlmostEqual(
                JS[js_name], CPP[cpp_name], places=9,
                msg=f"{js_name} != {cpp_name}",
            )

    def test_pet_js_exposes_shared_api(self):
        text = PET_JS.read_text(encoding="utf-8")
        for symbol in (
            "effectiveLonging", "applyFeeding", "reconcile", "moodFor",
            "isoToEpoch", "epochToIso", "PetStore", "ghostgotchi.pet.v1",
            "/web/state",
        ):
            self.assertIn(symbol, text)


class TestSharedVectorsWithJsConstants(unittest.TestCase):
    def test_vectors_present(self):
        self.assertGreaterEqual(len(_vectors("PET_EFF")), 5)
        self.assertGreaterEqual(len(_vectors("PET_FEED")), 5)

    def test_effective_vectors(self):
        for stored, fed, now, expected in _vectors("PET_EFF"):
            got = effective(stored, int(fed), int(now))
            self.assertAlmostEqual(got, expected, places=6, msg=f"{stored},{fed},{now}")

    def test_feed_vectors(self):
        for stored, fed, start, end, counted, exp_stored, exp_fed in _vectors("PET_FEED"):
            ok, new_stored, new_fed = apply_feeding(
                stored, int(fed), int(start), int(end)
            )
            msg = f"{stored},{fed},{start},{end}"
            self.assertEqual(ok, bool(counted), msg)
            self.assertAlmostEqual(new_stored, exp_stored, places=6, msg=msg)
            self.assertEqual(new_fed, int(exp_fed), msg)

    def test_mood_thresholds_match_relay(self):
        from relay.ghost_state import derive_mood

        for i in range(0, 1001):
            value = i / 10.0
            self.assertEqual(mood_for(value), derive_mood(value), f"longing={value}")


if __name__ == "__main__":
    unittest.main()