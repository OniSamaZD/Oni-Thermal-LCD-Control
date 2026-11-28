import unittest

from thermalright_lcd.sensors import (Aida64Provider, AfterburnerProvider, CachedSensorService,
                                      HwinfoProvider, NativeBasicProvider, RtssProvider,
                                      WindowsStorageProvider)


class WindowsStorageTests(unittest.TestCase):
    def test_standard_registry_has_hwinfoplus_ten_distinct_sources(self):
        service = CachedSensorService((HwinfoProvider(), AfterburnerProvider(), RtssProvider(),
                                       Aida64Provider(), NativeBasicProvider()))
        names = [provider.name for provider in service.manager.providers]
        self.assertEqual(len(names), 11)
        self.assertEqual(len(set(names)), 11)
        service.close()

    def test_real_fields_stable_ids_and_bounded_polls(self):
        class Reader:
            calls = 0
            def read(self):
                self.calls += 1
                return [{"DeviceId": "2", "Temperature": 39, "Wear": 18,
                         "PowerOnHours": 1000, "ReadErrorsUncorrected": None}]

        reader = Reader()
        provider = WindowsStorageProvider(reader)
        first = provider.poll()
        second = provider.poll()
        self.assertEqual(reader.calls, 1)
        self.assertEqual(first, second)
        self.assertEqual({value.id for value in first},
                         {"disk.2.temperature", "disk.2.wear", "disk.2.power_on_hours"})
        self.assertEqual({value.unit for value in first}, {"°C", "%", "h"})

    def test_absent_values_are_not_fabricated(self):
        class Reader:
            def read(self):
                return [{"DeviceId": "3", "Temperature": None, "Wear": 200},
                        {"DeviceId": "", "Temperature": 40}]

        self.assertEqual(WindowsStorageProvider(Reader()).poll(), ())

    def test_disconnected_source_is_safe(self):
        class Reader:
            def read(self): raise FileNotFoundError("namespace missing")

        provider = WindowsStorageProvider(Reader())
        self.assertEqual(provider.poll(), ())
        self.assertFalse(provider.status.available)


if __name__ == "__main__":
    unittest.main()
