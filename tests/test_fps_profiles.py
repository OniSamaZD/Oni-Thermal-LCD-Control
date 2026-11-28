import unittest

from thermalright_lcd import fps_profiles
from thermalright_lcd.output_rate import resolve_output_rate


class FpsProfileTests(unittest.TestCase):
    def test_presets_never_exceed_the_measured_ceiling_of_each_panel(self):
        for device_id in ("0416:5408", "0416:5302"):
            for quality in ("Quality", "Balanced", "Performance", "Extreme FPS"):
                ceiling = fps_profiles.measured_ceiling(device_id, quality)
                for choice in fps_profiles.choices(device_id, quality):
                    self.assertEqual(choice.verified, choice.label not in fps_profiles.LOW_RATE_LABELS or choice.label in fps_profiles.VERIFIED_LOW_RATES[device_id])
                    if choice.label not in (fps_profiles.AUTO_LABEL,) + fps_profiles.LOW_RATE_LABELS: self.assertLessEqual(float(choice.label), ceiling + .05, (device_id, quality, choice))
                    resolve_output_rate(choice.label, device_id, animated=True, quality_profile=quality)   # every label stays loadable

    def test_measured_values_match_the_physical_records(self):
        self.assertAlmostEqual(fps_profiles.measured_ceiling("0416:5408", "Balanced"), 42.4, places=2)
        self.assertAlmostEqual(fps_profiles.measured_ceiling("0416:5302", "Extreme FPS"), 52.8, places=2)
        self.assertAlmostEqual(fps_profiles.measured_ceiling("0416:5302", "Balanced"), 34.0, places=2)
        self.assertIn("40", [c.label for c in fps_profiles.choices("0416:5302", "Performance")]); self.assertNotIn("50", [c.label for c in fps_profiles.choices("0416:5302", "Performance")])
        labels = [c.label for c in fps_profiles.choices("0416:5408", "Balanced")]
        self.assertNotIn("50", labels); self.assertNotIn("60", labels); self.assertIn("40", labels)
        self.assertIn("50", [c.label for c in fps_profiles.choices("0416:5302", "Extreme FPS")])
        self.assertNotIn("40", [c.label for c in fps_profiles.choices("0416:5302", "Balanced")])
        self.assertLess(fps_profiles.UNSTABLE_AT_OR_BELOW_FPS, fps_profiles.STABLE_STATIC_FLOOR_FPS)

    def test_a_saved_target_above_the_ceiling_is_kept_but_marked_unverified(self):
        extra = [c for c in fps_profiles.choices("0416:5408", "Balanced", "60") if c.label == "60"]
        self.assertEqual(len(extra), 1); self.assertFalse(extra[0].verified); self.assertIn("above measured max", extra[0].text)

    def test_low_rate_labels_resolve_to_one_and_two_fps(self):
        self.assertEqual(resolve_output_rate("1 FPS", "0416:5408", animated=True).fps, 1.0)
        self.assertEqual(resolve_output_rate("2 FPS", "0416:5302", animated=True).fps, 2.0)
        self.assertEqual([c.label for c in fps_profiles.choices("0416:5408", "Balanced")][1:3], ["1 FPS", "2 FPS"])

    def test_low_rates_are_verified_only_where_physically_tested(self):
        for device_id in ("0416:5408", "0416:5302"):
            low = [c for c in fps_profiles.choices(device_id, "Balanced") if c.label in fps_profiles.LOW_RATE_LABELS]
            self.assertEqual([c.label for c in low], ["1 FPS", "2 FPS"]); self.assertTrue(all(c.verified for c in low))
        unknown = [c.label for c in fps_profiles.choices("0416:9999", "Balanced")]
        self.assertNotIn("1 FPS", unknown)   # an unreviewed panel never gets the low-rate presets

    def test_summary_keeps_target_measured_and_panel_max_apart(self):
        line = fps_profiles.rate_summary("0416:5302", "Balanced", "30", 29.7, True)
        self.assertIn("Target 30 FPS", line); self.assertIn("Measured 29.7 FPS", line); self.assertIn("Panel max ~34.0 FPS (measured, Balanced)", line)
        self.assertIn("Measured —", fps_profiles.rate_summary("0416:5408", "Balanced", "Auto (Recommended)", 0.0, False))


if __name__ == "__main__":
    unittest.main()
