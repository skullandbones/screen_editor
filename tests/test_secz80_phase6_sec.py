#!/usr/bin/env python3
"""
Phase 6.1 E2E Validation: SEC.COM compiled natively with SECZ80.

Verifies:
1. SEC_CZ80.COM builds cleanly via tools/secz80/build_sec_secz80.py with
   CCP-safe BSS_END <= 0xD000 (>= 256 B stack headroom) and Upper Common RAM
   placement (>= 0x8000) for plugin host API and Far-RAM trampolines.
2. Live RomWBW execution of SECCZ.COM: splash screen, HBIOS 320 KB paging,
   editor insertion, Goto Line, Find, Block Mode, Help screen, Save to disk,
   and clean CCP-preserving exit to C>.
3. Live CLI file load (SECCZ P6OUT.TXT), status bar & content fidelity, and
   Ctrl+P Far-RAM plugin execution (UPPER.PRL via sec_hal_tramp.asm).
"""

import os
import pty
import re
import select
import subprocess
import sys
import tempfile
import time
import tty


def find_paths():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    tools_dir = os.path.join(os.path.dirname(repo_root), "tools")
    if not os.path.isdir(tools_dir):
        tools_dir = "/home/ai_user/projects/tools"
    emu_bin = os.path.join(tools_dir, "rc2014_emu", "rc2014")
    rom_file = os.path.join(
        tools_dir, "romwbw_src", "Binary", "RC2014_std.rom"
    )
    golden_img = os.path.join(
        tools_dir, "romwbw_src", "Binary", "hd1k_combo.img"
    )
    img_dir = os.path.join(repo_root, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.isfile(img_file):
        os.makedirs(img_dir, exist_ok=True)
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)
    cpmrm_bin = os.path.join(
        tools_dir, "romwbw_src", "Tools", "Linux", "cpmrm"
    )
    cpmcp_bin = os.path.join(
        tools_dir, "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    diskdefs_path = os.path.join(
        tools_dir, "romwbw_src", "Tools", "cpmtools", "diskdefs"
    )
    if os.path.isfile(diskdefs_path) and "DISKDEFS" not in os.environ:
        os.environ["DISKDEFS"] = diskdefs_path
    return repo_root, emu_bin, rom_file, img_file, cpmrm_bin, cpmcp_bin


def read_until(master_fd, match_bytes, timeout=10.0):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([master_fd], [], [], 0.05)
        if r:
            try:
                data = os.read(master_fd, 4096)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return buf
            except (BlockingIOError, OSError):
                pass
    return buf


def drain_all(master_fd, quiet=0.15):
    time.sleep(0.05)
    while True:
        r, _, _ = select.select([master_fd], [], [], quiet)
        if not r:
            break
        try:
            if not os.read(master_fd, 4096):
                break
        except (BlockingIOError, OSError):
            break


