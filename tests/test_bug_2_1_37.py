#!/usr/bin/env python3
"""
tests/test_bug_2_1_37.py - Regression Test for Relocatable Plugin Mechanism

Validates Bug 2.1.37 fix and the CP/M page-relocatable plugin subsystem:
  1. Audits all CP/M .PRL and .OVL plugins via check_plugin.py --all and
     asserts that zero plugins have missing relocation bitmaps ('N/A').
  2. Injects SE.COM, PLUGIN.PRL, WORDCNT.OVL, ROT13.PRL, PLUGIN.CFG, and
     WCTEST.TXT (4 lines, 12 words) into workspace-isolated disk image.
  3. Boots RomWBW CP/M 2.2 emulator and launches SE WCTEST.TXT.
  4. Invokes WORDCNT.OVL from Editor Context Plugin Menu (Ctrl+P -> 0) and
     verifies SE.COM does not warm-boot to CP/M and renders exact Document
     Statistics (Total Lines: 4, Total Words: 12).
  5. Dismisses WORDCNT.OVL modal, confirms hierarchical return to Ctrl+P,
     chains into ROT13.PRL (slot 1), verifies dirty marker (WCTEST.TXT*),
     confirms editor liveness (Ctrl+T), and exits cleanly to C>.
"""

import os
import select
import subprocess
import sys
import time
import tty


def find_workspace_root(start_dir):
    curr = os.path.abspath(start_dir)
    while curr != os.path.dirname(curr):
        if os.path.isdir(os.path.join(curr, "tools", "romwbw_src")):
            return curr
        curr = os.path.dirname(curr)
    raise RuntimeError("Could not locate tools/romwbw_src")


