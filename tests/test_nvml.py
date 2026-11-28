import unittest

from thermalright_lcd.sensors import (Aida64Provider, AfterburnerProvider, CachedSensorService,
                                      HwinfoProvider, NativeBasicProvider, NvmlProvider, RtssProvider)


class NvmlProviderTests(unittest.TestCase):
    def test_production_service_registers_nvml_without_changing_custom_sets(self):
        production = CachedSensorService((HwinfoProvider(), AfterburnerProvider(), RtssProvider(),
                                          Aida64Provider(), NativeBasicProvider()))
        self.assertIn("NVIDIA NVML", [provider.name for provider in production.manager.providers])
        custom = CachedSensorService((HwinfoProvider(),))
        self.assertEqual(len(custom.manager.providers), 1)

    def test_injected_readings_keep_units_identity_and_real_values(self):
        class Reader:
            def read(self):
                return [
                    {"id": "gpu.0.gpu.temperature", "name": "GPU Temperature", "category": "GPU A",
                     "unit": "°C", "value": 46, "canonical_key": "gpu.temperature"},
                    {"id": "gpu.0.gpu.memory_used", "name": "VRAM Used", "category": "GPU A",
                     "unit": "GB", "value": 8.25, "canonical_key": "gpu.memory_used"},
                ]
            def close(self): pass
        provider = NvmlProvider(Reader())
        values = provider.poll()
        self.assertEqual([(value.value, value.unit) for value in values], [(46, "°C"), (8.25, "GB")])
        self.assertTrue(all(value.provider == "NVIDIA NVML" for value in values))
        self.assertTrue(provider.status.available)
        self.assertEqual(provider.status.values_read, 2)

    def test_missing_driver_does_not_invent_readings(self):
        class Reader:
            def read(self): raise FileNotFoundError("driver absent")
            def close(self): pass
        provider = NvmlProvider(Reader())
        self.assertEqual(provider.poll(), ())
        self.assertFalse(provider.status.available)
        self.assertEqual(provider.status.values_read, 0)


if __name__ == "__main__":
    unittest.main()
