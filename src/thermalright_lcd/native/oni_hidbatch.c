/* ONI native sequential HID report batch (2026-11-10).
 *
 * Writes `count` HID output reports of `report_len` bytes each, strictly one after another, on a handle opened with
 * FILE_FLAG_OVERLAPPED - exactly what the Python loop in windows_hid.CtypesWindowsHidApi._io does per report:
 *   ResetEvent -> WriteFile(OVERLAPPED) -> WaitForSingleObject(timeout) -> GetOverlappedResult(no wait)
 * One report is in flight at a time; the next is submitted only after the previous one completed. Report bytes,
 * order, sizes, timeout and cancellation are unchanged. The difference is that the whole frame runs in C, so Python
 * calls it once per frame and ctypes releases the GIL for the entire frame instead of ~100 times.
 *
 * Returns the number of reports written (== count on success) or a negative code; *error_out gets the Win32 error:
 *   -1 WriteFile failed   -2 timeout (I/O cancelled)   -3 wait failed   -4 GetOverlappedResult failed   -5 short write
 *   -6 timeout and the cancelled request did not finish within CANCEL_GRACE_MS (handle must be closed; see below)
 *   -7 out of memory
 *
 * Memory safety on timeout: the OVERLAPPED and the report bytes being written live in ONE heap block owned by this
 * call (each report is copied into it before WriteFile - 513 bytes, negligible). After CancelIoEx the call waits up to
 * CANCEL_GRACE_MS for the request to really complete. If it does not (a driver that ignores cancellation), the block
 * is deliberately LEAKED instead of freed, so the kernel can never write into freed memory, and -6 tells Python to
 * treat the device as disconnected (the handle is closed and reopened). The wait is bounded: shutdown cannot hang.
 */
#include <windows.h>

#define CANCEL_GRACE_MS 2000

typedef struct { OVERLAPPED ov; unsigned char report[1]; } io_block;

__declspec(dllexport) int oni_hid_write_reports(HANDLE handle, HANDLE event, const unsigned char *data,
                                                DWORD report_len, DWORD count, DWORD timeout_ms, DWORD *error_out)
{
    DWORD i;
    int result = (int)count;
    io_block *io;
    *error_out = 0;
    io = (io_block *)HeapAlloc(GetProcessHeap(), 0, sizeof(io_block) + report_len);
    if (!io) { *error_out = ERROR_NOT_ENOUGH_MEMORY; return -7; }
    for (i = 0; i < count; i++) {
        DWORD written = 0, wait;
        ZeroMemory(&io->ov, sizeof(io->ov));
        io->ov.hEvent = event;
        CopyMemory(io->report, data + (size_t)i * report_len, report_len);
        if (!ResetEvent(event)) { *error_out = GetLastError(); result = -3; break; }
        if (!WriteFile(handle, io->report, report_len, &written, &io->ov)) {
            DWORD code = GetLastError();
            if (code != ERROR_IO_PENDING) { *error_out = code; result = -1; break; }
        }
        wait = WaitForSingleObject(event, timeout_ms);
        if (wait == WAIT_TIMEOUT) {
            CancelIoEx(handle, &io->ov);
            if (WaitForSingleObject(event, CANCEL_GRACE_MS) == WAIT_OBJECT_0) {
                GetOverlappedResult(handle, &io->ov, &written, FALSE);   /* completed (cancelled): block is free again */
                *error_out = ERROR_TIMEOUT; result = -2; break;
            }
            *error_out = ERROR_TIMEOUT; return -6;   /* still in flight: leak io on purpose (see header) */
        }
        if (wait != WAIT_OBJECT_0) { *error_out = GetLastError(); result = -3; break; }
        if (!GetOverlappedResult(handle, &io->ov, &written, FALSE)) { *error_out = GetLastError(); result = -4; break; }
        if (written != report_len) { *error_out = 0; result = -5; break; }
    }
    HeapFree(GetProcessHeap(), 0, io);
    return result;
}
