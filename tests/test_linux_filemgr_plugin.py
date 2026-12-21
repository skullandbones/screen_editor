#!/usr/bin/env python3
"""
tests/test_linux_filemgr_plugin.py - Automated E2E Test for plugins/filemgr.so

Validates Phase 3 Linux native FILEMGR shared library plugin under se-linux:
1. 80x24 two-pane rendering, Tree/File split, <DIR> entries.
2. Tagging ('T'), Sort cycling ('S'), Filter ('F'), ASCII/Hex Quick Viewer
   ('V'/'H'), and Copy ('C' -> copy1.txt).
3. POSIX subdirectory descent (docs/ -> subdoc.txt) and parent ascent ('..').
4. 120x40 three-pane Stats Panel ('DIR   :', 'FILES :', 'TAGGED:') and
   Direct [E]dit into se-linux Editor Mode.
"""

import fcntl
import os
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import time
import tty


def set_pty_size(fd, rows, cols):
    winsize = struct.pack("HHHH", rows, cols, 0, 0)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)


def read_until(fd, marker, timeout=8.0):
    buf = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rem = deadline - time.time()
        r, _, _ = select.select([fd], [], [], min(0.1, max(0.01, rem)))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            if marker in buf:
                return buf
    return buf


def drain_pty(fd, idle_s=0.15, max_s=0.6):
    buf = b""
    deadline = time.time() + max_s
    last_rx = time.time()
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.03)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            last_rx = time.time()
        elif time.time() - last_rx >= idle_s:
            break
    return buf


def spawn_se(se_bin, cwd, rows, cols):
    master, slave = os.openpty()
    tty.setraw(slave)
    set_pty_size(slave, rows, cols)
    os.set_blocking(master, False)
    env = os.environ.copy()
    env["TERM"] = "xterm-256color"
    env["LINES"] = str(rows)
    env["COLUMNS"] = str(cols)
    proc = subprocess.Popen(
        [se_bin],
        cwd=cwd,
        env=env,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)
    return master, proc


