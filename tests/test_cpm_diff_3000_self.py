#!/usr/bin/env python3
"""
tests/test_cpm_diff_3000_self.py - 3,000-Line Self-Comparison Grid Audit

Generates a 3,000-line text file (SELF3000.TXT, ~78 KB, varying line lengths
0..80 chars), loads it in SE.COM, compares SELF3000.TXT against itself via
DIFF.PRL, and strictly audits the virtual 80x24 terminal grid for any screen
corruption, divider misalignment, status bar overflow, or line wraps across
initial view, horizontal panning, Page Down, Bottom ('G'), End, and Home.
"""

import os
import re
import select
import subprocess
import sys
import time
import tty


def build_3000_line_file():
    """Generate a 3,000-line CRLF file (~120 KB) with 0..100 char lines."""
    # 12-length pattern spanning 0..100 chars (avg ~38 chars -> ~120 KB total)
    pattern = [0, 1, 5, 10, 18, 25, 37, 45, 57, 79, 80, 100]
    lines = []
    for i in range(3000):
        target = pattern[i % len(pattern)]
        if target == 0:
            lines.append(b"")
        else:
            prefix = f"L{i+1:04d}_".encode("ascii")
            if len(prefix) >= target:
                lines.append(prefix[:target])
            else:
                rem = target - len(prefix)
                tail = b"_END"
                if rem > len(tail):
                    lines.append(prefix + (b"x" * (rem - len(tail))) + tail)
                else:
                    lines.append(prefix + (b"x" * rem))
    return b"\r\n".join(lines) + b"\r\n"


class VirtualScreen:
    CSI_RE = re.compile(rb"\x1b\[([?0-9;]*)([A-Za-z])")

    def __init__(self, cols, rows):
        self.cols = cols
        self.rows = rows
        self.grid = [[" "] * cols for _ in range(rows)]
        self.r = 0
        self.c = 0
        self.wrap_events = 0
        self.wrap_details = []

    def feed(self, data):
        i = 0
        n = len(data)
        while i < n:
            b = data[i]
            if b == 0x1B and i + 1 < n and data[i + 1] == ord("["):
                m = self.CSI_RE.match(data, i)
                if m:
                    params = m.group(1).decode("ascii", errors="ignore")
                    cmd = chr(m.group(2)[0])
                    self._handle_csi(params, cmd)
                    i = m.end()
                    continue
            if b == 0x0D:
                self.c = 0
            elif b == 0x0A:
                if self.r < self.rows - 1:
                    self.r += 1
            elif 32 <= b <= 126:
                if self.c >= self.cols:
                    self.wrap_events += 1
                    if len(self.wrap_details) < 10:
                        self.wrap_details.append(
                            (self.r + 1, chr(b), self.row_str(self.r))
                        )
                    self.c = 0
                    if self.r < self.rows - 1:
                        self.r += 1
                self.grid[self.r][self.c] = chr(b)
                self.c += 1
            i += 1

    def _handle_csi(self, params, cmd):
        if cmd in ("H", "f"):
            parts = [p for p in params.split(";") if p]
            row = int(parts[0]) - 1 if len(parts) >= 1 else 0
            col = int(parts[1]) - 1 if len(parts) >= 2 else 0
            self.r = max(0, min(self.rows - 1, row))
            self.c = max(0, min(self.cols - 1, col))
        elif cmd == "J" and params == "2":
            self.grid = [[" "] * self.cols for _ in range(self.rows)]
        elif cmd == "K":
            for col in range(self.c, self.cols):
                self.grid[self.r][col] = " "

    def row_str(self, row_idx):
        return "".join(self.grid[row_idx])


def audit_diff_screen(screen, label):
    cols = screen.cols
    rows = screen.rows
    pane_w = (cols - 1) // 2
    errors = []

    hdr = screen.row_str(0)
    if not hdr.startswith(" [DIFF] "):
        errors.append(f"Row 1 header invalid: {repr(hdr)}")

    sep = screen.row_str(1)
    expected_sep = ("-" * pane_w) + "+" + ("-" * pane_w) + " "
    if sep != expected_sep:
        errors.append(f"Row 2 separator mismatch: got {repr(sep)}")

    valid_div = ("|", "<", ">")
    valid_ind = ("=", "-", "+", "~")
    for r in range(2, rows - 1):
        line = screen.row_str(r)
        if line[pane_w] not in valid_div:
            errors.append(
                f"Row {r+1} divider misaligned at col {pane_w}: "
                f"got {repr(line[pane_w])} in {repr(line)}"
            )
        if line[0] not in valid_ind:
            errors.append(
                f"Row {r+1} left indicator invalid at col 0: "
                f"got {repr(line[0])} in {repr(line)}"
            )
        if line[pane_w + 1] not in valid_ind:
            errors.append(
                f"Row {r+1} right indicator invalid at col {pane_w+1}: "
                f"got {repr(line[pane_w+1])} in {repr(line)}"
            )
        if line[cols - 1] != " ":
            errors.append(
                f"Row {r+1} trailing col {cols-1} has debris: "
                f"{repr(line[cols-1])} in {repr(line)}"
            )

    sb = screen.row_str(rows - 1)
    lpad = (cols - 78) // 2
    if sb[lpad:lpad + 2] != "| " or sb[lpad + 76:lpad + 78] != " |":
        errors.append(f"Row {rows} status bar enclosure misaligned: {repr(sb)}")

    if errors:
        print(f"[-] Screen audit FAILED ({label}):", flush=True)
        for err in errors[:10]:
            print(f"    {err}", flush=True)
        return False
    return True


