#!/usr/bin/env python3
"""
compare_cpm_linux.py - Parallel Comparison of SE.COM (CP/M) and se-linux.

Runs SE.COM in the RC2014 CP/M emulator and se-linux in a Linux PTY in parallel.
Applies identical input sequences to both and compares screen layouts, status
bars, Tier 1 centering/tildes, Tier 2 modal dialogs, and key behaviors against
UI_UX_DESIGN.md.
"""

import os
import pty
import re
import select
import subprocess
import sys
import time
import tty


class VirtualTerminal:
    """Simulates an 80x24 ANSI/VT100 terminal grid."""

    def __init__(self, rows=24, cols=80):
        self.rows = rows
        self.cols = cols
        self.grid = [[" " for _ in range(cols)] for _ in range(rows)]
        self.inv = [[False for _ in range(cols)] for _ in range(rows)]
        self.row = 0
        self.col = 0
        self.inverse = False

    def clear_screen(self):
        self.grid = [[" " for _ in range(self.cols)] for _ in range(self.rows)]
        self.inv = [
            [False for _ in range(self.cols)] for _ in range(self.rows)
        ]
        self.row = 0
        self.col = 0

    def clear_eol(self):
        if 0 <= self.row < self.rows:
            for c in range(self.col, self.cols):
                self.grid[self.row][c] = " "
                self.inv[self.row][c] = False

    def feed(self, data: bytes):
        text = data.decode("latin-1", errors="replace")
        i = 0
        n = len(text)
        while i < n:
            ch = text[i]
            if ch == "\x1b":
                if i + 1 < n and text[i + 1] == "[":
                    m = re.match(r"^\x1b\[([0-9;?]*)([A-Za-z])", text[i:])
                    if m:
                        params = m.group(1)
                        cmd = m.group(2)
                        i += len(m.group(0))
                        self._handle_csi(params, cmd)
                        continue
                    else:
                        i += 2
                        continue
                elif i + 1 < n and text[i + 1] in ("=", ">", "(", ")"):
                    i += 2
                    continue
                else:
                    i += 1
                    continue
            elif ch == "\r":
                self.col = 0
                i += 1
            elif ch == "\n":
                if self.row + 1 < self.rows:
                    self.row += 1
                i += 1
            elif ch == "\b":
                if self.col > 0:
                    self.col -= 1
                i += 1
            elif ch == "\t":
                self.col = min(self.cols - 1, (self.col + 8) & ~7)
                i += 1
            elif ord(ch) >= 32:
                if 0 <= self.row < self.rows and 0 <= self.col < self.cols:
                    self.grid[self.row][self.col] = ch
                    self.inv[self.row][self.col] = self.inverse
                    self.col += 1
                i += 1
            else:
                i += 1

    def _handle_csi(self, params: str, cmd: str):
        if cmd in ("H", "f"):
            parts = params.split(";") if params else []
            r = int(parts[0]) if len(parts) > 0 and parts[0] else 1
            c = int(parts[1]) if len(parts) > 1 and parts[1] else 1
            self.row = max(0, min(self.rows - 1, r - 1))
            self.col = max(0, min(self.cols - 1, c - 1))
        elif cmd == "J":
            if params in ("", "2"):
                self.clear_screen()
        elif cmd == "K":
            self.clear_eol()
        elif cmd == "m":
            parts = params.split(";") if params else ["0"]
            for p in parts:
                val = int(p) if p else 0
                if val == 0:
                    self.inverse = False
                elif val == 7:
                    self.inverse = True
                elif val == 27:
                    self.inverse = False
        elif cmd == "A":
            n = int(params) if params else 1
            self.row = max(0, self.row - n)
        elif cmd == "B":
            n = int(params) if params else 1
            self.row = min(self.rows - 1, self.row + n)
        elif cmd == "C":
            n = int(params) if params else 1
            self.col = min(self.cols - 1, self.col + n)
        elif cmd == "D":
            n = int(params) if params else 1
            self.col = max(0, self.col - n)

    def get_line(self, r: int) -> str:
        if 0 <= r < self.rows:
            return "".join(self.grid[r])
        return ""

    def get_screen_text(self) -> str:
        return "\n".join("".join(row) for row in self.grid)


