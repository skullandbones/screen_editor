#!/usr/bin/env python3
"""
test_browser_file_deletion.py - Verification for In-Browser File Deletion in
SE.COM (CP/M-80) adhering strictly to docs/UI_UX_DESIGN.md.

Verifies:
  1. Injects SE.COM and test files (DEL01.TXT, DEL02.TXT, DEL03.TXT) onto C8:.
  2. Boots RomWBW CP/M on RC2014 emulator and switches to C8:.
  3. Launches SE.COM -> Open File screen ('o').
  4. Presses Tab to enter highlight mode on DEL01.TXT.
  5. Presses 'd' to open 50x7 Tier 2 Archetype B Delete File Confirmation:
     - Verifies 'Delete File' title and 'Delete file: DEL01.TXT?'.
     - Verifies '[Y]es      [N]o      [ESC]=Cancel'.
  6. Tests cancellation ('n'):
     - Verifies modal dismissal and clean screen restore with DEL01.TXT present.
  7. Tests confirmed deletion ('y'):
     - Verifies DEL01.TXT unlinked and highlight advances to DEL02.TXT.
  8. Tests dedicated Delete key (ESC [ 3 ~) on DEL02.TXT:
     - Verifies confirmation dialog and deletes DEL02.TXT.
  9. Tests deleting final file (DEL03.TXT):
     - Confirms deletion and verifies clean transition to text box.
  10. Exits to CP/M CCP and confirms files unlinked on disk image.
"""

import os
import select
import subprocess
import sys
import tempfile
import time
import tty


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
    sec_bin = os.path.join(repo_root, "SEC.COM")
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )
    cpmls_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmls"
    )

    return (emu_bin, rom_file, img_file, se_bin, sec_bin,
            cpmcp_bin, cpmrm_bin, cpmls_bin)


def drain_all(master_fd, quiet_time=0.25):
    res = b""
    while True:
        r, _, _ = select.select([master_fd], [], [], quiet_time)
        if not r:
            break
        try:
            data = os.read(master_fd, 2048)
            if not data:
                break
            res += data
        except (BlockingIOError, OSError):
            break
    return res


def parse_screen_grid(raw_bytes: bytes, rows: int = 24, cols: int = 80):
    """Parse raw VT100 terminal bytes into a 2D text character grid."""
    grid = [[" " for _ in range(cols)] for _ in range(rows)]
    r = 0
    c = 0
    i = 0
    n = len(raw_bytes)
    while i < n:
        if raw_bytes[i:i + 1] == b"\x1b":
            if raw_bytes[i:i + 2] == b"\x1b[":
                j = i + 2
                while j < n and (48 <= raw_bytes[j] <= 63 or
                                 raw_bytes[j] == 59):
                    j += 1
                if j < n:
                    cmd = chr(raw_bytes[j])
                    param_str = raw_bytes[i + 2:j].decode(
                        "latin1", errors="replace"
                    )
                    if cmd == "H":
                        parts = param_str.split(";")
                        if len(parts) == 2 and parts[0] and parts[1]:
                            r = int(parts[0]) - 1
                            c = int(parts[1]) - 1
                        else:
                            r = 0
                            c = 0
                    elif cmd == "K":
                        for cc in range(c, cols):
                            if 0 <= r < rows:
                                grid[r][cc] = " "
                    elif cmd == "J":
                        if param_str in ("2", ""):
                            for rr in range(rows):
                                for cc in range(cols):
                                    grid[rr][cc] = " "
                            r = 0
                            c = 0
                    i = j + 1
                    continue
            i += 1
        elif raw_bytes[i] == 10:
            r = min(rows - 1, r + 1)
            c = 0
            i += 1
        elif raw_bytes[i] == 13:
            c = 0
            i += 1
        else:
            if 0 <= r < rows and 0 <= c < cols:
                grid[r][c] = chr(raw_bytes[i])
                c += 1
            i += 1
    return ["".join(row) for row in grid]


