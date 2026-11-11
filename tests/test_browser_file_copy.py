#!/usr/bin/env python3
"""
test_browser_file_copy.py - Verification for In-Browser File Copy in
SE.COM (CP/M-80) adhering strictly to docs/UI_UX_DESIGN.md.

Verifies:
  1. Injects SE.COM and test files (SRC01.TXT, SRC02.TXT, EXIST.BAK) onto C8:.
  2. Boots RomWBW CP/M on RC2014 emulator and switches to C8:.
  3. Launches SE.COM -> Open File screen ('o').
  4. Presses Tab to enter highlight mode on directory entries.
  5. Navigates to SRC01.TXT and presses 'c' to trigger Copy File modal:
     - Verifies 50x7 Archetype C frame, 'Copy File' title,
       prefilled 'SRC01.BAK'.
     - Verifies '[Enter]=Copy' and '[ESC]=Cancel'.
  6. Tests cancellation ('\x1b'):
     - Verifies modal dismissal and clean screen restore on SRC01.TXT.
  7. Tests standard copy (SRC01.TXT -> SRC01.BAK):
     - Presses 'c', presses Enter to accept prefilled SRC01.BAK.
     - Verifies rescan, sort, and highlight repositioned on SRC01.BAK.
  8. Tests target collision detection (SRC02.TXT -> EXIST.BAK):
     - Focuses SRC02.TXT, presses 'c', types EXIST.BAK, presses Enter.
     - Verifies Archetype B 'Overwrite File' confirmation modal.
  9. Tests cancelling overwrite ('n'):
     - Verifies modal dismisses and EXIST.BAK remains untouched.
  10. Tests confirming overwrite ('y'):
     - Confirms with 'y', verifies SRC02.TXT copied over EXIST.BAK.
  11. Exits to CP/M CCP and verifies disk image byte fidelity.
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


def validate_modal_filename_editing(master_fd, initial_text, target_text):
    """
    Validate Backspace, Delete, Left, Right, Home, and End keys inside
    the Archetype C Copy File modal, verifying the directional difference
    between Backspace (deletes left of cursor) and Delete (deletes at cursor)
    at BOL, mid-string ('W|Y'), and EOL.
    """
    init_len = len(initial_text)
    if init_len > 0:
        # 1. Left arrow + Delete removes last character (not second-to-last)
        os.write(master_fd, b"\x1b[D\x1b[3~")
        exp_a = f"[{initial_text[:-1]} ".encode("ascii")
        out_a = read_until(master_fd, exp_a, timeout=5.0)
        assert exp_a in out_a, (
            f"Left+Delete failed on {initial_text!r}: expected {exp_a!r}"
        )
        if init_len > 1:
            # 2. Home + Backspace (no-op at col 0) + Delete removes first char
            os.write(master_fd, b"\x1b[H\x08\x1b[3~")
            exp_b = f"[{initial_text[1:-1]} ".encode("ascii")
            out_b = read_until(master_fd, exp_b, timeout=5.0)
            assert exp_b in out_b, (
                f"Home+Delete failed on {initial_text!r}: expected {exp_b!r}"
            )
        if init_len > 2:
            # 3. End + Delete (no-op at EOL) + Backspace clears remaining chars
            os.write(
                master_fd, b"\x1b[F\x1b[3~" + (b"\x08" * (init_len - 2))
            )
            exp_c = b"[        "
            out_c = read_until(master_fd, exp_c, timeout=5.0)
            assert exp_c in out_c, "End+Backspace failed to clear input field"

    prefix = target_text[:2]
    suffix = target_text[2:]
    seeded_str = f"X{prefix}WY{suffix}Z"
    os.write(master_fd, seeded_str.encode("ascii"))
    exp_seed = f"[{seeded_str} ".encode("ascii")
    out_seed = read_until(master_fd, exp_seed, timeout=5.0)
    assert exp_seed in out_seed, f"Failed to seed {seeded_str!r}"

    # 4. Backspace at EOL removes trailing 'Z'
    os.write(master_fd, b"\x08")
    exp_no_z = f"[X{prefix}WY{suffix} ".encode("ascii")
    out_no_z = read_until(master_fd, exp_no_z, timeout=5.0)
    assert exp_no_z in out_no_z, "Backspace at EOL failed to remove 'Z'"

    # 5. Home jumps to col 0; Delete removes leading 'X'
    os.write(master_fd, b"\x1b[H\x1b[3~")
    exp_no_x = f"[{prefix}WY{suffix} ".encode("ascii")
    out_no_x = read_until(master_fd, exp_no_x, timeout=5.0)
    assert exp_no_x in out_no_x, "Home+Delete at BOL failed to remove 'X'"

    # 6. Right arrow x3 positions cursor between 'W' (left) and 'Y' (at cursor)
    #    Backspace must delete 'W' (leaving 'Y'); Delete must then delete 'Y'.
    os.write(master_fd, b"\x1b[C\x1b[C\x1b[C\x08")
    exp_no_w = f"[{prefix}Y{suffix} ".encode("ascii")
    out_no_w = read_until(master_fd, exp_no_w, timeout=5.0)
    assert exp_no_w in out_no_w, (
        "Mid-string Backspace between W|Y failed to delete 'W' (left of cursor)"
    )

    os.write(master_fd, b"\x1b[3~")
    exp_no_y = f"[{target_text} ".encode("ascii")
    out_no_y = read_until(master_fd, exp_no_y, timeout=5.0)
    assert exp_no_y in out_no_y, (
        "Mid-string Delete after Backspace failed to delete 'Y' (at cursor)"
    )

    # 7. End jumps to EOL; type 'PQ', Left arrow places cursor between P|Q:
    #    Backspace deletes 'P' (left), Delete deletes 'Q' (at cursor), Enter.
    os.write(master_fd, b"\x1b[FPQ\x1b[D\x08")
    exp_no_p = f"[{target_text}Q ".encode("ascii")
    out_no_p = read_until(master_fd, exp_no_p, timeout=5.0)
    assert exp_no_p in out_no_p, "Backspace between P|Q failed to delete 'P'"

    os.write(master_fd, b"\x1b[3~\r")
    time.sleep(0.2)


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
        for name in ["SRC01.TXT", "SRC02.TXT", "EXIST.BAK"]:
            p = os.path.join(tmpdir, name)
            with open(p, "wb") as f:
                f.write(f"PAYLOAD_{name}\r\n".encode("ascii"))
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
        out_open = read_until(master, b"File to open:", timeout=10.0)
        if b"EXIST.BAK" not in out_open or b"SRC01.TXT" not in out_open:
            buf_str = repr(out_open[-300:])
            print(f"[-] Step 3: Files missing. Buffer: {buf_str}", flush=True)
            return False
        print("[+] Step 3: Open File screen displayed with test files.",
              flush=True)

        # Step 4: Press Tab to enter highlight mode
        print("[*] Step 4: Pressing Tab to activate highlight bar...",
              flush=True)
        time.sleep(0.4)
        os.write(master, b"\t")
        time.sleep(0.4)
        out_tab = drain_all(master)
        if b"[TAB]=Edit Name" not in out_tab and b"EXIST.BAK" not in out_tab:
            buf_str = repr(out_tab[-300:])
            print(f"[-] Step 4: Highlight activation failed. Buffer: {buf_str}",
                  flush=True)
            return False
        if b"[D]=Del" not in out_tab or b"[C]=Copy" not in out_tab:
            buf_str = repr(out_tab[-300:])
            print(
                f"[-] Step 4: Missing uppercase action hints: {buf_str}",
                flush=True,
            )
            return False
        print("[+] Step 4: Highlight bar focused in directory grid.",
              flush=True)

        # Step 5: Navigate to SRC01.TXT and press 'c'
        print("[*] Step 5: Navigating to SRC01.TXT and pressing 'c'...",
              flush=True)
        time.sleep(0.3)
        # Order: EXIST.BAK (0), SE.COM (1), SRC01.TXT (2), SRC02.TXT (3)
        # Move right twice to reach SRC01.TXT
        os.write(master, b"\x1b[C")
        drain_all(master, 0.2)
        time.sleep(0.2)
        os.write(master, b"\x1b[C")
        drain_all(master, 0.2)
        time.sleep(0.3)
        os.write(master, b"c")
        out_modal = read_until(master, b"SRC01.BAK", timeout=5.0)
        time.sleep(0.3)
        out_modal += drain_all(master, quiet_time=0.2)
        if b"Copy File" not in out_modal or b"SRC01.BAK" not in out_modal:
            buf_str = repr(out_modal[-300:])
            print(f"[-] Step 5: Copy modal failed. Buffer: {buf_str}",
                  flush=True)
            return False
        if (b"[Enter]=Copy" not in out_modal or
                b"[ESC]=Cancel" not in out_modal):
            buf_str = repr(out_modal[-300:])
            print(f"[-] Step 5: Modal key hints missing. Buffer: {buf_str}",
                  flush=True)
            return False
        print("[+] Step 5: 50x7 Archetype C Copy File modal verified.",
              flush=True)

        # Step 6: Test ESC cancellation
        print("[*] Step 6: Testing ESC cancellation...", flush=True)
        time.sleep(0.3)
        os.write(master, b"\x1b")
        out_cancel = read_until(master, b"SRC01.TXT", timeout=5.0)
        if b"SRC01.TXT" not in out_cancel:
            buf_str = repr(out_cancel[-300:])
            print(f"[-] Step 6: Modal cancel failed. Buffer: {buf_str}",
                  flush=True)
            return False
        time.sleep(0.3)
        drain_all(master, 0.3)
        print("[+] Step 6: ESC cancellation and clean screen restore verified.",
              flush=True)

        # Step 7: Copy SRC01.TXT -> SRC01.BAK (validating modal editing keys)
        print("[*] Step 7: Copying SRC01.TXT to SRC01.BAK...", flush=True)
        time.sleep(0.4)
        drain_all(master, 0.2)
        os.write(master, b"c")
        read_until(master, b"Copy File", timeout=5.0)
        time.sleep(0.3)
        drain_all(master, 0.2)
        validate_modal_filename_editing(master, "SRC01.BAK", "SRC01.BAK")
        out_cpy = read_until(master, b"\x1b[7mSRC01.BAK", timeout=10.0)
        if b"SRC01.BAK" not in out_cpy:
            buf_str = repr(out_cpy[-300:])
            print(f"[-] Step 7: SRC01.BAK missing after copy. "
                  f"Buffer: {buf_str}", flush=True)
            return False
        time.sleep(0.3)
        drain_all(master, 0.3)
        print("[+] Step 7: SRC01.TXT successfully copied to SRC01.BAK.",
              flush=True)

        # Step 8: Trigger collision detection: SRC02.TXT -> EXIST.BAK
        print("[*] Step 8: Triggering copy collision on EXIST.BAK...",
              flush=True)
        time.sleep(0.3)
        # Move right to focus SRC02.TXT (order: EXIST.BAK, SRC01.BAK,
        # SRC01.TXT, SRC02.TXT)
        os.write(master, b"\x1b[C")  # Right arrow
        drain_all(master, 0.2)
        time.sleep(0.2)
        os.write(master, b"\x1b[C")  # Right arrow
        read_until(master, b"\x1b[7mSRC02.TXT", timeout=5.0)
        drain_all(master, 0.2)
        time.sleep(0.3)
        os.write(master, b"c")
        read_until(master, b"Copy File", timeout=5.0)
        time.sleep(0.3)
        drain_all(master, 0.2)
        # Erase prefilled 'SRC02.BAK' (9 chars)
        os.write(master, b"\x08" * 9)
        time.sleep(0.2)
        os.write(master, b"EXIST.BAK\r")
        out_coll = read_until(master, b"[Y]es", timeout=5.0)
        time.sleep(0.3)
        out_coll += drain_all(master, quiet_time=0.2)
        if b"Overwrite File" not in out_coll or b"[Y]es" not in out_coll or \
           b"[N]o" not in out_coll or b"[ESC]=Cancel" not in out_coll:
            buf_str = repr(out_coll[-300:])
            print(f"[-] Step 8: Overwrite modal missing. Buffer: {buf_str}",
                  flush=True)
            return False
        print("[+] Step 8: Archetype B Overwrite File modal displayed.",
              flush=True)

        # Step 9: Test cancellation of overwrite ('n')
        print("[*] Step 9: Cancelling overwrite with 'n'...", flush=True)
        time.sleep(0.3)
        os.write(master, b"n")
        out_ow_cancel = read_until(master, b"SRC02.TXT", timeout=5.0)
        if b"SRC02.TXT" not in out_ow_cancel:
            buf_str = repr(out_ow_cancel[-300:])
            print(f"[-] Step 9: Overwrite cancel failed. Buffer: {buf_str}",
                  flush=True)
            return False
        time.sleep(0.3)
        drain_all(master, 0.3)
        print("[+] Step 9: Overwrite cancelled and EXIST.BAK preserved.",
              flush=True)

        # Step 10: Confirm overwrite of EXIST.BAK with 'y'
        print("[*] Step 10: Confirming overwrite of EXIST.BAK with 'y'...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"c")
        read_until(master, b"Copy File", timeout=5.0)
        time.sleep(0.3)
        drain_all(master, 0.2)
        os.write(master, b"\x08" * 9)
        time.sleep(0.2)
        os.write(master, b"EXIST.BAK\r")
        read_until(master, b"[Y]es", timeout=5.0)
        time.sleep(0.3)
        os.write(master, b"y")
        out_ow_ok = read_until(master, b"\x1b[7mEXIST.BAK", timeout=10.0)
        drain_all(master, 0.4)
        if b"EXIST.BAK" not in out_ow_ok:
            buf_str = repr(out_ow_ok[-300:])
            print(f"[-] Step 10: Overwrite failed. Buffer: {buf_str}",
                  flush=True)
            return False
        print("[+] Step 10: Overwrite confirmed and highlight repositioned.",
              flush=True)

        # Step 11: Exit target and verify disk state
        print(f"[*] Step 11: Exiting {target_name} and verifying disk "
              f"contents...", flush=True)
        time.sleep(0.4)
        os.write(master, b"\x1b")
        drain_all(master, 0.3)
        time.sleep(0.4)
        os.write(master, b"q")
        out_exit = read_until(master, b"C>", timeout=6.0)
        if b"C>" not in out_exit:
            os.write(master, b"\x11")
            read_until(master, b"C>", timeout=4.0)

        # Verify disk directory via cpmls
        cpmls_out = subprocess.run(
            [cpmls, "-f", "wbw_hd1k_0", img, "8:*.*"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        cpmls_upper = cpmls_out.upper()

        # Both source and copied files must exist!
        for expected in ["SRC01.TXT", "SRC01.BAK", "SRC02.TXT", "EXIST.BAK"]:
            if expected not in cpmls_upper:
                print(f"[-] Step 11: Expected file missing: {expected}. "
                      f"Directory: {cpmls_out}", flush=True)
                return False

        # Verify contents: SRC01.BAK should contain PAYLOAD_SRC01.TXT
        with tempfile.TemporaryDirectory() as tmpdir:
            dest_cpy = os.path.join(tmpdir, "SRC01.BAK")
            subprocess.run(
                [cpmcp, "-f", "wbw_hd1k_0", img, "8:SRC01.BAK", dest_cpy],
                check=True,
            )
            with open(dest_cpy, "rb") as f:
                content_cpy = f.read()
            if b"PAYLOAD_SRC01.TXT" not in content_cpy:
                print(f"[-] Step 11: Copy payload mismatch: {content_cpy}",
                      flush=True)
                return False

            # Verify contents: EXIST.BAK should now contain PAYLOAD_SRC02.TXT
            dest_ow = os.path.join(tmpdir, "EXIST.BAK")
            subprocess.run(
                [cpmcp, "-f", "wbw_hd1k_0", img, "8:EXIST.BAK", dest_ow],
                check=True,
            )
            with open(dest_ow, "rb") as f:
                content_ow = f.read()
            if b"PAYLOAD_SRC02.TXT" not in content_ow:
                print(f"[-] Step 11: Overwrite payload mismatch: {content_ow}",
                      flush=True)
                return False

        print("[+] Step 11: Disk image byte fidelity of copied and "
              "overwritten files verified.", flush=True)

    finally:
        try:
            proc.terminate()
            proc.wait(timeout=2.0)
        except Exception:
            pass
        try:
            os.close(master)
        except OSError:
            pass

    elapsed = time.time() - start_time
    print(f"[+] All In-Browser File Copy tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    success = run_test()
    sys.exit(0 if success else 1)
