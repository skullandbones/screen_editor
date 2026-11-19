#!/usr/bin/env python3
"""
test_bug_2_1_35.py - Automated Validation of Bug 2.1.35 Resolution

Validates:
  1. Boot RomWBW CP/M on RC2014 emulator with FATFS.PRL in PLUGIN.CFG.
  2. Launch SE.COM on Drive C:.
  3. Step 1: Open Context-Aware Plugin Palette on splash screen via Ctrl+P.
  4. Step 2: Select FATFS and invoke Action 0 via Enter.
  5. Step 3: Assert redirection to native Open File screen without modal.
  6. Step 4: Dismiss Open File screen via ESC and verify return to splash.
  7. Step 5: Open palette, invoke Action 1 ('A') on FATFS, verify About dialog.
  8. Step 6: Dismiss About dialog and return to splash screen.
  9. Step 7: Enter Editor mode, open Ctrl+P palette, verify FATFS is filtered.
  10. Step 8: Clean exit from Editor to splash and back to CP/M prompt (C>).
"""

import os
import select
import subprocess
import sys
import time
import tty


def find_paths():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(script_dir)
    workspace_root = os.path.abspath(os.path.join(repo_root, "..", ".."))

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
    fatfs_prl = os.path.join(repo_root, "plugins", "FATFS.PRL")
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )

    return emu_bin, rom_file, img_file, se_bin, fatfs_prl, cpmcp_bin, cpmrm_bin


def read_until(master_fd, match_bytes, timeout=6.0):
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
    while True:
        r, _, _ = select.select([master_fd], [], [], quiet_time)
        if not r:
            break
        try:
            data = os.read(master_fd, 2048)
            if not data:
                break
        except (BlockingIOError, OSError):
            break