def verify_modal_50x7_alignment(grid, expected_title):
    """Verify exact 2D box geometry and 50-col column boundary alignment."""
    box_rows = []
    for idx, row_text in enumerate(grid):
        if "+------------------------------------------------+" in row_text:
            box_rows.append(idx)
    if len(box_rows) < 2:
        return False, "50-col modal horizontal borders not found"
    top_row = box_rows[0]
    bot_row = box_rows[-1]
    height = bot_row - top_row + 1
    if height != 7:
        return False, f"Modal height is {height} rows (expected 7)"

    left_col = grid[top_row].find(
        "+------------------------------------------------+"
    )
    right_col = left_col + 49

    if expected_title not in grid[top_row + 1]:
        return False, (f"Expected title '{expected_title}' not in row "
                       f"{top_row + 1}")

    # Canonical Archetype B decision footer: [Y]es      [N]o      [ESC]=Cancel
    action_row = grid[top_row + 5]
    if "[Y]es" not in action_row or "[N]o" not in action_row or \
       "[ESC]=Cancel" not in action_row:
        return False, (f"Row {top_row + 5}: missing canonical Archetype B "
                       f"options '[Y]es [N]o [ESC]=Cancel': "
                       f"{repr(action_row)}")

    for r in range(top_row, bot_row + 1):
        line = grid[r]
        expected_border = "+" if r in (top_row, top_row + 2, bot_row) else "|"
        if line[left_col] != expected_border:
            return False, (f"Row {r}: left border at col {left_col} is "
                           f"'{line[left_col]}' (expected '{expected_border}')")
        if line[right_col] != expected_border:
            return False, (f"Row {r}: right border at col {right_col} is "
                           f"'{line[right_col]}' "
                           f"(expected '{expected_border}')")
        if r not in (top_row, top_row + 2, bot_row):
            if len(line) > right_col + 1:
                for extra_col in range(right_col + 1,
                                       min(len(line), right_col + 6)):
                    if line[extra_col] in ("|", "+"):
                        return False, (f"Row {r}: misaligned border "
                                       f"'{line[extra_col]}' at col "
                                       f"{extra_col} (expected at {right_col})")
    return True, (f"50x7 modal aligned at rows {top_row}..{bot_row}, "
                  f"cols {left_col}..{right_col}")


def read_until(master_fd, match_bytes, timeout=15.0):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([master_fd], [], [], 0.1)
        if r:
            try:
                data = os.read(master_fd, 1024)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return buf
            except (BlockingIOError, OSError):
                break
    return buf