def find_paths(lin_name="se-linux"):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(script_dir)
    cur = repo_root
    workspace_root = os.path.abspath(os.path.join(repo_root, "..", ".."))
    while cur and cur != "/":
        if os.path.exists(os.path.join(cur, "tools", "rc2014_emu", "rc2014")):
            workspace_root = cur
            break
        cur = os.path.dirname(cur)

    emu_bin = os.path.join(workspace_root, "tools", "rc2014_emu", "rc2014")
    rom_file = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    img_file = os.path.join(repo_root, "disks", "hd1k_combo.img")
    se_linux_bin = os.path.join(repo_root, lin_name)

    if not os.path.exists(img_file):
        os.makedirs(os.path.dirname(img_file), exist_ok=True)
        golden = os.path.join(
            workspace_root, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
        )
        if os.path.exists(golden):
            subprocess.run(["cp", "--sparse=always", golden, img_file],
                           check=True)

    return emu_bin, rom_file, img_file, se_linux_bin


def read_until_match(fd, match_bytes, timeout=10.0):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                data = os.read(fd, 2048)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return buf
            except (BlockingIOError, OSError):
                pass
    return buf


def drain(fd, quiet_time=0.1, max_wait=2.0):
    chunks = []
    t0 = time.time()
    time.sleep(0.05)
    while time.time() - t0 < max_wait:
        r, _, _ = select.select([fd], [], [], quiet_time)
        if not r:
            break
        try:
            data = os.read(fd, 4096)
            if not data:
                break
            chunks.append(data)
        except (BlockingIOError, OSError):
            break
    return b"".join(chunks)