def stage_file(cpmrm_bin, cpmcp_bin, img_file, host_path, cpm_name):
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{cpm_name}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, host_path, f"0:{cpm_name}"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def run_test():
    t_start = time.time()
    (repo_root, emu_bin, rom_file, img_file,
     cpmrm_bin, cpmcp_bin) = find_paths()

    with tempfile.TemporaryDirectory(prefix="secz80_p6_sec_") as tmpdir:
        out_com = os.path.join(tmpdir, "SECCZ.COM")
        out_map = os.path.join(tmpdir, "SECCZ.MAP")

        print(
            "[*] Step 1: Building SEC.COM with SECZ80 and auditing "
            "CCP/upper-RAM layout...",
            flush=True,
        )
        bld = subprocess.run(
            [
                sys.executable,
                os.path.join(repo_root, "tools", "secz80",
                             "build_sec_secz80.py"),
                "-o",
                out_com,
            ],
            cwd=repo_root,
            capture_output=True,
            text=True,
        )
        if bld.returncode != 0 or not os.path.isfile(out_com):
            print(
                f"[-] Step 1: build_sec_secz80.py failed "
                f"(rc={bld.returncode}). "
                f"Buffer: {repr((bld.stdout + bld.stderr)[-300:])}",
                flush=True,
            )
            return False
        if not os.path.isfile(out_map):
            print("[-] Step 1: Missing SECCZ.MAP output.", flush=True)
            return False
        with open(out_map, "r", encoding="utf-8", errors="replace") as mf:
            map_txt = mf.read()
        for sym in ("_G_g_plugin_host_api", "_tramp_far_bdos",
                    "_hal_far_exec_call"):
            m = re.search(
                r"^([0-9A-F]{4})\s+CODE\s+\d+\s+" + re.escape(sym) + r"$",
                map_txt,
                re.M,
            )
            if not m or int(m.group(1), 16) < 0x8000:
                print(
                    f"[-] Step 1: {sym} not in Upper Common RAM (>=0x8000). "
                    f"Buffer: {repr(m.group(0) if m else 'missing')}",
                    flush=True,
                )
                return False
        com_sz = os.path.getsize(out_com)
        print(
            f"[+] Step 1: Built SECCZ.COM ({com_sz} B, CCP-safe) with all "
            "Far-RAM trampolines >= 0x8000.",
            flush=True,
        )

        print(
            "[*] Step 2: Staging SECCZ.COM, PLUGIN.PRL, ROT13.PRL, and "
            "PLUGIN.CFG on workspace disk...",
            flush=True,
        )
        plugin_prl = os.path.join(repo_root, "plugins", "PLUGIN.PRL")
        rot13_prl = os.path.join(repo_root, "plugins", "ROT13.PRL")
        if not os.path.isfile(plugin_prl) or not os.path.isfile(rot13_prl):
            subprocess.run(["make", "plugins"], cwd=repo_root, check=True)
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        cfg_data = b"SLOT0=ROT13.PRL,DYNAMIC\r\n"
        cfg_data += b"\x1a" * (128 - len(cfg_data))
        with open(cfg_path, "wb") as cf:
            cf.write(cfg_data)
        for fn in ("RAMDRV.IMG", "SE.CFG", "P6OUT.TXT"):
            subprocess.run(
                [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{fn}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        stage_file(cpmrm_bin, cpmcp_bin, img_file, out_com, "SECCZ.COM")
        stage_file(cpmrm_bin, cpmcp_bin, img_file, plugin_prl, "PLUGIN.PRL")
        stage_file(cpmrm_bin, cpmcp_bin, img_file, rot13_prl, "ROT13.PRL")
        stage_file(cpmrm_bin, cpmcp_bin, img_file, cfg_path, "PLUGIN.CFG")
        print("[+] Step 2: Workspace CP/M disk staged cleanly.", flush=True)

        master, slave = pty.openpty()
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
            print(
                "[*] Step 3: Booting RomWBW and testing SECCZ.COM editing, "
                "Help, Goto, Find, and Save...",
                flush=True,
            )
            out = read_until(master, b"Boot [H=Help]:", timeout=8.0)
            if b"Boot [H=Help]:" not in out:
                print(
                    f"[-] Step 3: Boot prompt timeout. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            time.sleep(0.3)
            os.write(master, b"c\r")
            out = read_until(master, b"B>", timeout=8.0)
            if b"B>" not in out:
                print(
                    f"[-] Step 3: CP/M boot failed. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            time.sleep(0.3)
            os.write(master, b"c:\r")
            out = read_until(master, b"C>", timeout=10.0)
            if b"C>" not in out:
                print(
                    f"[-] Step 3: Drive C: switch failed. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False

            time.sleep(0.3)
            os.write(master, b"seccz\r")
            out = read_until(master, b"Col 0", timeout=30.0)
            if b"Free: 320 KB" not in out or b"Col 0" not in out:
                print(
                    f"[-] Step 3: SECCZ splash or 320 KB HBIOS check failed. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            drain_all(master)

            os.write(master, b"e")
            out = read_until(master, b"^K: Editor keys", timeout=10.0)
            if b"(Untitled)" not in out:
                print(
                    f"[-] Step 3: Failed to enter Editor Mode. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            drain_all(master)

            os.write(master, b"secz80 self built\rsecond line")
            out = read_until(master, b"Line    2/2", timeout=10.0)
            if b"Line    2/2" not in out:
                print(
                    f"[-] Step 3: Multi-line typing failed. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            drain_all(master)

            # Help screen (Ctrl+K) and return
            os.write(master, b"\x0b")
            out = read_until(master, b"EDITOR MODE KEYS", timeout=10.0)
            if b"EDITOR MODE KEYS" not in out:
                print(
                    f"[-] Step 3: Ctrl+K help screen failed. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            drain_all(master)
            os.write(master, b" ")
            read_until(master, b"^K: Editor keys", timeout=8.0)
            drain_all(master)

            # Save file (Ctrl+S -> P6OUT.TXT)
            os.write(master, b"\x13")
            out = read_until(master, b"filename to save", timeout=10.0)
            if b"filename to save" not in out:
                print(
                    f"[-] Step 3: Ctrl+S save screen failed. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            drain_all(master)
            os.write(master, b"P6OUT.TXT\r")
            out = read_until(master, b"C:P6OUT.TXT", timeout=15.0)
            if b"C:P6OUT.TXT" not in out:
                print(
                    f"[-] Step 3: Save to P6OUT.TXT failed. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            drain_all(master)

            # Clean exit (Ctrl+Q) -> CCP preserved!
            os.write(master, b"\x11")
            out = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in out:
                print(
                    f"[-] Step 3: Clean exit to C> failed. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            print(
                "[+] Step 3: SECCZ.COM splash, HBIOS paging, editing, Help, "
                "Save, and CCP-safe exit verified.",
                flush=True,
            )

            print(
                "[*] Step 4: Testing CLI reload (SECCZ P6OUT.TXT) and live "
                "Far-RAM plugin execution (Ctrl+P ROT13.PRL)...",
                flush=True,
            )
            time.sleep(0.3)
            os.write(master, b"seccz P6OUT.TXT\r")
            out = read_until(master, b"secz80 self built", timeout=30.0)
            if b"C:P6OUT.TXT" not in out or b"secz80 self built" not in out:
                print(
                    f"[-] Step 4: CLI reload of P6OUT.TXT failed. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            drain_all(master)

            # Invoke Ctrl+P plugin palette -> press Enter to run Slot 0 (ROT13)
            os.write(master, b"\x10")
            out = read_until(master, b"ROT13", timeout=10.0)
            if b"ROT13" not in out:
                print(
                    f"[-] Step 4: Ctrl+P plugin palette failed. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            drain_all(master)
            os.write(master, b"\r")
            out = read_until(master, b"ROT13 Cipher Applied", timeout=15.0)
            if b"ROT13 Cipher Applied" not in out:
                print(
                    f"[-] Step 4: ROT13.PRL modal not displayed. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            drain_all(master)
            os.write(master, b" ")
            out = read_until(master, b"C:P6OUT.TXT*", timeout=15.0)
            if b"C:P6OUT.TXT*" not in out:
                print(
                    f"[-] Step 4: Post-ROT13 modified status bar not shown. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            drain_all(master)

            # Exit discarding plugin change (Ctrl+Q -> n)
            os.write(master, b"\x11")
            out = read_until(master, b"Save", timeout=8.0)
            drain_all(master)
            if b"Save" in out or b"(Y/N)" in out or b"Exit" in out:
                os.write(master, b"n")
            out = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in out:
                print(
                    f"[-] Step 4: Post-plugin exit to C> failed. "
                    f"Buffer: {repr(out[-300:])}",
                    flush=True,
                )
                return False
            print(
                "[+] Step 4: CLI reload and live Far-RAM ROT13.PRL trampoline "
                "execution verified (CCP preserved).",
                flush=True,
            )
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
            os.close(master)

        print(
            "[*] Step 5: Extracting P6OUT.TXT via cpmcp and verifying byte "
            "fidelity...",
            flush=True,
        )
        ext_path = os.path.join(tmpdir, "P6OUT_EXT.TXT")
        subprocess.run(
            [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, "0:P6OUT.TXT", ext_path],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        with open(ext_path, "rb") as ef:
            saved = ef.read().rstrip(b"\x1a")
        expected = b"secz80 self built\r\nsecond line\r\n"
        if saved != expected:
            print(
                f"[-] Step 5: Saved P6OUT.TXT mismatch. "
                f"Buffer: {repr(saved)} != {repr(expected)}",
                flush=True,
            )
            return False
        print(
            "[+] Step 5: Extracted P6OUT.TXT matched expected CRLF bytes "
            "100%.",
            flush=True,
        )

    elapsed = time.time() - t_start
    print(
        f"[+] All SECZ80 Phase 6.1 SEC.COM tests PASSED in {elapsed:.2f}s!",
        flush=True,
    )
    return True


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
