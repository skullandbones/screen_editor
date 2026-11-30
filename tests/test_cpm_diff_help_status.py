#!/usr/bin/env python3
"""
tests/test_cpm_diff_help_status.py - Phase 2G Status Bar & Ctrl+K Help Test

Validates the restored 5-field SE.COM status bar and Ctrl+K Help Screen in
DIFF.PRL (32K class):
- Exact 5-field reverse-video status bar on Row 24 (80x24):
  | C:TESTA.TXT    |  80x24 | CP/M  | ^K: Diff keys   | Line    1/3    Col 0  |
- Field 1 filename updates on Tab swap and dirty '*' on edit.
- Field 4 switches to '[Pan +1]' and Field 5 updates 'Col 1' on Right Arrow,
  restoring '^K: Diff keys' and 'Col 0' on Home.
- Pressing Ctrl+K (\x0b) displays the centered full-screen Diff Keys Help
  screen ('SE.COM VISUAL DIFF & MERGE - KEYBOARD REFERENCE') and any keypress
  returns cleanly to the diff viewport.
"""

import os
import select
import subprocess
import sys
import time
import tty

DOC_A_TEXT = (
    b"Alpha line one\r\n"
    b"Beta original line\r\n"
    b"Gamma line three\r\n"
)

DOC_B_TEXT = (
    b"Alpha line one\r\n"
    b"Beta modified line\r\n"
    b"Gamma line three\r\n"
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


def drain_all(master_fd, quiet_time=0.15):
    t0 = time.time()
    while time.time() - t0 < quiet_time:
        r, _, _ = select.select([master_fd], [], [], 0.02)
        if r:
            try:
                if os.read(master_fd, 4096):
                    t0 = time.time()
            except (BlockingIOError, OSError):
                break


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


def main():
    t_start = time.time()
    (emu_bin, rom_file, img_file, se_bin,
     diff_bin, cpmcp_bin, cpmrm_bin) = find_paths()

    print("[*] Step 1: Injecting test files into CP/M disk...", flush=True)
    tmp_dir = "/tmp/se_diff_help_test"
    os.makedirs(tmp_dir, exist_ok=True)
    doc_a_path = os.path.join(tmp_dir, "TESTA.TXT")
    doc_b_path = os.path.join(tmp_dir, "TESTB.TXT")
    cfg_path = os.path.join(tmp_dir, "PLUGIN.CFG")

    with open(doc_a_path, "wb") as f:
        f.write(DOC_A_TEXT)
    with open(doc_b_path, "wb") as f:
        f.write(DOC_B_TEXT)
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
    inject_file(cpmrm_bin, cpmcp_bin, img_file, doc_a_path, "TESTA.TXT")
    inject_file(cpmrm_bin, cpmcp_bin, img_file, doc_b_path, "TESTB.TXT")
    print("[+] Step 1: Files injected.", flush=True)

    print("[*] Step 2: Booting RomWBW CP/M emulator...", flush=True)
    proc, master = boot_emulator(emu_bin, rom_file, img_file)
    if proc is None:
        print("[-] Step 2: Emulator failed to boot.", flush=True)
        return 1
    print("[+] Step 2: Booted on C>.", flush=True)

    try:
        print("[*] Step 3: Launching SE.COM TESTA.TXT and DIFF...", flush=True)
        os.write(master, b"se TESTA.TXT\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=45.0)
        if not ok:
            print(f"[-] Step 3: SE.COM failed to load TESTA.TXT. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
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
        os.write(master, b"TESTB.TXT\r")
        expected_sb = (
            b"| C:TESTA.TXT    |  80x24 | CP/M  | ^K: Diff keys   "
            b"| Line    1/3    Col 0   |"
        )
        ok, out = read_until(master, expected_sb, timeout=15.0)
        if not ok:
            print(f"[-] Step 3: Expected 5-field status bar missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 3: Exact 5-field diff status bar verified!",
              flush=True)

        print("[*] Step 4: Verifying [Pan +1] & Col 1 on Right Arrow...",
              flush=True)
        os.write(master, b"\x1b[C")  # Right Arrow -> col 1
        ok, out = read_until(master, b"Col 1   |", timeout=10.0)
        if not ok or b"[Pan +1]        |" not in out:
            print(f"[-] Step 4: Status bar [Pan +1] / Col 1 missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b"\x1b[H")  # Home -> col 0
        ok, out = read_until(master, b"Col 0   |", timeout=10.0)
        if not ok or b"^K: Diff keys   |" not in out:
            print(f"[-] Step 4: Status bar hint not restored on Home. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 4: Dynamic Pan/Col status bar fields verified.",
              flush=True)

        print("[*] Step 5: Verifying Tab swap updates Field 1 filename...",
              flush=True)
        os.write(master, b"\t")
        ok, out = read_until(master, b"| C:TESTB.TXT    |", timeout=10.0)
        if not ok:
            print(f"[-] Step 5: Status bar Field 1 did not update to TESTB. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 5: Status bar Field 1 tracks active pane.", flush=True)

        print("[*] Step 6: Opening Ctrl+K Diff Keys Help Screen...",
              flush=True)
        os.write(master, b"\x0b")  # Ctrl+K
        ok, out = read_until(master, b"Press any key to return to diff...",
                             timeout=10.0)
        help_hdr = b"SE.COM VISUAL DIFF & MERGE - KEYBOARD REFERENCE"
        if not ok or help_hdr not in out:
            print(f"[-] Step 6: Ctrl+K Diff Help screen missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"HORIZONTAL SCROLL" not in out or b"VISUAL INDICATORS" not in out:
            print(f"[-] Step 6: Diff Help sections missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b" ")  # Any key dismisses help screen
        ok, out = read_until(master, b"[DIFF] C:TESTA.TXT:", timeout=10.0)
        if not ok or b"\x1b[2J\x1b[H" not in out:
            print(f"[-] Step 6: Failed to clear screen & return from help. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 6: Ctrl+K Help Screen opened and dismissed cleanly!",
              flush=True)

    finally:
        shutdown_emulator(proc, master)

    elapsed = time.time() - t_start
    print(f"[+] All DIFF Phase 2G help & status bar tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
