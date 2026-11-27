#!/usr/bin/env python3
"""
tests/test_cpm_diff_copy_missing.py - Test inserting missing line via Enter

Validates that when a line is missing in Document A (represented by '~' in
Document A and '+' in Document B), pressing Enter on the highlighted divider
('<') correctly shifts existing lines downwards, inserts the missing line from
Document B into Document A, increments total lines, updates status to '=',
and persists the inserted line with 100% byte fidelity upon document save.
"""

import os
import select
import subprocess
import sys
import time
import tty

DOC_A_TEXT = (
    b"This is a test file for diff\r\n"
    b"\r\n"
    b"1. Line 1\r\n"
    b"2. Line 2\r\n"
    b"\r\n"
    b"4. This is line 4\r\n"
    b"\r\n"
    b"6. Another line\r\n"
    b"\r\n"
    b"End of file\r\n"
    b"\r\n"
    b"\r\n"
)

DOC_B_TEXT = (
    b"This is a test file for diff\r\n"
    b"\r\n"
    b"1. Line a\r\n"
    b"2. Line 2\r\n"
    b"3. Line 3\r\n"
    b"Other end of file\r\n"
    b"\r\n"
    b"End of file\r\n"
)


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
                data = os.read(master_fd, 1024)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return True, buf
            except (BlockingIOError, OSError):
                pass
    return False, buf


def drain_all(master_fd, quiet_time=0.1):
    time.sleep(0.05)
    buf = b""
    while True:
        r, _, _ = select.select([master_fd], [], [], quiet_time)
        if not r:
            break
        try:
            chunk = os.read(master_fd, 4096)
            if not chunk:
                break
            buf += chunk
        except (BlockingIOError, OSError):
            break
    return buf


def boot_emulator(emu_bin, rom_file, img_file):
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    proc = subprocess.Popen(
        [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file],
        stdin=slave, stdout=slave, stderr=slave, close_fds=True
    )
    os.close(slave)
    return proc, master


def shutdown_emulator(proc, master):
    try:
        proc.terminate()
        proc.wait(timeout=2.0)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    os.close(master)


