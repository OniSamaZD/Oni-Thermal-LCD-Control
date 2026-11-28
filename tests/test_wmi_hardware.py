import unittest

from thermalright_lcd.sensors import LibreHardwareMonitorProvider, OpenHardwareMonitorProvider


class WmiHardwareProviderTests(unittest.TestCase):
    def test_both_namespaces_keep_identity_and_reject_missing_nonfinite_values(self):
        class Reader:
            def read(self):
                return [
                    {"Identifier": "/gpu/0/temperature/0", "Name": "GPU Core", "SensorType": "Temperature",
                     "Parent": "/gpu/0", "Value": 43.5},
                    {"Identifier": "/gpu/0/load/0", "Name": "GPU Load", "SensorType": "Load",
                     "Parent": "/gpu/0", "Value": float("nan")},
                    {"Identifier": "/gpu/0/fan/0", "Name": "GPU Fan", "SensorType": "Fan",
                     "Parent": "/gpu/0", "Value": None},
                ]
        for cls in (LibreHardwareMonitorProvider, OpenHardwareMonitorProvider):
            with self.subTest(cls=cls):
                provider = cls(Reader())
                values = provider.poll()
                self.assertEqual(len(values), 1)
                self.assertEqual(values[0].id, "/gpu/0/temperature/0")
                self.assertEqual((values[0].value, values[0].unit), (43.5, "°C"))
                self.assertEqual(values[0].provider, cls.name)

    def test_missing_namespace_is_unavailable_not_zero(self):
        class Missing:
            def read(self): raise FileNotFoundError("namespace absent")
        provider = LibreHardwareMonitorProvider(Missing())
        self.assertEqual(provider.poll(), ())
        self.assertFalse(provider.status.available)
        self.assertEqual(provider.status.values_read, 0)


if __name__ == "__main__":
    unittest.main()