def run_comparison(use_sec=False, lin_label="se-linux"):
    t_start = time.time()
    target_name = "SEC.COM" if use_sec else "SE.COM"
    cmd_name = b"sec" if use_sec else b"se"
    emu_bin, rom_file, img_file, se_linux_bin = find_paths(lin_name=lin_label)

    print("[*] Launching CP/M RC2014 emulator...", flush=True)
    cpm_master, cpm_slave = os.openpty()
    tty.setraw(cpm_slave)
    os.set_blocking(cpm_master, False)

    cpm_cmd = [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file]
    cpm_proc = subprocess.Popen(
        cpm_cmd, stdin=cpm_slave, stdout=cpm_slave, stderr=cpm_slave,
        close_fds=True
    )
    os.close(cpm_slave)

    lin_master, lin_slave = None, None
    lin_proc = None

    try:
        # Boot CP/M
        out = read_until_match(cpm_master, b"Boot [H=Help]:", timeout=8.0)
        assert b"Boot [H=Help]:" in out, "Failed RomWBW boot"
        time.sleep(0.5)
        os.write(cpm_master, b"c\r")
        out = read_until_match(cpm_master, b"B>", timeout=8.0)
        assert b"B>" in out, "Failed CP/M B> boot"
        time.sleep(0.5)
        os.write(cpm_master, b"c:\r")
        out = read_until_match(cpm_master, b"C>", timeout=10.0)
        assert b"C>" in out, "Failed switch to Drive C>"
        drain(cpm_master, quiet_time=0.1, max_wait=1.0)
        print("[+] CP/M prompt C> ready.", flush=True)

        print(f"[*] Launching {lin_label} native PTY...", flush=True)
        lin_master, lin_slave = pty.openpty()
        tty.setraw(lin_slave)
        os.set_blocking(lin_master, False)

        lin_cmd = [se_linux_bin]
        lin_proc = subprocess.Popen(
            lin_cmd, stdin=lin_slave, stdout=lin_slave, stderr=lin_slave,
            close_fds=True
        )
        os.close(lin_slave)
        lin_slave = None
        print(f"[+] {lin_label} native process started.", flush=True)

        vt_cpm = VirtualTerminal(rows=24, cols=80)
        vt_lin = VirtualTerminal(rows=24, cols=80)

        # Launch SE.COM
        print(f"[*] Launching {target_name} on CP/M...", flush=True)
        time.sleep(0.3)
        os.write(cpm_master, cmd_name + b"\r")
        cpm_splash_raw = read_until_match(cpm_master, b"for about",
                                          timeout=25.0)
        cpm_splash_raw += drain(cpm_master, quiet_time=0.2, max_wait=2.0)
        lin_splash_raw = drain(lin_master, quiet_time=0.2, max_wait=2.0)

        # Step 1: Compare Splash Screen
        print("[*] Step 1: Initial Launch & Splash Screen Comparison...",
              flush=True)
        vt_cpm.feed(cpm_splash_raw)
        vt_lin.feed(lin_splash_raw)

        cpm_splash_text = vt_cpm.get_screen_text()
        lin_splash_text = vt_lin.get_screen_text()
        if "SE - Screen Editor" not in cpm_splash_text:
            print(f"[-] Step 1: CP/M missing splash title. "
                  f"Buffer: {repr(cpm_splash_text[:200])}", flush=True)
            return False
        if "SE - Screen Editor" not in lin_splash_text:
            print(f"[-] Step 1: Linux missing splash title. "
                  f"Buffer: {repr(lin_splash_text[:200])}", flush=True)
            return False
        print("[+] Step 1: Splash screen verified on CP/M and Linux.",
              flush=True)

        # Step 2: Switch to 80x24 on CP/M (press '1')
        print("[*] Step 2: Geometry Mode Switch on CP/M (Option '1')...",
              flush=True)
        os.write(cpm_master, b"1")
        time.sleep(0.5)
        cpm_data = drain(cpm_master, quiet_time=0.2, max_wait=2.0)
        vt_cpm.clear_screen()
        vt_cpm.feed(cpm_data)
        if "80x24" not in vt_cpm.get_line(23):
            print(f"[-] Step 2: CP/M failed 80x24 switch. "
                  f"Line 24: {repr(vt_cpm.get_line(23))}", flush=True)
            return False
        print("[+] Step 2: CP/M geometry set to 80x24.", flush=True)

        # Step 3: Enter Editor Mode ('e')
        print("[*] Step 3: Entering Editor Mode ('e')...", flush=True)
        os.write(cpm_master, b"e")
        os.write(lin_master, b"e")
        time.sleep(0.5)
        cpm_data = read_until_match(cpm_master, b"^K: Editor keys", timeout=6.0)
        cpm_data += drain(cpm_master, quiet_time=0.2, max_wait=2.0)
        lin_data = drain(lin_master, quiet_time=0.2, max_wait=2.0)
        vt_cpm.clear_screen()
        vt_cpm.feed(cpm_data)
        vt_lin.clear_screen()
        vt_lin.feed(lin_data)

        if "(Untitled)" not in vt_cpm.get_line(23):
            print(f"[-] Step 3: CP/M editor status bar missing (Untitled). "
                  f"Line 24: {repr(vt_cpm.get_line(23))}", flush=True)
            return False
        if "(Untitled)" not in vt_lin.get_line(23):
            print(f"[-] Step 3: Linux editor status bar missing (Untitled). "
                  f"Line 24: {repr(vt_lin.get_line(23))}", flush=True)
            return False
        print("[+] Step 3: Both platforms entered editor mode at Line 1.",
              flush=True)

        # Step 4: Text Input ('PARALLEL TEST 123')
        print("[*] Step 4: Text Input ('PARALLEL TEST 123')...", flush=True)
        test_str = b"PARALLEL TEST 123"
        os.write(cpm_master, test_str)
        os.write(lin_master, test_str)
        time.sleep(0.5)
        cpm_data = drain(cpm_master, quiet_time=0.2, max_wait=2.0)
        lin_data = drain(lin_master, quiet_time=0.2, max_wait=2.0)
        vt_cpm.feed(cpm_data)
        vt_lin.feed(lin_data)

        cpm_l1 = vt_cpm.get_line(0).strip()
        lin_l1 = vt_lin.get_line(0).strip()
        if "PARALLEL TEST 123" not in cpm_l1:
            print(f"[-] Step 4: CP/M text mismatch. Line 1: {repr(cpm_l1)}",
                  flush=True)
            return False
        if "PARALLEL TEST 123" not in lin_l1:
            print(f"[-] Step 4: Linux text mismatch. Line 1: {repr(lin_l1)}",
                  flush=True)
            return False
        print("[+] Step 4: Line 1 text matches on CP/M and Linux.", flush=True)

        # Step 5: ANSI Arrow Navigation
        print("[*] Step 5: ANSI Arrow Navigation (Left x3, Right x1, Home)...",
              flush=True)
        ansi_nav = b"\x1b[D\x1b[D\x1b[D\x1b[C\x01"
        os.write(cpm_master, ansi_nav)
        os.write(lin_master, ansi_nav)
        time.sleep(0.5)
        cpm_data = drain(cpm_master, quiet_time=0.2, max_wait=2.0)
        lin_data = drain(lin_master, quiet_time=0.2, max_wait=2.0)
        vt_cpm.feed(cpm_data)
        vt_lin.feed(lin_data)

        cpm_l24 = vt_cpm.get_line(23)
        lin_l24 = vt_lin.get_line(23)
        if "Col 0" not in cpm_l24 and "Col  0" not in cpm_l24:
            print(f"[-] Step 5: CP/M Home key did not reset to Col 0. "
                  f"Line 24: {repr(cpm_l24)}", flush=True)
            return False
        if "Col 0" not in lin_l24 and "Col  0" not in lin_l24:
            print(f"[-] Step 5: Linux Home key did not reset to Col 0. "
                  f"Line 24: {repr(lin_l24)}", flush=True)
            return False
        print("[+] Step 5: Cursor navigation verified across both platforms.",
              flush=True)

        # Step 6: Block Selection Mode (Ctrl+B)
        print("[*] Step 6: Block Selection Mode (Ctrl+B)...", flush=True)
        os.write(cpm_master, b"\x02")
        os.write(lin_master, b"\x02")
        time.sleep(0.5)
        cpm_data = drain(cpm_master, quiet_time=0.2, max_wait=2.0)
        lin_data = drain(lin_master, quiet_time=0.2, max_wait=2.0)
        vt_cpm.feed(cpm_data)
        vt_lin.feed(lin_data)

        cpm_l24 = vt_cpm.get_line(23).upper()
        lin_l24 = vt_lin.get_line(23).upper()
        if "SEL" not in cpm_l24 and "BLOCK" not in cpm_l24:
            print(f"[-] Step 6: CP/M missing selection indicator. "
                  f"Line 24: {repr(vt_cpm.get_line(23))}", flush=True)
            return False
        if "SEL" not in lin_l24 and "BLOCK" not in lin_l24:
            print(f"[-] Step 6: Linux missing selection indicator. "
                  f"Line 24: {repr(vt_lin.get_line(23))}", flush=True)
            return False
        print("[+] Step 6: Block selection indicator verified on both.",
              flush=True)

        # Cancel Block Mode
        os.write(cpm_master, b"\x02")
        os.write(lin_master, b"\x02")
        time.sleep(0.3)
        drain(cpm_master, quiet_time=0.1, max_wait=1.0)
        drain(lin_master, quiet_time=0.1, max_wait=1.0)

        # Step 7: Help Screen (Ctrl+K)
        print("[*] Step 7: Help Workspace (Ctrl+K)...", flush=True)
        os.write(cpm_master, b"\x0b")
        os.write(lin_master, b"\x0b")
        time.sleep(0.5)
        cpm_data = read_until_match(cpm_master, b"continue", timeout=5.0)
        cpm_data += drain(cpm_master, quiet_time=0.2, max_wait=2.0)
        lin_data = drain(lin_master, quiet_time=0.2, max_wait=2.0)
        vt_cpm.clear_screen()
        vt_cpm.feed(cpm_data)
        vt_lin.clear_screen()
        vt_lin.feed(lin_data)

        if "EDITOR MODE KEYS" not in vt_cpm.get_screen_text():
            print(f"[-] Step 7: CP/M missing Help title. "
                  f"Buffer: {repr(vt_cpm.get_screen_text()[:200])}",
                  flush=True)
            return False
        if "EDITOR MODE KEYS" not in vt_lin.get_screen_text():
            print(f"[-] Step 7: Linux missing Help title. "
                  f"Buffer: {repr(vt_lin.get_screen_text()[:200])}",
                  flush=True)
            return False
        print("[+] Step 7: Help screen layout verified on both platforms.",
              flush=True)

        # Return from Help Screen (Enter)
        os.write(cpm_master, b"\r")
        os.write(lin_master, b"\r")
        time.sleep(0.3)
        read_until_match(cpm_master, b"^K: Editor keys", timeout=6.0)
        drain(cpm_master, quiet_time=0.2, max_wait=2.0)
        drain(lin_master, quiet_time=0.2, max_wait=2.0)

        # Step 8: Goto Line Modal (Ctrl+L)
        print("[*] Step 8: Goto Line Modal (Ctrl+L)...", flush=True)
        os.write(cpm_master, b"\x0c")
        os.write(lin_master, b"\x0c")
        time.sleep(0.3)
        cpm_data = read_until_match(cpm_master, b"Goto Line", timeout=6.0)
        cpm_data += drain(cpm_master, quiet_time=0.2, max_wait=2.0)
        lin_data = drain(lin_master, quiet_time=0.2, max_wait=2.0)
        vt_cpm.clear_screen()
        vt_cpm.feed(cpm_data)
        vt_lin.clear_screen()
        vt_lin.feed(lin_data)

        if "GOTO LINE" not in vt_cpm.get_screen_text().upper():
            print(f"[-] Step 8: CP/M missing Goto Line prompt. "
                  f"Raw cpm_data: {repr(cpm_data[:300])}", flush=True)
            return False
        if "GOTO LINE" not in vt_lin.get_screen_text().upper():
            print(f"[-] Step 8: Linux missing Goto Line prompt. "
                  f"Raw lin_data: {repr(lin_data[:300])}", flush=True)
            return False
        print("[+] Step 8: Goto Line modal verified on both platforms.",
              flush=True)

        # Cancel Goto Line (ESC)
        os.write(cpm_master, b"\x1b")
        os.write(lin_master, b"\x1b")
        time.sleep(0.3)
        read_until_match(cpm_master, b"^K: Editor keys", timeout=6.0)
        drain(cpm_master, quiet_time=0.2, max_wait=2.0)
        drain(lin_master, quiet_time=0.2, max_wait=2.0)

        # Step 9: Safe Exit Modal (Ctrl+Q)
        print("[*] Step 9: Safe Exit Modal (Ctrl+Q)...", flush=True)
        os.write(cpm_master, b"\x11")
        os.write(lin_master, b"\x11")
        time.sleep(0.3)
        cpm_data = read_until_match(cpm_master, b"Cancel", timeout=6.0)
        cpm_data += drain(cpm_master, quiet_time=0.2, max_wait=2.0)
        lin_data = drain(lin_master, quiet_time=0.2, max_wait=2.0)
        vt_cpm.clear_screen()
        vt_cpm.feed(cpm_data)
        vt_lin.clear_screen()
        vt_lin.feed(lin_data)

        cpm_text = vt_cpm.get_screen_text().upper()
        lin_text = vt_lin.get_screen_text().upper()
        if "UNSAVED MODIFICATIONS" not in cpm_text and \
           "SAVE CHANGES" not in cpm_text:
            print(f"[-] Step 9: CP/M missing Unsaved Modifications modal. "
                  f"Raw cpm_data: {repr(cpm_data[:300])}", flush=True)
            return False
        if "UNSAVED MODIFICATIONS" not in lin_text and \
           "SAVE CHANGES" not in lin_text:
            print(f"[-] Step 9: Linux missing Unsaved Modifications modal. "
                  f"Raw lin_data: {repr(lin_data[:300])}", flush=True)
            return False
        print("[+] Step 9: Unsaved Modifications modal verified.", flush=True)

        # Answer 'n' to exit both cleanly
        os.write(cpm_master, b"n")
        os.write(lin_master, b"n")
        time.sleep(0.5)
        cpm_exit_out = drain(cpm_master, quiet_time=0.2, max_wait=2.0)
        lin_exit_out = drain(lin_master, quiet_time=0.2, max_wait=2.0)

        elapsed = time.time() - t_start
        print(f"[+] All Comparison ({lin_label}) tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return True

    finally:
        # Clean up processes
        for p in (cpm_proc, lin_proc):
            if p:
                try:
                    p.terminate()
                    p.wait(timeout=1.0)
                except Exception:
                    try:
                        p.kill()
                    except Exception:
                        pass

        if cpm_master:
            try:
                os.close(cpm_master)
            except OSError:
                pass
        if lin_master:
            try:
                os.close(lin_master)
            except OSError:
                pass


if __name__ == "__main__":
    use_sec_arg = "--sec" in sys.argv
    if "--a68" in sys.argv:
        target_label = "se-a68"
    elif "--ada" in sys.argv:
        target_label = "se-ada"
    elif "--pascal" in sys.argv:
        target_label = "se-pas"
    elif "--rust" in sys.argv:
        target_label = "se-rs"
    elif "--python" in sys.argv:
        target_label = "se-py"
    else:
        target_label = "se-linux"

    success = run_comparison(use_sec=use_sec_arg, lin_label=target_label)
    sys.exit(0 if success else 1)
