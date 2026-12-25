"""rust_perf_a.py <outdir> <seconds> <exe> [args...]

Start <exe> (absolute, or relative to C:\\ONI LCD), sample it once per second for <seconds>, stop it
gracefully and write validation\\rust\\perf-<label>.json (+ perf-latest.json) under <outdir>:

  cpu_percent          process CPU, 100 = one full core (psutil)
  cpu_percent_machine  same, normalised to the whole machine (all logical cores)
  private_mb / working_set_mb    process memory (Windows: private bytes / working set)
  children_cpu_percent / children_private_mb   helpers it started (e.g. ffmpeg)
  gpu_util_percent / gpu_mem_used_mb           whole GPU (nvidia-smi)
  proc_gpu_percent / proc_gpu_3d_percent       this process's GPU engines (Get-Counter '\\GPU Engine(*)')

Summary per metric: mean, p95, max, samples. Set ONI_PERF_LABEL to name the run.

Stopping: WM_CLOSE to the process's top-level windows (GUI) and CTRL_BREAK (console, started in its
own process group), wait up to 20 s, and only then terminate - and only the process this script
started. Nothing else is ever killed. If the process exits by itself, the exit code is recorded.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

IS_WIN = os.name == "nt"
BASE = Path(r"C:\ONI LCD")


def summarize(values):
    vals = [v for v in values if isinstance(v, (int, float))]
    if not vals:
        return {"mean": None, "p95": None, "max": None, "samples": 0}
    ordered = sorted(vals)
    p95 = ordered[min(len(ordered) - 1, max(0, round(0.95 * (len(ordered) - 1))))]
    return {"mean": round(statistics.fmean(vals), 3), "p95": round(p95, 3), "max": round(ordered[-1], 3), "samples": len(vals)}


def nvidia_smi():
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None, None
    try:
        r = subprocess.run([exe, "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
                           creationflags=0x08000000 if IS_WIN else 0)
        first = r.stdout.strip().splitlines()[0].split(",")
        return float(first[0]), float(first[1])
    except Exception:
        return None, None


class GpuEngineSampler(threading.Thread):
    """Per-process GPU engine utilisation via one long-lived PowerShell loop (Windows only)."""

    def __init__(self, pid: int, seconds: float):
        super().__init__(daemon=True)
        self.pid, self.seconds, self.samples, self.proc, self.error = pid, seconds, [], None, None

    def run(self):
        if not IS_WIN:
            return
        script = (
            f"$end=(Get-Date).AddSeconds({int(self.seconds) + 2});"
            "while((Get-Date) -lt $end){"
            " try { $c=Get-Counter '\\GPU Engine(*)\\Utilization Percentage' -ErrorAction Stop;"
            f"  $mine=$c.CounterSamples | Where-Object {{ $_.InstanceName -like 'pid_{self.pid}_*' }};"
            "  $sum=($mine | Measure-Object CookedValue -Sum).Sum; if($sum -eq $null){$sum=0};"
            "  $d3=($mine | Where-Object { $_.InstanceName -like '*engtype_3D' } | Measure-Object CookedValue -Sum).Sum; if($d3 -eq $null){$d3=0};"
            "  Write-Output ('{0:o},{1},{2}' -f (Get-Date),$sum,$d3) }"
            " catch { Write-Output ('{0:o},err,err' -f (Get-Date)); Start-Sleep -Milliseconds 900 } }"
        )
        try:
            self.proc = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         text=True, creationflags=0x08000000)
            for line in self.proc.stdout:
                parts = line.strip().split(",")
                if len(parts) == 3 and parts[1] != "err":
                    try:
                        self.samples.append((float(parts[1].replace(",", ".")), float(parts[2].replace(",", "."))))
                    except ValueError:
                        pass
        except Exception as exc:
            self.error = repr(exc)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()   # our own helper PowerShell, never the measured app


def top_level_windows(pid: int):
    if not IS_WIN:
        return []
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    found = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            found.append(hwnd)
        return True

    user32.EnumWindows(proto(cb), 0)
    return found


def stop_gracefully(child: subprocess.Popen, timeout: float = 20.0) -> str:
    if child.poll() is not None:
        return f"exited by itself ({child.returncode})"
    steps = []
    if IS_WIN:
        import ctypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        for hwnd in top_level_windows(child.pid):
            user32.PostMessageW(hwnd, 0x0010, 0, 0)   # WM_CLOSE
            steps.append("WM_CLOSE")
        try:
            os.kill(child.pid, signal.CTRL_BREAK_EVENT)
            steps.append("CTRL_BREAK")
        except OSError:
            pass
    else:
        child.send_signal(signal.SIGINT)
        steps.append("SIGINT")
    try:
        child.wait(timeout)
        return f"graceful ({'+'.join(steps)}), exit {child.returncode}"
    except subprocess.TimeoutExpired:
        child.terminate()   # last resort, only the process this script started
        try:
            child.wait(10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(10)
        return f"terminated after {timeout:.0f}s ({'+'.join(steps)} ignored), exit {child.returncode}"


def main():
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    outdir, seconds = Path(sys.argv[1]), float(sys.argv[2])
    exe = Path(sys.argv[3])
    if not exe.is_absolute() and IS_WIN:
        exe = BASE / exe
    args = sys.argv[4:]
    label = os.environ.get("ONI_PERF_LABEL") or f"{exe.stem}-{time.strftime('%Y%m%d-%H%M%S')}"
    out = outdir / "validation" / "rust"
    out.mkdir(parents=True, exist_ok=True)
    logical = psutil.cpu_count(logical=True) or 1
    flags = (0x00000200 | 0x08000000) if IS_WIN else 0   # CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    started = time.time()
    stdout_path = out / f"perf-{label}.stdout.txt"
    with open(stdout_path, "w", encoding="utf-8", errors="replace") as log:
        child = subprocess.Popen([str(exe), *args], stdout=log, stderr=subprocess.STDOUT, creationflags=flags, cwd=str(exe.parent) if exe.parent.exists() else None,
                                 start_new_session=not IS_WIN)
        proc = psutil.Process(child.pid)
        gpu = GpuEngineSampler(child.pid, seconds)
        gpu.start()
        proc.cpu_percent(None)
        child_cpu_seen: dict[int, psutil.Process] = {}
        rows = []
        end = time.monotonic() + seconds
        while time.monotonic() < end and child.poll() is None:
            time.sleep(1.0)
            try:
                with proc.oneshot():
                    cpu = proc.cpu_percent(None)
                    mem = proc.memory_info()
                    private = getattr(mem, "private", getattr(mem, "rss", 0))
                    wset = getattr(mem, "wset", getattr(mem, "rss", 0))
                    threads = proc.num_threads()
                    handles = proc.num_handles() if IS_WIN else None
                ccpu = cmem = 0.0
                for c in proc.children(recursive=True):
                    p = child_cpu_seen.setdefault(c.pid, c)
                    try:
                        if p is c and not hasattr(p, "_oni_primed"):
                            p.cpu_percent(None); p._oni_primed = True   # first call primes the counter
                        else:
                            ccpu += p.cpu_percent(None)
                        cm = p.memory_info()
                        cmem += getattr(cm, "private", getattr(cm, "rss", 0))
                    except psutil.Error:
                        pass
            except psutil.Error:
                break
            util, vram = nvidia_smi()
            rows.append({"t": round(time.time() - started, 2), "cpu_percent": cpu, "cpu_percent_machine": cpu / logical, "private_mb": private / 2**20,
                         "working_set_mb": wset / 2**20, "threads": threads, "handles": handles, "children_cpu_percent": ccpu, "children_private_mb": cmem / 2**20,
                         "gpu_util_percent": util, "gpu_mem_used_mb": vram})
        stop = stop_gracefully(child)
    gpu.stop()
    gpu.join(5)
    report = {
        "exe": str(exe), "args": args, "label": label, "seconds_requested": seconds, "seconds_measured": round(time.time() - started, 2),
        "logical_cpus": logical, "stop": stop, "exit_code": child.returncode,
        "summary": {key: summarize([r[key] for r in rows]) for key in ("cpu_percent", "cpu_percent_machine", "private_mb", "working_set_mb", "threads", "handles",
                                                                        "children_cpu_percent", "children_private_mb", "gpu_util_percent", "gpu_mem_used_mb")},
        "proc_gpu": {"proc_gpu_percent": summarize([s[0] for s in gpu.samples]), "proc_gpu_3d_percent": summarize([s[1] for s in gpu.samples]), "error": gpu.error},
        "memory_growth_mb": round(rows[-1]["private_mb"] - rows[min(5, len(rows) - 1)]["private_mb"], 3) if len(rows) > 6 else None,
        "stdout_tail": stdout_path.read_text(encoding="utf-8", errors="replace")[-3000:],
        "samples": rows,
    }
    text = json.dumps(report, indent=1)
    (out / f"perf-{label}.json").write_text(text, encoding="utf-8")
    (out / "perf-latest.json").write_text(text, encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("label", "stop", "exit_code", "summary", "proc_gpu", "memory_growth_mb")}, indent=1))


if __name__ == "__main__":
    main()
