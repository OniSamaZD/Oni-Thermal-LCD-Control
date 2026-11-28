import unittest

from thermalright_lcd.sensors import (CachedSensorService, MissingSoftwareError,
                                      SensorDefinition, SensorProvider, SensorValue,
                                      UnsupportedHardwareError)


class _ChangeableProvider(SensorProvider):
    name = "Fixture source"

    def __init__(self):
        super().__init__()
        self.state = "missing"
        self.closed = False

    def _read_values(self):
        if self.state == "missing":
            raise MissingSoftwareError("package absent")
        if self.state == "unsupported":
            raise UnsupportedHardwareError("hardware unsupported")
        if self.state == "disconnected":
            raise FileNotFoundError("source stopped")
        if self.state == "error":
            raise ValueError("bad response")
        return (SensorValue.now(SensorDefinition("value", self.name, "Value"), 25),)

    def close(self):
        self.closed = True


class ProviderHealthTests(unittest.TestCase):
    def test_missing_unsupported_connected_disconnected_error_and_shutdown(self):
        provider = _ChangeableProvider()
        service = CachedSensorService((provider,))
        self.assertEqual(service.poll(force=True).provider_status[0].health, "missing_software")
        provider.state = "unsupported"
        self.assertEqual(service.poll(force=True).provider_status[0].health, "unsupported")
        provider.state = "connected"
        self.assertEqual(service.poll(force=True).provider_status[0].health, "available")
        provider.state = "disconnected"
        self.assertEqual(service.poll(force=True).provider_status[0].health, "reconnecting")
        provider.state = "error"
        self.assertEqual(service.poll(force=True).provider_status[0].health, "error")
        service.close()
        self.assertTrue(provider.closed)


if __name__ == "__main__":
    unittest.main()