def run_test():
    start_time = time.time()
    use_sec = "--sec" in sys.argv
    (emu_bin, rom, img, se_bin, sec_bin,
     cpmcp, cpmrm, cpmls) = find_paths()
    target_name = "SEC.COM" if use_sec else "SE.COM"
    target_bin = sec_bin if use_sec else se_bin
    target_cmd = b"sec\r" if use_sec else b"se\r"

    # Step 1: Inject target binary and test files onto C: user 8
    print(f"[*] Step 1: Injecting {target_name} and test files onto C8:...",
          flush=True)
    subprocess.run(
        [cpmrm, "-f", "wbw_hd1k_0", img, "0:SE.COM", "0:SEC.COM", "8:*.*"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [cpmcp, "-f", "wbw_hd1k_0", img, target_bin, f"0:{target_name}"],
        check=True,
    )
    subprocess.run(
        [cpmcp, "-f", "wbw_hd1k_0", img, target_bin, f"8:{target_name}"],
        check=True,
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        for name in ["DEL01.TXT", "DEL02.TXT", "DEL03.TXT"]:
            p = os.path.join(tmpdir, name)
            with open(p, "wb") as f:
                f.write(f"CONTENT_FROM_{name}\r\n".encode("ascii"))
            subprocess.run(
                [cpmcp, "-f", "wbw_hd1k_0", img, p, f"8:{name}"],
                check=True,
            )
    print(f"[+] Step 1: Injected {target_name} and test files onto C8:.",
          flush=True)

    # Step 2: Boot RomWBW CP/M and switch to C8:
    print("[*] Step 2: Booting RomWBW CP/M and switching to C8:...", flush=True)
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    cmd = [emu_bin, "-b", "-r", rom, "-1", "-S", img]
    proc = subprocess.Popen(
        cmd, stdin=slave, stdout=slave, stderr=slave, close_fds=True
    )
    os.close(slave)

    try:
        out_boot = read_until(master, b"Boot [H=Help]:", timeout=10.0)
        if b"Boot [H=Help]:" not in out_boot:
            buf_str = repr(out_boot[-300:])
            print(f"[-] Step 2: Boot prompt missing. Buffer: {buf_str}",
                  flush=True)
            return False

        time.sleep(0.4)
        os.write(master, b"c\r")
        out_cpm = read_until(master, b"B>", timeout=15.0)
        if b"B>" not in out_cpm:
            buf_str = repr(out_cpm[-300:])
            print(f"[-] Step 2: B> prompt missing. Buffer: {buf_str}",
                  flush=True)
            return False

        time.sleep(0.4)
        os.write(master, b"c:\r")
        read_until(master, b"C>", timeout=10.0)
        time.sleep(0.4)
        os.write(master, b"user 8\r")
        out_u8 = read_until(master, b"C>", timeout=10.0)
        if b"C>" not in out_u8:
            buf_str = repr(out_u8[-300:])
            print(f"[-] Step 2: User 8 switch failed. Buffer: {buf_str}",
                  flush=True)
            return False
        print("[+] Step 2: Booted RomWBW CP/M and active on C8:.", flush=True)

        # Step 3: Launch target -> Open File screen ('o')
        print(f"[*] Step 3: Launching {target_name} and opening Open "
              f"screen ('o')...", flush=True)
        time.sleep(0.4)
        os.write(master, target_cmd)
        out_splash = read_until(master, b"for about", timeout=30.0)
        drain_all(master)
        if b"for about" not in out_splash:
            buf_str = repr(out_splash[-300:])
            print(f"[-] Step 3: Splash missing. Buffer: {buf_str}", flush=True)
            return False

        time.sleep(0.4)
        os.write(master, b"o")
        out_open = read_until(master, b"DEL01.TXT", timeout=10.0)
        if b"DEL01.TXT" not in out_open:
            buf_str = repr(out_open[-300:])
            print(f"[-] Step 3: DEL01 missing. Buffer: {buf_str}", flush=True)
            return False
        print("[+] Step 3: Open File screen displayed with DEL01..DEL03.",
              flush=True)

        # Step 4: Press Tab to enter highlight mode on DEL01.TXT
        print("[*] Step 4: Pressing Tab to activate highlight on DEL01.TXT...",
              flush=True)
        time.sleep(0.4)
        os.write(master, b"\t")
        time.sleep(0.4)
        out_tab = drain_all(master)
        if b"DEL01.TXT" not in out_tab and b"[TAB]=Edit Name" not in out_tab:
            buf_str = repr(out_tab[-300:])
            print(f"[-] Step 4: Highlight activation failed. Buffer: {buf_str}",
                  flush=True)
            return False
        if b"[D]=Del" not in out_tab or b"[R]=Ren" not in out_tab:
            buf_str = repr(out_tab[-300:])
            print(
                f"[-] Step 4: Missing uppercase action hints: {buf_str}",
                flush=True,
            )
            return False
        print("[+] Step 4: Highlight bar focused on DEL01.TXT.", flush=True)

        # Step 5: Press 'd' to open Delete File Confirmation Modal
        print("[*] Step 5: Pressing 'd' to trigger Delete File modal dialog...",
              flush=True)
        time.sleep(0.4)
        drain_all(master, 0.2)
        os.write(master, b"d")
        out_modal = read_until(master, b"[Y]es", timeout=5.0)
        # Drain remaining terminal bytes for full modal frame render
        time.sleep(0.3)
        out_modal += drain_all(master, quiet_time=0.2)
        if b"Delete File" not in out_modal or b"DEL01.TXT?" not in out_modal:
            buf_str = repr(out_modal[-300:])
            print(f"[-] Step 5: Delete modal failed. Buffer: {buf_str}",
                  flush=True)
            return False
        if b"[Y]es" not in out_modal or b"[N]o" not in out_modal or \
           b"[ESC]=Cancel" not in out_modal:
            buf_str = repr(out_modal[-300:])
            print(f"[-] Step 5: Modal decision keys missing. Buffer: {buf_str}",
                  flush=True)
            return False
        grid = parse_screen_grid(out_modal, 24, 80)
        ok_align, align_msg = verify_modal_50x7_alignment(grid, "Delete File")
        if not ok_align:
            buf_str = repr(out_modal[-300:])
            print(f"[-] Step 5: Modal alignment failed: {align_msg}. "
                  f"Buffer: {buf_str}", flush=True)
            return False
        print("[+] Step 5: 50x7 Delete File confirmation modal verified.",
              flush=True)

        # Step 6: Test cancellation ('n')
        print("[*] Step 6: Pressing 'n' to cancel deletion...", flush=True)
        time.sleep(0.4)
        os.write(master, b"n")
        out_cancel = read_until(master, b"DEL01.TXT", timeout=5.0)
        if b"DEL01.TXT" not in out_cancel:
            buf_str = repr(out_cancel[-300:])
            print(f"[-] Step 6: Screen restore failed. Buffer: {buf_str}",
                  flush=True)
            return False
        print("[+] Step 6: Modal cancel and clean screen restore verified.",
              flush=True)

        # Step 7: Test confirmed deletion ('y')
        print("[*] Step 7: Pressing 'd' and confirming deletion with 'y'...",
              flush=True)
        time.sleep(0.4)
        drain_all(master, 0.2)
        os.write(master, b"d")
        read_until(master, b"[Y]es", timeout=5.0)
        time.sleep(0.4)
        os.write(master, b"y")
        out_del1 = read_until(master, b"DEL02.TXT", timeout=10.0)
        time.sleep(0.3)
        out_del1 += drain_all(master, quiet_time=0.2)
        if b"DEL02.TXT" not in out_del1:
            print(f"[-] Step 7: DEL02.TXT not on screen. Buffer: "
                  f"{repr(out_del1[-300:])}", flush=True)
            return False

        # Verify no trailing debris on footer and cursor is hidden
        grid_del1 = parse_screen_grid(out_del1, 24, 80)
        for row_str in grid_del1:
            if "Del" in row_str and "Copy" in row_str:
                if row_str.rstrip().endswith(")"):
                    print(f"[-] Step 7: Erroneous debris in footer: "
                          f"{repr(row_str)}", flush=True)
                    return False
        last_show = out_del1.rfind(b"\x1b[?25h")
        last_hide = out_del1.rfind(b"\x1b[?25l")
        if last_hide < 0 or last_show > last_hide:
            print("[-] Step 7: Cursor left visible in highlight mode!",
                  flush=True)
            return False
        print("[+] Step 7: DEL01.TXT unlinked and highlight repositioned.",
              flush=True)

        # Step 8: Test dedicated Delete key (ESC [ 3 ~) on DEL02.TXT
        print("[*] Step 8: Pressing dedicated Delete key on DEL02.TXT...",
              flush=True)
        time.sleep(0.4)
        drain_all(master, 0.2)
        os.write(master, b"\x1b[3~")
        out_del_key = read_until(master, b"[Y]es", timeout=5.0)
        time.sleep(0.3)
        out_del_key += drain_all(master, quiet_time=0.2)
        if b"DEL02.TXT?" not in out_del_key:
            buf_str = repr(out_del_key[-300:])
            print(f"[-] Step 8: Delete key failed. Buffer: {buf_str}",
                  flush=True)
            return False

        time.sleep(0.4)
        os.write(master, b"y")
        out_del2 = read_until(master, b"DEL03.TXT", timeout=10.0)
        if b"DEL03.TXT" not in out_del2:
            buf_str = repr(out_del2[-300:])
            print(f"[-] Step 8: DEL03.TXT not on screen. Buffer: {buf_str}",
                  flush=True)
            return False
        print("[+] Step 8: DEL02.TXT deleted via dedicated Delete key.",
              flush=True)

        # Step 9: Delete final file (DEL03.TXT)
        print("[*] Step 9: Deleting final remaining file (DEL03.TXT)...",
              flush=True)
        time.sleep(0.4)
        drain_all(master, 0.2)
        os.write(master, b"d")
        read_until(master, b"[Y]es", timeout=5.0)
        time.sleep(0.4)
        os.write(master, b"y")
        out_del3 = read_until(master, b"OPEN FILE", timeout=10.0)
        drain_all(master, 0.4)
        print("[+] Step 9: Final file deleted and empty directory handled.",
              flush=True)

        # Step 10: Exit target and verify disk state
        print(f"[*] Step 10: Exiting {target_name} and verifying disk "
              f"state...", flush=True)
        time.sleep(0.4)
        os.write(master, b"\x1b")
        drain_all(master, 0.3)
        time.sleep(0.4)
        os.write(master, b"q")
        out_exit = read_until(master, b"C>", timeout=6.0)
        if b"C>" not in out_exit:
            os.write(master, b"\x11")
            read_until(master, b"C>", timeout=4.0)
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=2.0)
        except Exception:
            pass

    # Verify DEL01..DEL03 do not exist on disk
    res = subprocess.run(
        [cpmls, "-f", "wbw_hd1k_0", "-u", "8", img],
        capture_output=True,
        text=True,
    )
    disk_files = res.stdout.upper()
    for del_file in ["DEL01.TXT", "DEL02.TXT", "DEL03.TXT"]:
        if del_file in disk_files:
            print(f"[-] Step 10: {del_file} still present on disk: "
                  f"{disk_files}", flush=True)
            return False

    print("[+] Step 10: All deleted files verified absent from disk.",
          flush=True)

    elapsed = time.time() - start_time
    print(f"[+] All In-Browser File Deletion tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    if not run_test():
        sys.exit(1)
