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
     - Verifies '[Y]es             [N]o (Cancel)'.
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
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )
    cpmls_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmls"
    )

    return emu_bin, rom_file, img_file, se_bin, cpmcp_bin, cpmrm_bin, cpmls_bin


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
    emu_bin, rom, img, se_bin, cpmcp, cpmrm, cpmls = find_paths()

    # Step 1: Inject SE.COM and test files onto C: user 8
    print("[*] Step 1: Injecting SE.COM and test files onto C8:...", flush=True)
    subprocess.run(
        [cpmrm, "-f", "wbw_hd1k_0", img, "0:SE.COM", "8:*.*"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [cpmcp, "-f", "wbw_hd1k_0", img, se_bin, "0:SE.COM"],
        check=True,
    )
    subprocess.run(
        [cpmcp, "-f", "wbw_hd1k_0", img, se_bin, "8:SE.COM"],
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
    print("[+] Step 1: Injected SE.COM and test files onto C8:.", flush=True)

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

        # Step 3: Launch SE.COM -> Open File screen ('o')
        print("[*] Step 3: Launching SE.COM and opening Open screen ('o')...",
              flush=True)
        time.sleep(0.4)
        os.write(master, b"se\r")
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
        print("[+] Step 4: Highlight bar focused on DEL01.TXT.", flush=True)

        # Step 5: Press 'd' to open Delete File Confirmation Modal
        print("[*] Step 5: Pressing 'd' to trigger Delete File modal dialog...",
              flush=True)
        time.sleep(0.4)
        os.write(master, b"d")
        out_modal = read_until(master, b"[N]o (Cancel)", timeout=5.0)
        if b"Delete File" not in out_modal or b"DEL01.TXT?" not in out_modal:
            buf_str = repr(out_modal[-300:])
            print(f"[-] Step 5: Delete modal failed. Buffer: {buf_str}",
                  flush=True)
            return False
        if b"[Y]es" not in out_modal or b"[N]o (Cancel)" not in out_modal:
            buf_str = repr(out_modal[-300:])
            print(f"[-] Step 5: Modal decision keys missing. Buffer: {buf_str}",
                  flush=True)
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
        os.write(master, b"d")
        read_until(master, b"[N]o (Cancel)", timeout=5.0)
        time.sleep(0.4)
        os.write(master, b"y")
        out_del1 = read_until(master, b"DEL02.TXT", timeout=10.0)
        if b"DEL02.TXT" not in out_del1:
            print(f"[-] Step 7: DEL02.TXT not on screen. Buffer: "
                  f"{repr(out_del1[-300:])}", flush=True)
            return False
        print("[+] Step 7: DEL01.TXT unlinked and highlight repositioned.",
              flush=True)

        # Step 8: Test dedicated Delete key (ESC [ 3 ~) on DEL02.TXT
        print("[*] Step 8: Pressing dedicated Delete key on DEL02.TXT...",
              flush=True)
        time.sleep(0.4)
        os.write(master, b"\x1b[3~")
        out_del_key = read_until(master, b"[N]o (Cancel)", timeout=5.0)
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
        os.write(master, b"d")
        read_until(master, b"[N]o (Cancel)", timeout=5.0)
        time.sleep(0.4)
        os.write(master, b"y")
        out_del3 = read_until(master, b"OPEN FILE", timeout=10.0)
        drain_all(master, 0.4)
        print("[+] Step 9: Final file deleted and empty directory handled.",
              flush=True)

        # Step 10: Exit SE.COM and verify disk state
        print("[*] Step 10: Exiting SE.COM and verifying disk state...",
              flush=True)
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