def run_test():
    t0 = time.time()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    se_bin = os.path.join(repo_root, "se-linux")
    so_bin = os.path.join(repo_root, "plugins", "filemgr.so")

    print("[*] Step 1: Preparing temporary POSIX workspace and PLUGIN.CFG...",
          flush=True)
    if not os.path.isfile(se_bin) or not os.path.isfile(so_bin):
        print(f"[-] Step 1: Missing se-linux or plugins/filemgr.so.",
              flush=True)
        return False

    tmpdir = tempfile.mkdtemp(prefix="se_fm_so_")
    try:
        os.makedirs(os.path.join(tmpdir, "docs"), exist_ok=True)
        with open(os.path.join(tmpdir, "alpha.txt"), "w") as fp:
            fp.write("ALPHA_LINUX_CANARY_ONE\nSECOND_ALPHA_LINE\n")
        with open(os.path.join(tmpdir, "beta.c"), "w") as fp:
            fp.write("int main(void) { return 0; }\n")
        with open(os.path.join(tmpdir, "docs", "subdoc.txt"), "w") as fp:
            fp.write("SUBDOC_LINUX_CANARY\n")
        with open(os.path.join(tmpdir, "PLUGIN.CFG"), "w") as fp:
            fp.write(f"SEARCH_PATH={os.path.join(repo_root, 'plugins')}\n")
            fp.write("AUTO_PROBE=0\n")
            fp.write("SLOT0=filemgr.so\n")
        print("[+] Step 1: Workspace fixtures and PLUGIN.CFG created.",
              flush=True)

        print("[*] Step 2: Launching se-linux (80x24) and opening "
              "filemgr.so...", flush=True)
        master, proc = spawn_se(se_bin, tmpdir, 24, 80)
        try:
            out_sp = read_until(master, b"for about", timeout=6.0)
            if b"for about" not in out_sp:
                print(f"[-] Step 2: Splash missing. "
                      f"Buffer: {repr(out_sp[-250:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"\x10")
            out_cp = read_until(master, b"FILEMGR", timeout=6.0)
            if b"FILEMGR" not in out_cp:
                print(f"[-] Step 2: FILEMGR missing in Ctrl+P. "
                      f"Buffer: {repr(out_cp[-250:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"\r")
            out_fm = read_until(master, b"filemgr.so", timeout=6.0)
            out_fm += drain_pty(master)
            if (b"[FILEMGR]" not in out_fm or b"docs" not in out_fm
                    or b"<DIR>" not in out_fm or b"alpha.txt" not in out_fm):
                print(f"[-] Step 2: 80x24 FILEMGR UI incomplete. "
                      f"Buffer: {repr(out_fm[-350:])}", flush=True)
                return False
            print("[+] Step 2: filemgr.so 80x24 split-pane rendered.",
                  flush=True)

            print("[*] Step 3: Testing Tag, Sort, Filter, Viewer (ASCII/Hex), "
                  "and Copy...", flush=True)
            # Row 0 = "..", Row 1 = "docs", Row 2 = "alpha.txt" -> j, j
            os.write(master, b"jj")
            drain_pty(master)
            os.write(master, b"t")
            out_t = read_until(master, b"Tag:1", timeout=5.0)
            if b"Tag:1" not in out_t:
                print(f"[-] Step 3: Tag failed. "
                      f"Buffer: {repr(out_t[-250:])}", flush=True)
                return False
            drain_pty(master)

            os.write(master, b"s")
            out_s = read_until(master, b"Sort:Ext", timeout=5.0)
            if b"Sort:Ext" not in out_s:
                print(f"[-] Step 3: Sort failed. "
                      f"Buffer: {repr(out_s[-250:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"ss")
            read_until(master, b"Sort:Name", timeout=5.0)
            drain_pty(master)

            # Filter to *.txt -> Row 0="..", Row 1="docs", Row 2="alpha.txt"
            os.write(master, b"f")
            read_until(master, b"Filter Mask", timeout=5.0)
            os.write(master, b"*.txt\r")
            out_f = read_until(master, b"Mask:*.txt", timeout=5.0)
            out_f += drain_pty(master)
            if b"alpha.txt" not in out_f or b"beta.c" in out_f:
                print(f"[-] Step 3: Filter *.txt failed. "
                      f"Buffer: {repr(out_f[-300:])}", flush=True)
                return False

            # Move to alpha.txt (Row 2) -> View ASCII & Hex
            os.write(master, b"jj")
            drain_pty(master)
            os.write(master, b"v")
            out_v = read_until(master, b"ALPHA_LINUX_CANARY_ONE", timeout=5.0)
            if b"ALPHA_LINUX_CANARY_ONE" not in out_v:
                print(f"[-] Step 3: ASCII View failed. "
                      f"Buffer: {repr(out_v[-250:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"h")
            out_h = read_until(master, b"Mode: HEX", timeout=5.0)
            if b"Mode: HEX" not in out_h:
                print(f"[-] Step 3: Hex toggle failed. "
                      f"Buffer: {repr(out_h[-250:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"q")
            read_until(master, b"[FILEMGR]", timeout=5.0)
            drain_pty(master)

            # Copy alpha.txt -> copy1.txt (and verify busy spinner)
            os.write(master, b"c")
            read_until(master, b"Copy To", timeout=5.0)
            os.write(master, b"copy1.txt\r")
            out_cp = read_until(master, b"copy1.txt", timeout=5.0)
            out_cp += drain_pty(master)
            if (not os.path.isfile(os.path.join(tmpdir, "copy1.txt"))
                    or b"Copying [|]" not in out_cp):
                print(f"[-] Step 3: copy1.txt or Copy spinner missing. "
                      f"Buffer: {repr(out_cp[-300:])}", flush=True)
                return False
            print("[+] Step 3: Tag, Sort, Filter, Viewer, Copy, and spinner "
                  "verified.", flush=True)

            print("[*] Step 4: Testing subdirectory descent (docs/) and '..' "
                  "ascent...", flush=True)
            # After Copy rescan, file_cur=0 (".."); Row 1 is "docs" -> j, Enter
            os.write(master, b"j")
            drain_pty(master)
            os.write(master, b"\r")
            out_d = read_until(master, b"subdoc.txt", timeout=5.0)
            drain_pty(master)
            if b"subdoc.txt" not in out_d:
                print(f"[-] Step 4: Subdir descent failed. "
                      f"Buffer: {repr(out_d[-300:])}", flush=True)
                return False
            # Row 0 is ".." -> Enter ascends back
            os.write(master, b"\r")
            out_u = read_until(master, b"alpha.txt", timeout=5.0)
            drain_pty(master)
            if b"alpha.txt" not in out_u:
                print(f"[-] Step 4: Parent ascent failed. "
                      f"Buffer: {repr(out_u[-300:])}", flush=True)
                return False
            # Full-screen Ctrl+K Help in 80x24 mode
            os.write(master, b"\x0b")
            out_h80 = read_until(master, b"Press any key", timeout=6.0)
            out_h80 += drain_pty(master)
            if (b"Keyboard Reference & Usage Guide (80x24)" not in out_h80
                    or b"Change Directory" not in out_h80
                    or b"Press any key" not in out_h80):
                print(f"[-] Step 4: 80x24 Ctrl+K help invalid. "
                      f"Buffer: {repr(out_h80[-350:])}", flush=True)
                return False
            os.write(master, b" ")
            read_until(master, b"filemgr.so", timeout=5.0)
            drain_pty(master)
            os.write(master, b"q")
            read_until(master, b"for about", timeout=5.0)
            os.write(master, b"\x11")
            proc.wait(timeout=5.0)
            print("[+] Step 4: Subdirectory nav & 80x24 Ctrl+K help "
                  "verified.", flush=True)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                proc.kill()
            os.close(master)

        print("[*] Step 5: Testing 120x40 3-pane Stats Panel and Direct [E]dit "
              "into se-linux...", flush=True)
        master, proc = spawn_se(se_bin, tmpdir, 40, 120)
        try:
            read_until(master, b"for about", timeout=6.0)
            drain_pty(master)
            os.write(master, b"2")
            read_until(master, b"120x40", timeout=5.0)
            drain_pty(master)
            os.write(master, b"\x10")
            read_until(master, b"FILEMGR", timeout=6.0)
            drain_pty(master)
            os.write(master, b"\r")
            out_w = read_until(master, b"filemgr.so", timeout=6.0)
            out_w += drain_pty(master)
            if (b"DIR   :" not in out_w or b"FILES :" not in out_w
                    or b"TAGGED:" not in out_w or b"120x40" not in out_w):
                print(f"[-] Step 5: 120x40 Stats Panel incomplete. "
                      f"Buffer: {repr(out_w[-350:])}", flush=True)
                return False
            # Full-screen Ctrl+K Help in 120x40 wide mode
            os.write(master, b"\x0b")
            out_h120 = read_until(master, b"Press any key", timeout=6.0)
            out_h120 += drain_pty(master)
            if (b"Usage Guide (120x40+ Wide Mode)" not in out_h120
                    or b"CHANGING DIRECTORIES" not in out_h120
                    or b"Press any key" not in out_h120):
                print(f"[-] Step 5: 120x40 Ctrl+K help invalid. "
                      f"Buffer: {repr(out_h120[-350:])}", flush=True)
                return False
            os.write(master, b" ")
            read_until(master, b"filemgr.so", timeout=5.0)
            drain_pty(master)
            # Row 0="..", Row 1="docs", Row 2="alpha.txt" -> j, j, e
            os.write(master, b"jj")
            drain_pty(master)
            os.write(master, b"e")
            out_ed = read_until(master, b"ALPHA_LINUX_CANARY_ONE", timeout=6.0)
            out_ed += drain_pty(master)
            if b"ALPHA_LINUX_CANARY_ONE" not in out_ed:
                print(f"[-] Step 5: Direct [E]dit into se-linux failed. "
                      f"Buffer: {repr(out_ed[-350:])}", flush=True)
                return False
            os.write(master, b"\x11")
            proc.wait(timeout=5.0)
            print("[+] Step 5: 120x40 3-pane Stats Panel and Direct [E]dit "
                  "verified.", flush=True)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                proc.kill()
            os.close(master)

        elapsed = time.time() - t0
        print(f"[+] All Linux FILEMGR.SO plugin tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
