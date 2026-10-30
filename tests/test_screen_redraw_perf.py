#!/usr/bin/env python3
"""Automated benchmark: measure screen redraw and rendering latency in SE.

Quantifies screen rendering performance across major interaction phases:
  - Startup & initial splash screen render
  - Screen geometry activation (80x24, 120x40, or Native Dynamic Console)
  - Open File directory browser rendering (scan, sort, layout, grid)
  - Interactive prompt input redraw
  - Splash screen restoration on cancel
  - Multi-line document buffer render (render all lines)
  - Viewport navigation (page down / page up) repaint

Supports Classic 80x24, Modern 120x40, and worst-case Native wide console
geometries to validate rendering optimizations empirically.
Complies with AGENTS.md Section 2 Rule 9.
"""

import fcntl
import os
import pty
import select
import struct
import sys
import termios
import time

SUITE_NAME = "Screen Redraw Performance Benchmark"
DEFAULT_TARGET = "./se-a68"


def set_pty_size(fd, rows=24, cols=80):
    """Set the PTY window size using TIOCSWINSZ ioctl."""
    winsz = struct.pack("HHHH", rows, cols, 0, 0)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsz)


def drain_all(fd, quiet_time=0.1, timeout=2.0):
    """Read all pending bytes until silence for quiet_time."""
    buf = b""
    end_time = time.time() + timeout
    while time.time() < end_time:
        r, _, _ = select.select([fd], [], [], quiet_time)
        if not r:
            break
        try:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            buf += chunk
        except OSError:
            break
    return buf


def drain_until(fd, expected, timeout=8.0):
    """Read until expected bytes appears in buffer, tracking elapsed time."""
    start_time = time.time()
    buf = b""
    while time.time() - start_time < timeout:
        r, _, _ = select.select([fd], [], [], 0.05)
        if fd in r:
            try:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf += chunk
                if expected in buf:
                    elapsed = time.time() - start_time
                    return elapsed, buf
            except OSError:
                break
    elapsed = time.time() - start_time
    return None, buf