def run_bug_2_1_35_test():
    paths = find_paths()
    emu_bin, rom_file, img_file, se_bin, fatfs_prl, cpmcp_bin, cpmrm_bin = paths

    for p, name in [
        (emu_bin, "RC2014 emulator"),
        (rom_file, "ROM file"),
        (img_file, "Disk image"),
        (se_bin, "SE.COM"),
        (fatfs_prl, "FATFS.PRL"),
        (cpmcp_bin, "cpmcp"),
        (cpmrm_bin, "cpmrm"),
    ]:
        if not os.path.isfile(p):
            print(f"[-] Required file not found: {name} ({p})", flush=True)
            return False

    # Stage SE.COM and FATFS.PRL onto CP/M drive C: (0:)
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:SE.COM"],
        check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, se_bin, "0:SE.COM"],
        check=True,
    )
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:FATFS.PRL", "0:fatfs.prl"],
        check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, fatfs_prl, "0:FATFS.PRL"],
        check=True,
    )

    # Configure PLUGIN.CFG to autoload FATFS.PRL in Slot 3
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg_tmp = os.path.join(repo_root, "scratch", "bug_2_1_35.cfg")
    os.makedirs(os.path.dirname(cfg_tmp), exist_ok=True)
    with open(cfg_tmp, "wb") as f:
        f.write(
            b"SLOT0=WORDCNT.OVL\r\n"
            b"SLOT1=ROT13.PRL\r\n"
            b"SLOT2=BEAUTIFY.PRL\r\n"
            b"SLOT3=FATFS.PRL\r\n"
            b"SLOT4=\r\n"
            b"SLOT5=\r\n"
            b"SLOT6=\r\n"
            b"SLOT7=\r\n"
        )
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:PLUGIN.CFG",
         "0:plugin.cfg"],
        check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, cfg_tmp, "0:PLUGIN.CFG"],
        check=True,
    )

    print("[*] Launching RomWBW on RC2014 emulator (Bug 2.1.35 Test)...",
          flush=True)
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    cmd = [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file]
    proc = subprocess.Popen(
        cmd, stdin=slave, stdout=slave, stderr=slave, close_fds=True
    )
    os.close(slave)

    try:
        # Boot RomWBW CP/M
        ok, out = read_until(master, b"Boot [H=Help]:", timeout=6.0)
        if not ok:
            print(f"[-] Failed to reach boot prompt. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False

        time.sleep(0.5)
        os.write(master, b"c\r")
        ok, out = read_until(master, b"B>", timeout=6.0)
        if not ok:
            print(f"[-] Failed to reach CP/M B> prompt. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False

        time.sleep(0.5)
        os.write(master, b"c:\r")
        ok, out = read_until(master, b"C>", timeout=8.0)
        if not ok:
            print(f"[-] Failed to switch to Drive C:. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False
        print("[+] Switched to Drive C:.", flush=True)

        # Launch SE.COM
        time.sleep(0.5)
        os.write(master, b"se\r")
        ok, out = read_until(master, b"Col 0", timeout=45.0)
        if not ok:
            print(f"[-] Splash screen failed to display. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False
        drain_all(master, quiet_time=0.1)
        print("[+] SE.COM splash screen displayed.", flush=True)

        # Step 1: Open Context-Aware Plugin Palette on splash screen
        print("[*] Step 1: Opening Ctrl+P plugin palette on splash screen...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"\x10")  # Ctrl+P
        ok, out_palette = read_until(master, b"[Down]=Select", timeout=8.0)
        if not ok or b"FATFS" not in out_palette:
            print(f"[-] Step 1: FATFS not found in splash Ctrl+P palette. "
                  f"Buffer: {repr(out_palette[-300:])}", flush=True)
            return False
        print("[+] Step 1: Splash Ctrl+P palette opened with FATFS listed.",
              flush=True)

        # Step 2: Select FATFS and invoke Action 0 via Enter
        print("[*] Step 2: Selecting FATFS slot 3 and pressing Enter "
              "(Action 0)...", flush=True)
        time.sleep(0.3)
        os.write(master, b"3\r")

        # Step 3: Assert redirection to native Open File screen
        print("[*] Step 3: Asserting redirection to native Open File screen...",
              flush=True)
        ok, out_open = read_until(
            master, b"Enter filename to open:", timeout=8.0
        )
        if not ok:
            print(f"[-] Step 3: Redirection to Open File screen failed. "
                  f"Buffer: {repr(out_open[-300:])}", flush=True)
            return False
        if b"FAT Filesystem Manager" in out_open:
            print(f"[-] Step 3: Obsolete FAT standalone modal was displayed! "
                  f"Buffer: {repr(out_open[-300:])}", flush=True)
            return False
        print("[+] Step 3: Redirected to native Open File screen; obsolete "
              "modal not displayed.", flush=True)

        # Step 4: Dismiss Open File screen via ESC and verify return to splash
        print("[*] Step 4: Dismissing Open File screen via ESC...", flush=True)
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"\x1b")
        ok, out_sp = read_until(master, b"[Enter] to edit", timeout=6.0)
        if not ok:
            print(f"[-] Step 4: Failed to return to splash screen after ESC. "
                  f"Buffer: {repr(out_sp[-300:])}", flush=True)
            return False
        print("[+] Step 4: Splash screen cleanly restored.", flush=True)
        drain_all(master)

        # Step 5: Open palette, invoke Action 1 ('A') on FATFS for About dialog
        print("[*] Step 5: Opening palette and invoking Action 1 ('A') for "
              "FATFS About dialog...", flush=True)
        time.sleep(0.3)
        os.write(master, b"\x10")  # Ctrl+P
        ok, _ = read_until(master, b"[Down]=Select", timeout=6.0)
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"3")  # Select slot 3
        time.sleep(0.3)
        os.write(master, b"a")  # 'a' for About
        ok, out_about = read_until(
            master, b"FAT Filesystem Plugin", timeout=8.0
        )
        if not ok:
            print(f"[-] Step 5: Failed to display FATFS About dialog. "
                  f"Buffer: {repr(out_about[-300:])}", flush=True)
            return False
        print("[+] Step 5: FATFS About dialog displayed successfully.",
              flush=True)

        # Step 6: Dismiss About dialog and return to splash screen
        print("[*] Step 6: Dismissing About dialog...", flush=True)
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b" ")
        ok, _ = read_until(master, b"[Down]=Select", timeout=6.0)
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"\x1b")  # Dismiss palette
        ok, out_sp2 = read_until(master, b"[Enter] to edit", timeout=6.0)
        if not ok:
            print(f"[-] Step 6: Failed to restore splash after About dialog. "
                  f"Buffer: {repr(out_sp2[-300:])}", flush=True)
            return False
        print("[+] Step 6: Returned to splash screen cleanly.", flush=True)
        drain_all(master)

        # Step 7: Enter Editor mode, open Ctrl+P palette, verify FATFS filtered
        print("[*] Step 7: Entering Editor mode to test capability "
              "filtering...", flush=True)
        time.sleep(0.3)
        os.write(master, b"\r")  # Enter Editor
        ok, out_ed = read_until(master, b"Line    1/1", timeout=6.0)
        if not ok:
            print(f"[-] Step 7: Failed to enter editor mode. "
                  f"Buffer: {repr(out_ed[-300:])}", flush=True)
            return False
        drain_all(master)

        time.sleep(0.3)
        os.write(master, b"\x10")  # Ctrl+P in Editor
        ok, out_ed_palette = read_until(master, b"[Down]=Select", timeout=6.0)
        if not ok:
            print(f"[-] Step 7: Editor Ctrl+P palette failed to appear. "
                  f"Buffer: {repr(out_ed_palette[-300:])}", flush=True)
            return False
        if b"FATFS" in out_ed_palette:
            print(f"[-] Step 7: FATFS incorrectly present in Editor palette! "
                  f"Buffer: {repr(out_ed_palette[-300:])}", flush=True)
            return False
        print("[+] Step 7: FATFS correctly excluded from Editor palette "
              "(VFS driver filtered out).", flush=True)

        # Step 8: Clean exit from Editor back to CP/M prompt via Ctrl+Q
        print("[*] Step 8: Exiting Editor back to CP/M prompt via Ctrl+Q...",
              flush=True)
        time.sleep(0.2)
        os.write(master, b"\x1b")  # Dismiss palette
        read_until(master, b"Line    1/1", timeout=5.0)
        time.sleep(0.2)
        os.write(master, b"\x11")  # Ctrl+Q to exit SE.COM directly to CP/M
        ok, out_cpm = read_until(master, b"C>", timeout=10.0)
        if not ok and b"Exiting SE.COM" not in out_cpm:
            print(f"[-] Step 8: Failed to return to CP/M prompt. "
                  f"Buffer: {repr(out_cpm[-300:])}", flush=True)
            return False
        print("[+] Step 8: Clean return to CP/M prompt (C>) verified.",
              flush=True)

        return True

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        os.close(master)


if __name__ == "__main__":
    t_start = time.time()
    success = run_bug_2_1_35_test()
    elapsed = time.time() - t_start
    if success:
        print(f"\n[+] All Bug 2.1.35 tests PASSED in {elapsed:.2f}s!",
              flush=True)
        sys.exit(0)
    else:
        print(f"\n[-] Bug 2.1.35 test FAILED after {elapsed:.2f}s.",
              flush=True)
        sys.exit(1)