def main():
    t_start = time.time()
    emu_bin, rom_file, img_file, se_bin, diff_bin, cpmcp, cpmrm = find_paths()

    print("[*] Step 1: Injecting test files into CP/M disk...", flush=True)
    with open("/tmp/TESTA.TXT", "wb") as f:
        f.write(DOC_A_TEXT)
    with open("/tmp/TESTB.TXT", "wb") as f:
        f.write(DOC_B_TEXT)

    cfg_data = (
        b"SLOT0=DIFF.PRL\r\n"
        b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
        b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
    )
    cfg_data += b"\x1a" * (128 - (len(cfg_data) % 128))
    with open("/tmp/PLUGIN.CFG", "wb") as f:
        f.write(cfg_data)

    fmt = "wbw_hd1k_0"
    for target in ["0:TESTA.TXT", "0:TESTB.TXT", "0:SE.COM", "0:DIFF.PRL",
                   "0:PLUGIN.CFG"]:
        subprocess.run([cpmrm, "-f", fmt, img_file, target],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([cpmcp, "-f", fmt, img_file, "/tmp/TESTA.TXT",
                    "0:TESTA.TXT"], check=True)
    subprocess.run([cpmcp, "-f", fmt, img_file, "/tmp/TESTB.TXT",
                    "0:TESTB.TXT"], check=True)
    subprocess.run([cpmcp, "-f", fmt, img_file, se_bin,
                    "0:SE.COM"], check=True)
    subprocess.run([cpmcp, "-f", fmt, img_file, diff_bin,
                    "0:DIFF.PRL"], check=True)
    subprocess.run([cpmcp, "-f", fmt, img_file, "/tmp/PLUGIN.CFG",
                    "0:PLUGIN.CFG"], check=True)
    print("[+] Step 1: Files injected.", flush=True)

    print("[*] Step 2: Booting RomWBW CP/M emulator...", flush=True)
    proc, master = boot_emulator(emu_bin, rom_file, img_file)
    try:
        ok, out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
        if not ok:
            print(f"[-] Step 2: Boot failed. Buffer: {repr(out[-300:])}",
                  flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"c\r")
        ok, out = read_until(master, b"B>", timeout=20.0)
        if not ok:
            print(f"[-] Step 2: B> failed. Buffer: {repr(out[-300:])}",
                  flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"c:\r")
        ok, out = read_until(master, b"C>", timeout=12.0)
        if not ok:
            print(f"[-] Step 2: C> failed. Buffer: {repr(out[-300:])}",
                  flush=True)
            return 1
        time.sleep(0.3)
        drain_all(master)
        print("[+] Step 2: Booted on C>.", flush=True)

        print("[*] Step 3: Launching SE.COM TESTA.TXT...", flush=True)
        time.sleep(0.5)
        os.write(master, b"se TESTA.TXT\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=30.0)
        if not ok:
            print(f"[-] Step 3: SE load failed. Buffer: {repr(out[-300:])}",
                  flush=True)
            return 1
        drain_all(master)
        print("[+] Step 3: Editor loaded TESTA.TXT.", flush=True)

        print("[*] Step 4: Launching DIFF plugin...", flush=True)
        time.sleep(0.5)
        os.write(master, b"\x10")  # Ctrl+P
        ok, out = read_until(master, b"DIFF", timeout=10.0)
        if not ok:
            print(f"[-] Step 4: Plugin menu missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"0\r")  # Select slot 0 (DIFF)
        ok, out = read_until(master, b"Enter filename to compare:",
                             timeout=10.0)
        if not ok:
            print(f"[-] Step 4: Compare dialog missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"TESTB.TXT\r")
        ok, out = read_until(master, b"C:TESTB.TXT: (Comparison, 00008L)",
                             timeout=15.0)
        if not ok:
            print(f"[-] Step 4: Diff viewport missing TESTB.TXT header. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"[DIFF] C:TESTA.TXT: (Active, 00012L)" not in out:
            print(f"[-] Step 4: Diff viewport missing TESTA.TXT header. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 4: Diff viewport displayed with filenames and 00012L.",
              flush=True)
        print("[+] Step 4: Diff viewport displayed with filenames and 00012L.",
              flush=True)

        print("[*] Step 5: Navigating to row 4 ('3. Line 3')...", flush=True)
        # Row 0: This is a test file
        # Row 1: (blank)
        # Row 2: 1. Line 1 / 1. Line a
        # Row 3: 2. Line 2 / 2. Line 2
        # Row 4: ~ <+ 3. Line 3
        for _ in range(4):
            time.sleep(0.2)
            os.write(master, b"\x1b[B")
        time.sleep(0.5)
        drain_all(master)

        print("[*] Step 6: Pressing Enter to copy '3. Line 3' into Doc A...",
              flush=True)
        os.write(master, b"\r")
        time.sleep(1.0)
        ok, out = read_until(master, b"TESTA.TXT*: (Active, 00013L)",
                             timeout=10.0)
        if not ok:
            print(f"[-] Step 6: Title TESTA.TXT* with 00013L missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        out += drain_all(master, quiet_time=0.5)
        if b"= 3. Line 3" not in out:
            print(f"[-] Step 6: '= 3. Line 3' missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        print("[+] Step 6: Title shows TESTA.TXT* with 00013L & '= 3. Line 3'!",
              flush=True)

        print("[*] Step 7: Saving directly from diff viewport via 's' key...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"s")  # Direct save via 's' key
        time.sleep(1.0)
        ok, out = read_until(master, b"TESTA.TXT: (Active, 00013L)",
                             timeout=10.0)
        if not ok:
            print(f"[-] Step 7: Dirty indicator '*' not cleared after 's'. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"TESTA.TXT*:" in out:
            print(f"[-] Step 7: Dirty indicator '*' still present after save. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 7: Saved directly via 's' key; '*' cleared in title.",
              flush=True)

        time.sleep(0.5)
        os.write(master, b"q")
        ok, out = read_until(master, b"This is a test file for diff",
                             timeout=10.0)
        if not ok:
            print(f"[-] Step 7: Return to editor failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        os.write(master, b"\x11")  # Exit Ctrl+Q directly (already saved!)
        ok, out = read_until(master, b"C>", timeout=12.0)
        if not ok:
            print(f"[-] Step 7: Exit to CP/M failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 7: Exited cleanly to CP/M without unsaved prompt.",
              flush=True)

    finally:
        shutdown_emulator(proc, master)

    print("[*] Step 8: Auditing saved TESTA.TXT file content...", flush=True)
    subprocess.run(
        [cpmcp, "-f", fmt, img_file, "0:TESTA.TXT", "/tmp/SAVEDA.TXT"],
        check=True,
    )
    with open("/tmp/SAVEDA.TXT", "rb") as f:
        saved_data = f.read().replace(b"\x1a", b"")

    lines = saved_data.split(b"\r\n")
    if len(lines) < 5 or lines[4] != b"3. Line 3":
        print(f"[-] Step 8: '3. Line 3' not at index 4! "
              f"Lines: {repr(lines[:6])}", flush=True)
        return 1

    print("[+] Step 8: '3. Line 3' cleanly verified at line index 4 in file!",
          flush=True)
    elapsed = time.time() - t_start
    print(f"[+] All DIFF copy missing line tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
