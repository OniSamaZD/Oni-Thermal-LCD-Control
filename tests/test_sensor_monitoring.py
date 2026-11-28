import unittest

from thermalright_lcd.sensor_monitoring import SensorHistory
from thermalright_lcd.sensors.models import SensorDefinition, SensorValue


class SensorHistoryTests(unittest.TestCase):
    def reading(self, key, value, stamp):
        return SensorValue(SensorDefinition(key, "HWiNFO", key, unit="°C"), value, stamp)

    def test_selected_only_bounded_and_once_per_snapshot(self):
        history = SensorHistory(capacity=3, max_sensors=2)
        history.select(("HWiNFO:cpu", "HWiNFO:gpu", "HWiNFO:extra"))
        self.assertEqual(history.selected, ("HWiNFO:cpu", "HWiNFO:gpu"))
        for stamp in range(1, 6):
            values = (self.reading("cpu", stamp, stamp), self.reading("gpu", stamp + 10, stamp),
                      self.reading("extra", 99, stamp))
            history.append(values, stamp)
            self.assertFalse(history.append(values, stamp))
        self.assertEqual(history.sample_count, 6)
        self.assertEqual([value for _, value in history.samples("HWiNFO:cpu", now=5, seconds=60)], [3, 4, 5])
        self.assertEqual(history.samples("HWiNFO:extra", now=5, seconds=60), ())

    def test_stale_missing_non_numeric_and_windowed_statistics(self):
        history = SensorHistory(capacity=10)
        history.select(("HWiNFO:cpu",))
        history.append((self.reading("cpu", 10, 1),), 1)
        history.append((self.reading("cpu", "bad", 2),), 2)
        history.append((self.reading("cpu", 20, 3),), 3)
        history.append((self.reading("cpu", 30, -100),), 4)
        result = history.stats("HWiNFO:cpu", now=3, seconds=2)
        self.assertEqual((result.minimum, result.maximum, result.average, result.count), (10, 20, 15, 2))
        self.assertEqual(history.stats("HWiNFO:missing", now=3, seconds=60).count, 0)


if __name__ == "__main__":
    unittest.main()
