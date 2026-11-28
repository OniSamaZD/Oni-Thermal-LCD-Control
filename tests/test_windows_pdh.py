import unittest

from thermalright_lcd.sensors import WindowsPdhProvider


class WindowsPdhTests(unittest.TestCase):
    def test_injected_counter_readings(self):
        class Reader:
            def read(self):
                return [{"id": "cpu.usage", "name": "CPU Utilization", "category": "CPU",
                         "unit": "%", "canonical_key": "cpu.usage", "value": 23.5}]
            def close(self): pass

        provider = WindowsPdhProvider(Reader())
        values = provider.poll()
        self.assertEqual(len(values), 1)
        self.assertEqual(values[0].value, 23.5)
        self.assertEqual(values[0].definition.qualified_id, "Windows PDH:cpu.usage")

    def test_unavailable_counters_do_not_create_values(self):
        class Reader:
            def read(self): raise FileNotFoundError("counter unavailable")
            def close(self): pass

        provider = WindowsPdhProvider(Reader())
        self.assertEqual(provider.poll(), ())
        self.assertFalse(provider.status.available)


if __name__ == "__main__":
    unittest.main()