def find_paths():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(script_dir)
    workspace_root = os.path.abspath(os.path.join(repo_root, "..", ".."))
    if not os.path.isdir(os.path.join(workspace_root, "tools")):
        workspace_root = os.path.abspath(
            os.path.join(repo_root, "..", "screen_editor")
        )

    emu_bin = os.path.join(workspace_root, "tools", "rc2014_emu", "rc2014")
    rom_file = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    golden_img = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
    )
    img_dir = os.path.join(repo_root, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.isfile(img_file):
        os.makedirs(img_dir, exist_ok=True)
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    se_bin = os.path.join(repo_root, "SE.COM")
    diff_bin = os.path.join(repo_root, "plugins", "DIFF.PRL")
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )
    return emu_bin, rom_file, img_file, se_bin, diff_bin, cpmcp_bin, cpmrm_bin


def read_until(master_fd, match_bytes, timeout=12.0):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([master_fd], [], [], 0.03)
        if r:
            try:
                data = os.read(master_fd, 4096)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return True, buf
            except (BlockingIOError, OSError):
                pass
    return False, buf


def drain_all(master_fd, quiet_time=0.2):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < quiet_time:
        r, _, _ = select.select([master_fd], [], [], 0.02)
        if r:
            try:
                chunk = os.read(master_fd, 4096)
                if chunk:
                    buf += chunk
                    t0 = time.time()
            except (BlockingIOError, OSError):
                break
    return buf


def inject_file(cpmrm_bin, cpmcp_bin, img_file, local_path, cpm_name):
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{cpm_name}"],
        stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, local_path, f"0:{cpm_name}"],
        check=True, stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL
    )


def boot_emulator(emu_bin, rom_file, img_file):
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    proc = subprocess.Popen(
        [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file],
        stdin=slave, stdout=slave, stderr=slave, close_fds=True
    )
    os.close(slave)

    ok, _ = read_until(master, b"Boot [H=Help]:", timeout=20.0)
    if not ok:
        return None, None
    time.sleep(0.3)
    os.write(master, b"c\r")
    ok, _ = read_until(master, b"B>", timeout=20.0)
    if not ok:
        return None, None
    time.sleep(0.3)
    os.write(master, b"c:\r")
    ok, _ = read_until(master, b"C>", timeout=12.0)
    if not ok:
        return None, None
    time.sleep(0.3)
    drain_all(master)
    return proc, master


def shutdown_emulator(proc, master):
    try:
        proc.terminate()
        proc.wait(timeout=3.0)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        os.close(master)
    except OSError:
        pass


def send_and_audit(master, screen, key_bytes, match_bytes, label, timeout=20.0):
    os.write(master, key_bytes)
    ok, out = read_until(master, match_bytes, timeout=timeout)
    out += drain_all(master, quiet_time=0.25)
    screen.feed(out)
    if not ok:
        print(f"[-] {label}: Timed out waiting for {match_bytes!r}. "
              f"Buffer: {repr(out[-300:])}", flush=True)
        return False
    return audit_diff_screen(screen, label)


