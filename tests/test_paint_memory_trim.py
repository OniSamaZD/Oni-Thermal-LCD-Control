"""Hidden-window memory trim: the Python heap is frozen while hidden (no full-heap GC walks) and released on show."""
import gc
import unittest

from thermalright_lcd.paint_memory import trim_process_memory, unfreeze_python_heap


class TrimTests(unittest.TestCase):
    def tearDown(self): unfreeze_python_heap()

    def test_trim_freezes_and_show_unfreezes(self):
        keep = [object() for _ in range(1000)]
        trim_process_memory(); self.assertGreater(gc.get_freeze_count(), 0)
        unfreeze_python_heap(); self.assertEqual(gc.get_freeze_count(), 0); del keep


if __name__ == "__main__":
    unittest.main()