def run_benchmark(target_bin, mode="80x24", custom_rows=None,
                  custom_cols=None):
    """Execute the sequential redraw latency benchmark for a geometry mode."""
    suite_start = time.time()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    target_path = os.path.join(repo_root, target_bin)

    if not os.path.isfile(target_path):
        print(f"[-] Target binary not found: {target_path}", flush=True)
        return False, []

    if mode == "native":
        rows = custom_rows if custom_rows else 50
        cols = custom_cols if custom_cols else 160
        geom_key = b"3"
        mode_label = f"Native ({cols}x{rows})"
    elif mode == "120x40":
        rows = 40
        cols = 120
        geom_key = b"2"
        mode_label = "120x40"
    else:
        rows = 24
        cols = 80
        geom_key = b"1"
        mode_label = "80x24"

    metrics = []

    master, slave = pty.openpty()
    set_pty_size(slave, rows, cols)

    env = os.environ.copy()
    env["LINES"] = str(rows)
    env["COLUMNS"] = str(cols)
    env["TERM"] = "ansi"

    # [*] Step 1: Launch SE to Splash Screen
    print(f"[*] Step 1: Launching {target_bin} to splash screen "
          f"({cols}x{rows})...", flush=True)
    pid = os.fork()
    if pid == 0:
        os.close(master)
        os.setsid()
        os.dup2(slave, 0)
        os.dup2(slave, 1)
        os.dup2(slave, 2)
        if slave > 2:
            os.close(slave)
        os.chdir(repo_root)
        os.execvpe(target_path, [target_path], env)
        os._exit(127)

    os.close(slave)
    set_pty_size(master, rows, cols)

    t_splash, out = drain_until(master, b"SE - Screen Editor", timeout=8.0)
    if t_splash is None:
        print(f"[-] Step 1: Failed to render splash screen. "
              f"Buffer: {repr(out[-300:])}", flush=True)
        os.close(master)
        return False, []

    drain_all(master, quiet_time=0.1)
    metrics.append(("Startup & Splash Screen", t_splash, len(out)))
    print(f"[+] Step 1: Splash screen rendered in {t_splash * 1000.0:.1f}ms "
          f"({len(out)} bytes).", flush=True)

    try:
        # [*] Step 2: Activate Target Screen Geometry
        key_char = geom_key.decode("ascii")
        print(f"[*] Step 2: Activating {mode_label} geometry mode "
              f"('{key_char}')...", flush=True)
        time.sleep(0.05)
        os.write(master, geom_key)
        t_geom, out = drain_until(master, b"SE - Screen Editor", timeout=6.0)
        if t_geom is None:
            print(f"[-] Step 2: Failed to activate {mode_label} geometry. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False, []

        drain_all(master, quiet_time=0.1)
        metrics.append((f"Activate {mode_label}", t_geom, len(out)))
        print(f"[+] Step 2: {mode_label} geometry activated in "
              f"{t_geom * 1000.0:.1f}ms ({len(out)} bytes).", flush=True)

        # [*] Step 3: Open File Directory Browser
        print(f"[*] Step 3: Opening Directory Browser in {mode_label} ('o')...",
              flush=True)
        time.sleep(0.05)
        os.write(master, b"o")
        t_open, out = drain_until(
            master, b"Enter filename to open", timeout=12.0
        )
        if t_open is None:
            print(f"[-] Step 3: Failed to render directory browser. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False, []

        drain_all(master, quiet_time=0.1)
        metrics.append(("Open Directory Browser", t_open, len(out)))
        print(f"[+] Step 3: Directory browser rendered in "
              f"{t_open * 1000.0:.1f}ms ({len(out)} bytes).", flush=True)

        # [*] Step 4: Browser Text Input Redraw
        print(f"[*] Step 4: Testing prompt input box redraw ({mode_label})...",
              flush=True)
        time.sleep(0.05)
        os.write(master, b"TEST")
        t_input, out = drain_until(master, b"TEST", timeout=4.0)
        if t_input is None:
            print(f"[-] Step 4: Prompt input not echoed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False, []

        drain_all(master, quiet_time=0.05)
        metrics.append(("Prompt Input Redraw", t_input, len(out)))
        print(f"[+] Step 4: Prompt input updated in "
              f"{t_input * 1000.0:.1f}ms ({len(out)} bytes).", flush=True)

        # [*] Step 5: Cancel Browser Back to Splash Screen
        print(f"[*] Step 5: Canceling browser back to splash ({mode_label})...",
              flush=True)
        time.sleep(0.05)
        os.write(master, b"\x1b")
        t_esc, out = drain_until(master, b"SE - Screen Editor", timeout=6.0)
        if t_esc is None:
            print(f"[-] Step 5: Failed to restore splash screen. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False, []

        drain_all(master, quiet_time=0.05)
        metrics.append(("Splash Screen Restore", t_esc, len(out)))
        print(f"[+] Step 5: Splash screen restored in "
              f"{t_esc * 1000.0:.1f}ms ({len(out)} bytes).", flush=True)

        # [*] Step 6: Enter Editor Mode with Document
        print(f"[*] Step 6: Entering editor mode with document "
              f"({mode_label})...", flush=True)
        time.sleep(0.05)
        os.write(master, b"e")
        t_edit, out = drain_until(master, b"^K: Editor keys", timeout=6.0)
        if t_edit is None:
            print(f"[-] Step 6: Failed to enter editor mode. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False, []

        drain_all(master, quiet_time=0.05)
        metrics.append(("Editor Initial Redraw", t_edit, len(out)))
        print(f"[+] Step 6: Editor text buffer rendered in "
              f"{t_edit * 1000.0:.1f}ms ({len(out)} bytes).", flush=True)

        # [*] Step 7: Viewport Page Down / Page Up Repaint
        print(f"[*] Step 7: Testing viewport paging repaint "
              f"({mode_label})...", flush=True)
        time.sleep(0.05)
        os.write(master, b"\x16")  # Ctrl+V (Page Down)
        t_pgdn, out = drain_until(master, b"^K: Editor keys", timeout=6.0)
        if t_pgdn is None:
            print(f"[-] Step 7: Viewport repaint failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False, []

        drain_all(master, quiet_time=0.05)
        metrics.append(("Viewport Paging Repaint", t_pgdn, len(out)))
        print(f"[+] Step 7: Viewport repainted in "
              f"{t_pgdn * 1000.0:.1f}ms ({len(out)} bytes).", flush=True)

        # [*] Step 8: Clean Exit back to Shell
        print("[*] Step 8: Exiting SE via Ctrl+Q...", flush=True)
        os.write(master, b"\x11")  # Ctrl+Q
        time.sleep(0.2)
        drain_all(master, quiet_time=0.1)
        print("[+] Step 8: Clean exit concluded.", flush=True)

    finally:
        os.close(master)
        try:
            os.kill(pid, 9)
            os.waitpid(pid, 0)
        except OSError:
            pass

    # Print Performance Summary Table
    print("", flush=True)
    print("=" * 64, flush=True)
    print(f"   SE Screen Redraw Benchmark: {target_bin} [{mode_label}]",
          flush=True)
    print("=" * 64, flush=True)
    print(f"  {'Operation / Screen Phase':<32} | {'Time (ms)':>10} | "
          f"{'Bytes Emitted':>14}", flush=True)
    print("-" * 64, flush=True)
    total_render_ms = 0.0
    total_bytes = 0
    for name, dur, nbytes in metrics:
        ms = dur * 1000.0
        total_render_ms += ms
        total_bytes += nbytes
        print(f"  {name:<32} | {ms:>8.1f} ms | {nbytes:>11,d} B", flush=True)
    print("-" * 64, flush=True)
    print(f"  {'Cumulative Render Time':<32} | "
          f"{total_render_ms:>8.1f} ms | {total_bytes:>11,d} B", flush=True)
    print("=" * 64, flush=True)

    elapsed = time.time() - suite_start
    print(f"[+] All {SUITE_NAME} [{mode_label}] tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return True, metrics


def print_comparison_table(target_bin, results):
    """Print comparative performance matrix across tested geometries."""
    print("", flush=True)
    print("=" * 76, flush=True)
    print(f"   SE Multi-Geometry Redraw Performance Matrix: {target_bin}",
          flush=True)
    print("=" * 76, flush=True)

    headers = [label for label, _ in results]
    header_str = " | ".join(f"{h:>13}" for h in headers)
    print(f"  {'Operation / Phase':<30} | {header_str}", flush=True)
    print("-" * 76, flush=True)

    # Standard row keys
    keys = [
        "Startup & Splash Screen",
        "Open Directory Browser",
        "Prompt Input Redraw",
        "Splash Screen Restore",
        "Editor Initial Redraw",
        "Viewport Paging Repaint",
    ]

    for key in keys:
        vals = []
        for _, metrics in results:
            match_d = next((d for n, d, _ in metrics if n == key), None)
            val = f"{match_d*1000.0:8.1f} ms" if match_d else "      N/A   "
            vals.append(val)
        row_str = " | ".join(vals)
        print(f"  {key:<30} | {row_str}", flush=True)

    print("-" * 76, flush=True)
    totals = []
    for _, metrics in results:
        tot = sum(d * 1000.0 for _, d, _ in metrics)
        totals.append(f"{tot:8.1f} ms")
    total_str = " | ".join(totals)
    print(f"  {'Cumulative Total':<30} | {total_str}", flush=True)
    print("=" * 76, flush=True)


if __name__ == "__main__":
    target = DEFAULT_TARGET
    modes_to_run = []
    custom_rows = None
    custom_cols = None

    idx = 1
    while idx < len(sys.argv):
        arg = sys.argv[idx]
        if arg == "--a68":
            target = "./se-a68"
        elif arg == "--linux":
            target = "./se-linux"
        elif arg == "--ada":
            target = "./se-ada"
        elif arg == "--pascal":
            target = "./se-pas"
        elif arg == "--rust":
            target = "./se-rs"
        elif arg == "--python" or arg == "--py":
            target = "./ports/python/bin/se"
        elif arg == "--80x24":
            modes_to_run.append("80x24")
        elif arg == "--120x40":
            modes_to_run.append("120x40")
        elif arg == "--native":
            modes_to_run.append("native")
        elif arg == "--all" or arg == "--all-geometries":
            modes_to_run = ["80x24", "120x40", "native"]
        elif arg == "--rows" and idx + 1 < len(sys.argv):
            custom_rows = int(sys.argv[idx + 1])
            idx += 1
        elif arg == "--cols" and idx + 1 < len(sys.argv):
            custom_cols = int(sys.argv[idx + 1])
            idx += 1
        elif arg.startswith("./") or os.path.exists(arg):
            target = arg
        idx += 1

    if not modes_to_run:
        modes_to_run = ["80x24"]

    all_results = []
    all_ok = True

    for m in modes_to_run:
        ok, res = run_benchmark(
            target,
            mode=m,
            custom_rows=custom_rows,
            custom_cols=custom_cols,
        )
        if not ok:
            all_ok = False
            break
        label = "Native (160x50)" if m == "native" else m
        all_results.append((label, res))

    if all_ok and len(all_results) > 1:
        print_comparison_table(target, all_results)

    sys.exit(0 if all_ok else 1)