def main():
    t_start = time.time()
    (emu_bin, rom_file, img_file, se_bin,
     diff_bin, cpmcp_bin, cpmrm_bin) = find_paths()

    print("[*] Step 1: Generating 3,000-line SELF3000.TXT...", flush=True)
    doc_bytes = build_3000_line_file()
    tmp_dir = "/tmp/se_diff_3000_self"
    os.makedirs(tmp_dir, exist_ok=True)
    doc_path = os.path.join(tmp_dir, "SELF3000.TXT")
    cfg_path = os.path.join(tmp_dir, "PLUGIN.CFG")

    with open(doc_path, "wb") as f:
        f.write(doc_bytes)
    cfg_data = (
        b"SLOT0=DIFF.PRL\r\n"
        b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
        b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
    )
    cfg_data += b"\x1a" * (128 - (len(cfg_data) % 128))
    with open(cfg_path, "wb") as f:
        f.write(cfg_data)

    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:SE.CFG"],
        stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL
    )
    inject_file(cpmrm_bin, cpmcp_bin, img_file, se_bin, "SE.COM")
    inject_file(cpmrm_bin, cpmcp_bin, img_file, diff_bin, "DIFF.PRL")
    inject_file(cpmrm_bin, cpmcp_bin, img_file, cfg_path, "PLUGIN.CFG")
    inject_file(cpmrm_bin, cpmcp_bin, img_file, doc_path, "SELF3000.TXT")
    print(f"[+] Step 1: Injected SELF3000.TXT ({len(doc_bytes)} B, 3000L).",
          flush=True)

    print("[*] Step 2: Booting RomWBW CP/M emulator (80x24)...", flush=True)
    proc, master = boot_emulator(emu_bin, rom_file, img_file)
    if proc is None:
        print("[-] Step 2: Emulator failed to boot.", flush=True)
        return 1
    print("[+] Step 2: Booted on C>.", flush=True)

    screen = VirtualScreen(80, 24)
    try:
        print("[*] Step 3: Loading 3,000-line SELF3000.TXT in SE.COM...",
              flush=True)
        t_load = time.time()
        os.write(master, b"se SELF3000.TXT\r")
        ok, out = read_until(master, b"1/3000", timeout=300.0)
        if not ok:
            print(f"[-] Step 3: SE.COM failed to load SELF3000.TXT. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master, quiet_time=1.5)
        print(f"[+] Step 3: Loaded SELF3000.TXT in {time.time()-t_load:.1f}s.",
              flush=True)

        print("[*] Step 4: Diffing SELF3000.TXT against SELF3000.TXT...",
              flush=True)
        os.write(master, b"\x10")
        ok, out = read_until(master, b"DIFF", timeout=10.0)
        if not ok:
            print(f"[-] Step 4: Plugin menu missing DIFF. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        os.write(master, b"0\r")
        ok, out = read_until(master, b"Enter filename to compare:",
                             timeout=10.0)
        if not ok:
            print(f"[-] Step 4: Compare dialog missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        if not send_and_audit(master, screen, b"SELF3000.TXT\r",
                              b"^K: Diff keys", "Step 4 initial col 0",
                              timeout=60.0):
            return 1
        # Verify all visible data rows show '=' on both panes (identical file)
        for r in range(2, 23):
            row = screen.row_str(r)
            if row[0] != "=" or row[40] != "=":
                print(f"[-] Step 4: Row {r+1} expected '=' on both panes, "
                      f"got {repr(row)}", flush=True)
                return 1
        print("[+] Step 4: Initial 3,000-line self-diff verified (all '=').",
              flush=True)

        print("[*] Step 5: Testing End on 100-char row, paging, & panning...",
              flush=True)
        # Move down to row 11 (100-char line) and jump to End ([Pan +63])
        for _ in range(11):
            if not send_and_audit(master, screen, b"\x1b[B", b"^K: Diff keys",
                                  "Step 5 Down to 100-char row"):
                return 1
        if not send_and_audit(master, screen, b"\x1b[F", b"[Pan +63]",
                              "Step 5 End on 100-char line"):
            return 1
        if not send_and_audit(master, screen, b"\x1b[H", b"^K: Diff keys",
                              "Step 5 Home from 100-char line"):
            return 1
        for pg in range(1, 5):
            if not send_and_audit(master, screen, b"\x1b[6~", b"^K: Diff keys",
                                  f"Step 5 Page Down #{pg}"):
                return 1
        if not send_and_audit(master, screen, b"G", b"^K: Diff keys",
                              "Step 5 Jump Bottom"):
            return 1
        for col in range(1, 6):
            tag = f"[Pan +{col}]".encode("ascii")
            if not send_and_audit(master, screen, b"\x1b[C", tag,
                                  f"Step 5 Right Arrow col {col}"):
                return 1
        if not send_and_audit(master, screen, b"\x1b[H", b"^K: Diff keys",
                              "Step 5 Home key"):
            return 1
        print("[+] Step 5: 100-char End/Home, Paging, Bottom, & Panning OK!",
              flush=True)

        print("[*] Step 6: Checking wrap count across entire session...",
              flush=True)
        if screen.wrap_events > 0:
            print(f"[-] Step 6: Detected {screen.wrap_events} unexpected "
                  f"terminal wraps: {screen.wrap_details}", flush=True)
            return 1
        print("[+] Step 6: Zero terminal line wraps detected.", flush=True)

    finally:
        shutdown_emulator(proc, master)

    elapsed = time.time() - t_start
    print(f"[+] All DIFF 3,000-line self-diff tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
