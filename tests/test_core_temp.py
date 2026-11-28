import ctypes
import unittest

from thermalright_lcd.sensors import CoreTempProvider
from thermalright_lcd.sensors.core_temp import CoreTempReader, _CoreTempData


class CoreTempTests(unittest.TestCase):
    def test_documented_v2_shared_memory_fields(self):
        fixture = _CoreTempData()
        fixture.structure_version = 2
        fixture.core_count = 2
        fixture.cpu_count = 1
        fixture.cpu_name = b"Actual CPU Model"
        fixture.temperature[0] = 42
        fixture.temperature[1] = 44
        fixture.load[0] = 10
        fixture.load[1] = 20
        fixture.cpu_speed = 4500

        class Reader:
            def read(self): return ctypes.string_at(ctypes.byref(fixture), ctypes.sizeof(fixture))

        values = CoreTempProvider(CoreTempReader(Reader())).poll()
        by_id = {value.id: value for value in values}
        self.assertEqual(by_id["cpu.model"].value, "Actual CPU Model")
        self.assertEqual(by_id["cpu.temperature"].value, 43)
        self.assertEqual(by_id["cpu.usage"].value, 15)
        self.assertEqual(by_id["cpu.clock"].value, 4500)
        self.assertNotIn("cpu.power", by_id)

    def test_incomplete_mapping_never_invents_values(self):
        class Reader:
            def read(self): return b"\x00" * 20
        provider = CoreTempProvider(CoreTempReader(Reader()))
        self.assertEqual(provider.poll(), ())
        self.assertFalse(provider.status.available)


if __name__ == "__main__":
    unittest.main()
