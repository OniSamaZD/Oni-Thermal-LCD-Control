"""Native sequential HID batch (native/oni_hidbatch.dll), exercised on Windows without a panel: an overlapped named
pipe stands in for the HID handle. Checks exact bytes and order, the timeout + CancelIoEx path (returns, no hang),
a failing WriteFile, and the safe fallback to the Python per-report loop when the DLL is not enabled/available."""
import ctypes as c
import os
import sys
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DLL = ROOT / "src" / "thermalright_lcd" / "native" / "oni_hidbatch.dll"
WINDOWS = sys.platform == "win32"


@unittest.skipUnless(WINDOWS and DLL.is_file(), "Windows + built oni_hidbatch.dll required")
class NativeBatchOnAPipeTests(unittest.TestCase):
    def setUp(self):
        from ctypes import wintypes as w
        self.w = w; self.k = c.WinDLL("kernel32", use_last_error=True)
        self.k.CreateNamedPipeW.restype = w.HANDLE; self.k.CreateFileW.restype = w.HANDLE; self.k.CreateEventW.restype = w.HANDLE
        self.k.CreateNamedPipeW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD, c.c_void_p]
        self.k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
        self.k.ReadFile.argtypes = [w.HANDLE, c.c_void_p, w.DWORD, c.POINTER(w.DWORD), c.c_void_p]
        self.k.CloseHandle.argtypes = [w.HANDLE]
        name = rf"\\.\pipe\oni-hidbatch-{uuid.uuid4().hex}"
        # inbound server end with a zero-size buffer: every client write stays pending until the server reads it
        self.server = self.k.CreateNamedPipeW(name, 0x1, 0, 1, 0, 0, 0, None)
        self.client = self.k.CreateFileW(name, 0x40000000, 0, None, 3, 0x40000000, None)   # GENERIC_WRITE, OPEN_EXISTING, FILE_FLAG_OVERLAPPED
        self.assertNotIn(self.client, (None, -1, c.c_void_p(-1).value)); self.event = self.k.CreateEventW(None, True, False, None)
        lib = c.CDLL(str(DLL), use_last_error=True); self.fn = lib.oni_hid_write_reports
        self.fn.argtypes = [w.HANDLE, w.HANDLE, c.c_char_p, w.DWORD, w.DWORD, w.DWORD, c.POINTER(w.DWORD)]; self.fn.restype = c.c_int

    def tearDown(self):
        for h in (self.client, self.server, self.event): self.k.CloseHandle(h)

    def test_all_reports_arrive_complete_and_in_order(self):
        reports = [bytes([i]) * 513 for i in range(40)]; received = bytearray()
        def drain():
            buf = c.create_string_buffer(4096); n = self.w.DWORD()
            while len(received) < 513 * 40 and self.k.ReadFile(self.server, buf, 4096, c.byref(n), None): received.extend(buf.raw[:n.value])
        reader = threading.Thread(target=drain, daemon=True); reader.start()
        err = self.w.DWORD(); n = self.fn(self.client, self.event, b"".join(reports), 513, 40, 2000, c.byref(err))
        reader.join(5)
        self.assertEqual(n, 40, err.value); self.assertEqual(bytes(received), b"".join(reports))

    def test_timeout_cancels_and_returns_promptly(self):
        err = self.w.DWORD(); t0 = time.perf_counter()
        n = self.fn(self.client, self.event, b"\x00" * 513 * 3, 513, 3, 150, c.byref(err))   # nobody reads: the first write pends
        spent = time.perf_counter() - t0
        self.assertEqual(n, -2, f"result {n}, error {err.value}"); self.assertLess(spent, 2.0)

    def test_failing_write_reports_the_win32_error(self):
        err = self.w.DWORD(); self.k.CloseHandle(self.server); self.server = None   # broken pipe
        n = self.fn(self.client, self.event, b"\x00" * 513, 513, 1, 500, c.byref(err))
        self.assertEqual(n, -1); self.assertNotEqual(err.value, 0)


@unittest.skipUnless(WINDOWS, "Windows only")
class NativeBatchFallbackTests(unittest.TestCase):
    def test_disabled_by_default_and_missing_dll_falls_back(self):
        from thermalright_lcd.windows_hid import CtypesWindowsHidApi
        with patch.dict(os.environ, {"ONI_LCD_HID_NATIVE_BATCH": "0"}): self.assertIsNone(CtypesWindowsHidApi().native_batch())
        with patch.dict(os.environ, {"ONI_LCD_HID_NATIVE_BATCH": "1"}), patch("pathlib.Path.is_file", return_value=False):
            self.assertIsNone(CtypesWindowsHidApi().native_batch())


@unittest.skipUnless(WINDOWS, "Windows only")
class NativeBatchSafetyTests(unittest.TestCase):
    def setUp(self):
        from thermalright_lcd import windows_hid
        self.mod = windows_hid; self.saved = dict(windows_hid.NATIVE_STATE)

    def tearDown(self):
        self.mod.NATIVE_STATE.clear(); self.mod.NATIVE_STATE.update(self.saved)

    def test_unrecoverable_cancellations_are_bounded_then_the_python_writer_takes_over(self):
        from thermalright_lcd.live_state import DeviceDisconnected
        api = self.mod.CtypesWindowsHidApi(); api._native = (None, lambda *args: -6); api._events[123] = 1
        self.mod.NATIVE_STATE.update({"disabled": False, "unrecoverable_cancellations": 0})
        for _ in range(self.mod.NATIVE_UNRECOVERABLE_LIMIT):
            with self.assertRaises(DeviceDisconnected): api.write_reports(123, b"\x00" * 513, 513, 1, 100)
        self.assertTrue(self.mod.NATIVE_STATE["disabled"]); self.assertIsNone(api.native_batch())
        self.assertIsNone(self.mod.CtypesWindowsHidApi().native_batch(), "process-wide: new handles use the Python writer too")

    def test_diagnostics_report_the_exact_dll(self):
        status = self.mod.native_batch_status()
        for key in ("requested", "dll_present", "path", "sha256", "loaded", "disabled_after_unrecoverable_timeouts", "unrecoverable_cancellations"): self.assertIn(key, status)
        if status["dll_present"]: self.assertEqual(len(status["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
