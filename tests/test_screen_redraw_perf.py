#!/usr/bin/env python3
"""Automated benchmark: measure screen redraw and rendering latency in SE.

Quantifies screen rendering performance across major interaction phases:
  - Startup & initial splash screen render
  - Open File directory browser rendering (scan, sort, layout, grid)
  - Interactive prompt input redraw
  - Splash screen restoration on cancel
  - Multi-line document buffer render (render all lines)
  - Viewport navigation (page down / page up) repaint

Provides concrete before/after metrics to validate rendering optimizations.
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


def run_benchmark(target_bin, rows=24, cols=80):
    """Execute the sequential redraw latency benchmark."""
    suite_start = time.time()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    target_path = os.path.join(repo_root, target_bin)

    if not os.path.isfile(target_path):
        print(f"[-] Target binary not found: {target_path}", flush=True)
        return False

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
    t0 = time.time()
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
        return False

    drain_all(master, quiet_time=0.1)
    metrics.append(("Startup & Splash Screen", t_splash, len(out)))
    print(f"[+] Step 1: Splash screen rendered in {t_splash * 1000.0:.1f}ms "
          f"({len(out)} bytes).", flush=True)

    try:
        # [*] Step 2: Open File Directory Browser
        print("[*] Step 2: Opening Directory Browser screen ('o')...",
              flush=True)
        time.sleep(0.05)
        os.write(master, b"o")
        t_open, out = drain_until(
            master, b"Enter filename to open", timeout=10.0
        )
        if t_open is None:
            print(f"[-] Step 2: Failed to render directory browser. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False

        drain_all(master, quiet_time=0.1)
        metrics.append(("Open Directory Browser", t_open, len(out)))
        print(f"[+] Step 2: Directory browser rendered in "
              f"{t_open * 1000.0:.1f}ms ({len(out)} bytes).", flush=True)

        # [*] Step 3: Browser Text Input Redraw
        print("[*] Step 3: Testing prompt input box redraw...", flush=True)
        time.sleep(0.05)
        t_key_start = time.time()
        os.write(master, b"TEST")
        t_input, out = drain_until(master, b"TEST", timeout=4.0)
        if t_input is None:
            print(f"[-] Step 3: Prompt input not echoed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False

        drain_all(master, quiet_time=0.05)
        metrics.append(("Prompt Input Redraw", t_input, len(out)))
        print(f"[+] Step 3: Prompt input updated in "
              f"{t_input * 1000.0:.1f}ms ({len(out)} bytes).", flush=True)

        # [*] Step 4: Cancel Browser Back to Splash Screen
        print("[*] Step 4: Canceling browser back to splash screen (ESC)...",
              flush=True)
        time.sleep(0.05)
        os.write(master, b"\x1b")
        t_esc, out = drain_until(master, b"SE - Screen Editor", timeout=6.0)
        if t_esc is None:
            print(f"[-] Step 4: Failed to restore splash screen. "
              f"Buffer: {repr(out[-300:])}", flush=True)
            return False

        drain_all(master, quiet_time=0.05)
        metrics.append(("Splash Screen Restore", t_esc, len(out)))
        print(f"[+] Step 4: Splash screen restored in "
              f"{t_esc * 1000.0:.1f}ms ({len(out)} bytes).", flush=True)

        # [*] Step 5: Enter Editor Mode with Document
        print("[*] Step 5: Entering editor mode with document ('e')...",
              flush=True)
        time.sleep(0.05)
        os.write(master, b"e")
        t_edit, out = drain_until(master, b"^K: Editor keys", timeout=6.0)
        if t_edit is None:
            print(f"[-] Step 5: Failed to enter editor mode. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False

        drain_all(master, quiet_time=0.05)
        metrics.append(("Editor Initial Redraw", t_edit, len(out)))
        print(f"[+] Step 5: Editor text buffer rendered in "
              f"{t_edit * 1000.0:.1f}ms ({len(out)} bytes).", flush=True)

        # [*] Step 6: Viewport Page Down / Page Up Repaint
        print("[*] Step 6: Testing viewport paging repaint (Ctrl+V)...",
              flush=True)
        time.sleep(0.05)
        os.write(master, b"\x16")  # Ctrl+V (Page Down)
        t_pgdn, out = drain_until(master, b"^K: Editor keys", timeout=4.0)
        if t_pgdn is None:
            print(f"[-] Step 6: Viewport repaint failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False

        drain_all(master, quiet_time=0.05)
        metrics.append(("Viewport Paging Repaint", t_pgdn, len(out)))
        print(f"[+] Step 6: Viewport repainted in "
              f"{t_pgdn * 1000.0:.1f}ms ({len(out)} bytes).", flush=True)

        # [*] Step 7: Clean Exit back to Shell
        print("[*] Step 7: Exiting SE via Ctrl+Q...", flush=True)
        os.write(master, b"\x11")  # Ctrl+Q
        time.sleep(0.2)
        drain_all(master, quiet_time=0.1)
        print("[+] Step 7: Clean exit concluded.", flush=True)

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
    print(f"   SE Screen Redraw Performance Benchmark: {target_bin}",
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
    print(f"[+] All {SUITE_NAME} tests PASSED in {elapsed:.2f}s!", flush=True)
    return True


if __name__ == "__main__":
    target = DEFAULT_TARGET
    rows = 24
    cols = 80

    for arg in sys.argv[1:]:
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
        elif arg == "--120x40":
            rows = 40
            cols = 120
        elif arg.startswith("./") or os.path.exists(arg):
            target = arg

    ok = run_benchmark(target, rows=rows, cols=cols)
    sys.exit(0 if ok else 1)
