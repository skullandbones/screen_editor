#!/usr/bin/env python3
"""
tests/test_cpm_diff_300_lines.py - 300-Line Variable-Length Diff Stress Test

Diffs two 300-line text files (VAR300A.TXT & VAR300B.TXT) containing lines
varying from 0 to 100 characters (~16 KB each, exceeding MAX_DIFF_LINES=256
and MAX_DOC_B_STORAGE=12288) to detect and diagnose any screen corruption,
divider misalignment, status bar corruption, or buffer overflow.
"""

import os
import re
import select
import subprocess
import sys
import time
import tty


def make_line(prefix, total_len, fill_char="x"):
    if total_len <= 0:
        return b""
    if len(prefix) >= total_len:
        return prefix[:total_len]
    rem = total_len - len(prefix)
    tail = b"_END"
    if rem > len(tail):
        body = (fill_char.encode("ascii") * (rem - len(tail))) + tail
    else:
        body = fill_char.encode("ascii") * rem
    return prefix + body


def build_300_line_files():
    """Generate two 300-line CRLF files with lengths varying from 0 to 100."""
    base_lengths = [
        0, 1, 2, 10, 25, 36, 37, 38, 39, 40,
        45, 50, 56, 57, 58, 59, 60, 70, 78, 79,
        80, 85, 90, 99, 100, 0, 5, 18, 37, 38,
        55, 57, 58, 64, 72, 80, 88, 95, 100, 12,
        0, 3, 37, 57, 77, 81, 92, 98, 100, 42,
    ]
    lines_a = []
    lines_b = []
    i = 0
    while len(lines_a) < 300 or len(lines_b) < 300:
        target_len = base_lengths[i % len(base_lengths)]
        tag = f"L{i+1:03d}_".encode("ascii")
        kind = i % 7
        if kind == 0:
            line = make_line(tag, target_len, "m")
            if len(lines_a) < 300:
                lines_a.append(line)
            if len(lines_b) < 300:
                lines_b.append(line)
        elif kind == 1:
            if len(lines_a) < 300:
                lines_a.append(make_line(tag, target_len, "a"))
            if len(lines_b) < 300:
                lines_b.append(make_line(tag, target_len, "b"))
        elif kind == 2:
            if len(lines_a) < 300:
                lines_a.append(make_line(tag, max(0, target_len - 15), "s"))
            if len(lines_b) < 300:
                lines_b.append(make_line(tag, target_len, "L"))
        elif kind == 3:
            if len(lines_a) < 300:
                lines_a.append(make_line(tag, target_len, "L"))
            if len(lines_b) < 300:
                lines_b.append(make_line(tag, max(0, target_len - 15), "s"))
        elif kind == 4:
            if len(lines_a) < 300:
                lines_a.append(make_line(b"AONLY_" + tag, target_len, "A"))
        elif kind == 5:
            if len(lines_b) < 300:
                lines_b.append(make_line(b"BONLY_" + tag, target_len, "B"))
        else:
            line = make_line(tag, target_len, "e")
            if len(lines_a) < 300:
                lines_a.append(line)
            if len(lines_b) < 300:
                lines_b.append(line)
        i += 1

    return b"\r\n".join(lines_a) + b"\r\n", b"\r\n".join(lines_b) + b"\r\n"


class VirtualScreen:
    CSI_RE = re.compile(rb"\x1b\[([?0-9;]*)([A-Za-z])")

    def __init__(self, cols, rows):
        self.cols = cols
        self.rows = rows
        self.grid = [[" "] * cols for _ in range(rows)]
        self.r = 0
        self.c = 0
        self.wrap_events = 0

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
                data = os.read(master_fd, 2048)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return True, buf
            except (BlockingIOError, OSError):
                pass
    return False, buf


def drain_all(master_fd, quiet_time=0.15):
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


def send_and_audit(master, screen, key_bytes, match_bytes, label, timeout=15.0):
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

    print("[*] Step 1: Generating 2 x 300-line files (0..100 chars/line)...",
          flush=True)
    doc_a_bytes, doc_b_bytes = build_300_line_files()
    tmp_dir = "/tmp/se_diff_300_test"
    os.makedirs(tmp_dir, exist_ok=True)
    doc_a_path = os.path.join(tmp_dir, "VAR300A.TXT")
    doc_b_path = os.path.join(tmp_dir, "VAR300B.TXT")
    cfg_path = os.path.join(tmp_dir, "PLUGIN.CFG")

    with open(doc_a_path, "wb") as f:
        f.write(doc_a_bytes)
    with open(doc_b_path, "wb") as f:
        f.write(doc_b_bytes)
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
    inject_file(cpmrm_bin, cpmcp_bin, img_file, doc_a_path, "VAR300A.TXT")
    inject_file(cpmrm_bin, cpmcp_bin, img_file, doc_b_path, "VAR300B.TXT")
    print(f"[+] Step 1: Injected VAR300A.TXT ({len(doc_a_bytes)} B) & "
          f"VAR300B.TXT ({len(doc_b_bytes)} B).", flush=True)

    print("[*] Step 2: Booting RomWBW CP/M emulator (80x24)...", flush=True)
    proc, master = boot_emulator(emu_bin, rom_file, img_file)
    if proc is None:
        print("[-] Step 2: Emulator failed to boot.", flush=True)
        return 1
    print("[+] Step 2: Booted on C>.", flush=True)

    screen = VirtualScreen(80, 24)
    try:
        print("[*] Step 3: Launching SE.COM VAR300A.TXT and diffing VAR300B...",
              flush=True)
        os.write(master, b"se VAR300A.TXT\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=60.0)
        if not ok:
            print(f"[-] Step 3: SE.COM failed to load VAR300A.TXT. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master, quiet_time=1.5)
        os.write(master, b"\x10")
        ok, out = read_until(master, b"DIFF", timeout=10.0)
        if not ok:
            print(f"[-] Step 3: Plugin menu missing DIFF. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        os.write(master, b"0\r")
        ok, out = read_until(master, b"Enter filename to compare:",
                             timeout=10.0)
        if not ok:
            print(f"[-] Step 3: Compare dialog missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        if not send_and_audit(master, screen, b"VAR300B.TXT\r",
                              b"^K: Diff keys", "Step 3 initial col 0",
                              timeout=45.0):
            return 1
        print("[+] Step 3: Initial 300-line diff grid verified.", flush=True)

        print("[*] Step 4: Paging down across the entire diff (incl. end)...",
              flush=True)
        for pg in range(1, 16):
            if not send_and_audit(master, screen, b"\x1b[6~", b"^K: Diff keys",
                                  f"Step 4 Page Down #{pg}"):
                return 1
        print("[+] Step 4: All 15 Page Downs verified.", flush=True)

        print("[*] Step 5: Jumping to bottom (G) and panning right/left...",
              flush=True)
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
        print("[+] Step 5: Bottom & horizontal pan grid verified.", flush=True)

        print("[*] Step 6: Checking wrap count across entire session...",
              flush=True)
        if screen.wrap_events > 0:
            print(f"[-] Step 6: Detected {screen.wrap_events} unexpected "
                  f"terminal line wraps!", flush=True)
            return 1
        print("[+] Step 6: Zero terminal line wraps detected.", flush=True)

    finally:
        shutdown_emulator(proc, master)

    elapsed = time.time() - t_start
    print(f"[+] All DIFF 300-line stress tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
