#!/usr/bin/env python3
"""
tests/test_cpm_diff_50_lines_pan.py - 50-Line Variable-Length Diff & Pan Test

Diffs two 50-line text files containing lines varying from 0 to 100 characters
(covering matching, modified, Doc-A-only, and Doc-B-only rows across edge-case
lengths 0, 1, 36..40, 56..60, 78..80, 99, 100).

Parses raw ANSI output into a virtual terminal grid and strictly audits every
visible row for screen disruption (divider alignment at exact column PANE_WIDTH,
col-0 indicators, zero wrap/overflow, and trailing col cleanliness) across:
- Initial column 0 view
- Panning right via Right Arrow (\x1b[C)
- Panning to end via End (\x1b[F)
- Panning left via Left Arrow (\x1b[D)
- Returning to column 0 via Home (\x1b[H)
- Vertical paging via Page Down (\x1b[6~) and panning on page 2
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
    # Put a recognizable tail tag on long lines (>= 20 chars)
    tail = b"_END"
    if rem > len(tail):
        body = (fill_char.encode("ascii") * (rem - len(tail))) + tail
    else:
        body = fill_char.encode("ascii") * rem
    return prefix + body


def build_50_line_files():
    """Generate two 50-line CRLF files with lengths varying from 0 to 100."""
    # Carefully chosen lengths covering 0, 1, short, 80x24 pane edge (37),
    # 120x40 pane edge (57), 80-col edge, and up to 100 chars.
    lengths = [
        0, 1, 2, 10, 25, 36, 37, 38, 39, 40,
        45, 50, 56, 57, 58, 59, 60, 70, 78, 79,
        80, 85, 90, 99, 100, 0, 5, 18, 37, 38,
        55, 57, 58, 64, 72, 80, 88, 95, 100, 12,
        0, 3, 37, 57, 77, 81, 92, 98, 100, 42,
    ]
    lines_a = []
    lines_b = []
    for i, target_len in enumerate(lengths):
        tag = f"L{i+1:02d}_".encode("ascii")
        kind = i % 7
        if kind == 0:
            # Matching line (0..100 chars)
            line = make_line(tag, target_len, "m")
            lines_a.append(line)
            lines_b.append(line)
        elif kind == 1:
            # Modified line (same length, different chars & tail)
            lines_a.append(make_line(tag, target_len, "a"))
            lines_b.append(make_line(tag, target_len, "b"))
        elif kind == 2:
            # Modified line (Doc A shorter than Doc B)
            len_a = max(0, target_len - 15)
            lines_a.append(make_line(tag, len_a, "s"))
            lines_b.append(make_line(tag, target_len, "L"))
        elif kind == 3:
            # Modified line (Doc A longer than Doc B)
            len_b = max(0, target_len - 15)
            lines_a.append(make_line(tag, target_len, "L"))
            lines_b.append(make_line(tag, len_b, "s"))
        elif kind == 4:
            # Only in Doc A (Doc B gets a different unique line elsewhere)
            lines_a.append(make_line(b"AONLY_" + tag, target_len, "A"))
        elif kind == 5:
            # Only in Doc B
            lines_b.append(make_line(b"BONLY_" + tag, target_len, "B"))
        else:
            # Matching line
            line = make_line(tag, target_len, "e")
            lines_a.append(line)
            lines_b.append(line)

    # Pad both files to exactly 50 lines
    idx = 51
    while len(lines_a) < 50:
        ln = make_line(f"PA{idx:02d}_".encode("ascii"), (idx * 17) % 101, "p")
        lines_a.append(ln)
        idx += 1
    while len(lines_b) < 50:
        ln = make_line(f"PB{idx:02d}_".encode("ascii"), (idx * 19) % 101, "q")
        lines_b.append(ln)
        idx += 1

    return b"\r\n".join(lines_a) + b"\r\n", b"\r\n".join(lines_b) + b"\r\n"


class VirtualScreen:
    """Minimal VT100/ANSI screen grid for strict column-alignment audits."""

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
    """Verify divider alignment, col-0 markers, and no overflow on all rows."""
    cols = screen.cols
    rows = screen.rows
    pane_w = (cols - 1) // 2  # 39 on 80x24, 59 on 120x40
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


def send_and_audit(master, screen, key_bytes, match_bytes, label, timeout=10.0):
    os.write(master, key_bytes)
    ok, out = read_until(master, match_bytes, timeout=timeout)
    out += drain_all(master, quiet_time=0.2)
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

    print("[*] Step 1: Loading examples/VAR50A.TXT & VAR50B.TXT "
          "(0..100 chars/line)...", flush=True)
    repo_root = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..")
    )
    doc_a_path = os.path.join(repo_root, "examples", "VAR50A.TXT")
    doc_b_path = os.path.join(repo_root, "examples", "VAR50B.TXT")
    exp_a, exp_b = build_50_line_files()
    with open(doc_a_path, "rb") as f:
        doc_a_bytes = f.read()
    with open(doc_b_path, "rb") as f:
        doc_b_bytes = f.read()
    if doc_a_bytes != exp_a or doc_b_bytes != exp_b:
        print("[-] Step 1: Repo examples/VAR50A.TXT or VAR50B.TXT drifted "
              "from build_50_line_files().", flush=True)
        return False
    tmp_dir = "/tmp/se_diff_50_pan_test"
    os.makedirs(tmp_dir, exist_ok=True)
    cfg_path = os.path.join(tmp_dir, "PLUGIN.CFG")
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
    inject_file(cpmrm_bin, cpmcp_bin, img_file, doc_a_path, "VAR50A.TXT")
    inject_file(cpmrm_bin, cpmcp_bin, img_file, doc_b_path, "VAR50B.TXT")
    print(f"[+] Step 1: Injected VAR50A.TXT ({len(doc_a_bytes)} B) & "
          f"VAR50B.TXT ({len(doc_b_bytes)} B).", flush=True)

    print("[*] Step 2: Booting RomWBW CP/M emulator (80x24)...", flush=True)
    proc, master = boot_emulator(emu_bin, rom_file, img_file)
    if proc is None:
        print("[-] Step 2: Emulator failed to boot.", flush=True)
        return 1
    print("[+] Step 2: Booted on C>.", flush=True)

    screen = VirtualScreen(80, 24)
    try:
        print("[*] Step 3: Launching SE.COM VAR50A.TXT and diffing VAR50B...",
              flush=True)
        os.write(master, b"se VAR50A.TXT\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=45.0)
        if not ok:
            print(f"[-] Step 3: SE.COM failed to load VAR50A.TXT. "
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
        if not send_and_audit(master, screen, b"VAR50B.TXT\r",
                              b"^K: Diff keys", "Step 3 initial col 0",
                              timeout=20.0):
            return 1
        print("[+] Step 3: Initial 80x24 diff grid verified (all 21 data rows "
              "aligned at divider col 39).", flush=True)

        print("[*] Step 4: Panning right via Right Arrow (cols 1..10)...",
              flush=True)
        for col in range(1, 11):
            tag = f"[Pan +{col}]".encode("ascii")
            if not send_and_audit(master, screen, b"\x1b[C", tag,
                                  f"Step 4 Right Arrow col {col}"):
                return 1
        print("[+] Step 4: Right Arrow pan (cols 1..10) kept divider aligned.",
              flush=True)

        print("[*] Step 5: Panning left via Left Arrow (cols 9..0)...",
              flush=True)
        for col in range(9, -1, -1):
            tag = (f"[Pan +{col}]".encode("ascii") if col > 0
                   else b"^K: Diff keys")
            if not send_and_audit(master, screen, b"\x1b[D", tag,
                                  f"Step 5 Left Arrow col {col}"):
                return 1
        print("[+] Step 5: Left Arrow pan (cols 9..0) kept divider aligned.",
              flush=True)

        print("[*] Step 6: Paging down to 100-char lines & testing End/Home...",
              flush=True)
        if not send_and_audit(master, screen, b"\x1b[6~", b"^K: Diff keys",
                              "Step 6 Page Down"):
            return 1
        # Land on row 21 (first row of page 2, a long >70 char line)
        # Verify End jumps right ([Pan +N]) and Home returns to col 0
        if not send_and_audit(master, screen, b"\x1b[F", b"[Pan +",
                              "Step 6 End key on long line"):
            return 1
        if not send_and_audit(master, screen, b"\x1b[H", b"^K: Diff keys",
                              "Step 6 Home key"):
            return 1
        print("[+] Step 6: Page Down + End + Home grid integrity verified!",
              flush=True)

        print("[*] Step 7: Checking wrap count across entire session...",
              flush=True)
        if screen.wrap_events > 0:
            print(f"[-] Step 7: Detected {screen.wrap_events} unexpected "
                  f"terminal line wraps!", flush=True)
            return 1
        print("[+] Step 7: Zero terminal line wraps detected.", flush=True)

    finally:
        shutdown_emulator(proc, master)

    elapsed = time.time() - t_start
    print(f"[+] All DIFF 50-line variable-length pan tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