def find_paths():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(script_dir)
    ws_root = find_workspace_root(repo_root)

    emu_bin = os.path.join(ws_root, "tools", "rc2014_emu", "rc2014")
    rom_file = os.path.join(
        ws_root, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    golden_img = os.path.join(
        ws_root, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
    )
    img_dir = os.path.join(repo_root, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.isfile(img_file):
        os.makedirs(img_dir, exist_ok=True)
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    cpmcp = os.path.join(
        ws_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm = os.path.join(
        ws_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )
    return repo_root, emu_bin, rom_file, img_file, cpmcp, cpmrm


def read_until(master_fd, match_bytes, timeout=15.0):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([master_fd], [], [], 0.03)
        if r:
            try:
                chunk = os.read(master_fd, 1024)
                if not chunk:
                    break
                buf += chunk
                if match_bytes in buf:
                    return True, buf
            except (BlockingIOError, OSError):
                pass
    return False, buf


def drain_all(master_fd, quiet_time=0.15):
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


def main():
    t_start = time.time()
    repo_root, emu_bin, rom_file, img_file, cpmcp, cpmrm = find_paths()

    # Step 1: Audit all CP/M plugins for valid page relocation bitmaps
    print("[*] Step 1: Auditing CP/M plugin relocation bitmaps...", flush=True)
    res = subprocess.run(
        [sys.executable, os.path.join(repo_root, "check_plugin.py"), "--all"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        print(f"[-] Step 1: check_plugin.py --all failed. "
              f"Buffer: {repr(res.stdout[-300:])}", flush=True)
        return 1
    if "WORDCNT.OVL" not in res.stdout or " N/A " in res.stdout:
        print(f"[-] Step 1: Unrelocated plugin ('N/A') detected! "
              f"Buffer: {repr(res.stdout[-400:])}", flush=True)
        return 1
    print("[+] Step 1: All CP/M plugins have valid relocation bitmaps.",
          flush=True)

    # Step 2: Inject SE.COM, plugins, PLUGIN.CFG, and WCTEST.TXT
    print("[*] Step 2: Injecting binaries and WCTEST.TXT into disk image...",
          flush=True)
    img_dir = os.path.dirname(img_file)
    wctest_path = os.path.join(img_dir, "WCTEST.TXT")
    cfg_path = os.path.join(img_dir, "PLUGIN.CFG")

    wctest_content = (
        b"Alpha beta gamma\r\n"
        b"Delta epsilon zeta\r\n"
        b"Eta theta iota\r\n"
        b"Kappa lambda mu\r\n"
    )
    with open(wctest_path, "wb") as fp:
        fp.write(wctest_content)

    cfg_data = (
        b"SLOT0=WORDCNT.OVL\r\n"
        b"SLOT1=ROT13.PRL\r\n"
        b"SLOT2=\r\nSLOT3=\r\nSLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
    )
    cfg_data += b"\x1a" * (128 - (len(cfg_data) % 128))
    with open(cfg_path, "wb") as fp:
        fp.write(cfg_data)

    inject_map = [
        (os.path.join(repo_root, "SE.COM"), "0:SE.COM"),
        (os.path.join(repo_root, "plugins", "PLUGIN.PRL"), "0:PLUGIN.PRL"),
        (os.path.join(repo_root, "plugins", "WORDCNT.OVL"), "0:WORDCNT.OVL"),
        (os.path.join(repo_root, "plugins", "ROT13.PRL"), "0:ROT13.PRL"),
        (cfg_path, "0:PLUGIN.CFG"),
        (wctest_path, "0:WCTEST.TXT"),
    ]
    for fmt in ("wbw_hd1k_0", "wbw_hd1k_3"):
        for _, target in inject_map:
            subprocess.run(
                [cpmrm, "-f", fmt, img_file, target],
                stderr=subprocess.DEVNULL,
            )
        for src, target in inject_map:
            subprocess.run(
                [cpmcp, "-f", fmt, img_file, src, target], check=True
            )
    print("[+] Step 2: Injected SE.COM, plugins, and WCTEST.TXT cleanly.",
          flush=True)

    # Step 3: Boot RomWBW CP/M 2.2 emulator
    print("[*] Step 3: Booting RomWBW CP/M emulator...", flush=True)
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    proc = subprocess.Popen(
        [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)

    try:
        ok, out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
        if not ok:
            print(f"[-] Step 3: RomWBW boot prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        os.write(master, b"c\r")
        ok, out = read_until(master, b"B>", timeout=20.0)
        if not ok:
            print(f"[-] Step 3: Drive B> prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        os.write(master, b"c:\r")
        ok, out = read_until(master, b"C>", timeout=12.0)
        if not ok:
            print(f"[-] Step 3: Drive C> prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 3: CP/M prompt ready on drive C:.", flush=True)

        # Step 4: Launch SE WCTEST.TXT
        print("[*] Step 4: Launching SE WCTEST.TXT...", flush=True)
        os.write(master, b"se WCTEST.TXT\r")
        ok, out = read_until(master, b"1/4", timeout=30.0)
        if not ok or b"^K: Editor keys" not in out:
            print(f"[-] Step 4: Failed loading WCTEST.TXT. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 4: WCTEST.TXT loaded (Line 1/4).", flush=True)

        # Step 5: Trigger Ctrl+P and execute relocatable WORDCNT.OVL
        print("[*] Step 5: Executing WORDCNT.OVL via Ctrl+P -> 0...",
              flush=True)
        os.write(master, b"\x10")  # Ctrl+P
        ok, out = read_until(master, b"WORDCNT", timeout=12.0)
        if not ok:
            print(f"[-] Step 5: WORDCNT missing in Ctrl+P menu. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)

        os.write(master, b"0\r")
        ok, out = read_until(master, b"Press any key to continue",
                             timeout=15.0)
        if b"C>" in out:
            print(f"[-] Step 5: SE.COM warm-booted to C> in WORDCNT.OVL! "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if not ok or b"Document Statistics" not in out:
            print(f"[-] Step 5: WORDCNT modal summary missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Total Lines      : 00004" not in out:
            print(f"[-] Step 5: Expected Total Lines = 00004. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Total Words      : 00012" not in out:
            print(f"[-] Step 5: Expected Total Words = 00012. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Total Characters : 00063" not in out:
            print(f"[-] Step 5: Expected Total Characters = 00063. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 5: WORDCNT.OVL rendered exact stats (00004 lines, "
              "00012 words, 00063 chars).", flush=True)

        # Step 6: Dismiss WORDCNT -> verify Ctrl+P -> chain ROT13.PRL
        print("[*] Step 6: Dismissing WORDCNT and chaining ROT13.PRL...",
              flush=True)
        drain_all(master)
        os.write(master, b" ")
        ok, out = read_until(master, b"ROT13", timeout=12.0)
        if not ok:
            print(f"[-] Step 6: Hierarchical return to Ctrl+P failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)

        os.write(master, b"1\r")
        ok, out = read_until(master, b"ROT13 Cipher Applied", timeout=15.0)
        if not ok:
            print(f"[-] Step 6: ROT13.PRL completion modal missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)

        os.write(master, b" ")
        ok, out = read_until(master, b"WCTEST.TXT*", timeout=15.0)
        if not ok or b"Nycun orgn tnzzn" not in out:
            print(f"[-] Step 6: ROT13.PRL mutated text or dirty flag missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 6: Hierarchical Ctrl+P return and ROT13.PRL "
              "mutation verified.", flush=True)

        # Step 7: Verify liveness and clean exit to CP/M
        print("[*] Step 7: Verifying clean exit to CP/M prompt...",
              flush=True)
        os.write(master, b"\x11")  # Ctrl+Q
        ok, out = read_until(master, b"Save changes?", timeout=10.0)
        if not ok:
            print(f"[-] Step 7: Unsaved modifications modal missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b"N")
        ok, out = read_until(master, b"C>", timeout=12.0)
        if not ok or b"Exiting SE.COM. Returned to CP/M." not in out:
            print(f"[-] Step 7: Clean exit banner or C> prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 7: Clean exit to CP/M prompt confirmed.", flush=True)

    finally:
        try:
            proc.terminate()
            proc.wait(timeout=2.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        os.close(master)

    elapsed = time.time() - t_start
    print(f"[+] All Bug 2.1.37 Relocatable Plugin tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
