#!/usr/bin/env python3
"""
tests/test_z80dbg_target_modal.py - E2E RomWBW Test for Z80DBG Target Modals

Validates specifying .COM files via Z80DBG.PRL on RomWBW:
1. Startup Tier 1 Open File browser ("Select .COM file to debug") with *.COM
   filter when launching from (Untitled):
   - Verifies *.COM filter displays .COM binaries and hides non-.COM files.
   - Non-existent file shows File Not Found alert and returns to browser.
   - ESC cancels cleanly back to SE.COM with zero bank leak.
2. Startup "Select .COM file to debug" browser with bare stem ('ZMLT1' on
   prefilled 'C0:') -> defaults .COM extension, loads C0:ZMLT1.COM, runs MLT.
3. Mid-session [L] Load .COM opens Tier 1 "Select .COM file to debug" browser:
   - Non-existent file + ESC preserves active C0:ZMLT1.COM session intact.
   - Selecting 'ZDBG1.COM' switches target cleanly and runs ZDBG1.COM.
4. Mid-session [A] Args/Target modal:
   - Populates virtual 0080H command-line tail ('ARG1 23').
   - Switching via drive-prefixed 'C:ZMLT1.COM' loads cleanly.
   - Non-existent 'C:MISSING.COM' preserves active C:ZMLT1.COM session.
"""

import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")

ZDBG_MINI_ASM = """\
\tORG\t0100H

START:
\tLD\tDE,MSG_OK
\tLD\tC,9
\tCALL\t0005H
\tRET

MSG_OK:\tDB\t"ZDBG_MODAL_OK",13,10,"$"
"""

ZMLT_MINI_ASM = """\
\tORG\t0100H

START:
\tLD\tDE,MSG_M
\tLD\tC,9
\tCALL\t0005H
\tLD\tBC,00C0BH
\tDB\t0EDH,04CH
\tLD\tH,B
\tLD\tL,C
\tCALL\tPR_HEX16
\tLD\tE,13
\tCALL\tPR_CH
\tLD\tE,10
\tCALL\tPR_CH
\tRET

PR_CH:
\tLD\tC,2
\tJP\t0005H

PR_HEX16:
\tPUSH\tHL
\tLD\tA,H
\tCALL\tPR_HEX8
\tPOP\tHL
\tLD\tA,L
PR_HEX8:
\tPUSH\tAF
\tRRCA
\tRRCA
\tRRCA
\tRRCA
\tCALL\tPR_NIB
\tPOP\tAF
PR_NIB:
\tAND\t0FH
\tADD\tA,'0'
\tCP\t'9'+1
\tJR\tC,PR_N1
\tADD\tA,7
PR_N1:
\tLD\tE,A
\tJR\tPR_CH

MSG_M:\tDB\t"MLT_MODAL:$"
"""


def strip_ansi(data):
    return ANSI_RE.sub(b"", data)


def read_until(fd, markers, timeout=15.0):
    if isinstance(markers, (bytes, bytearray)):
        markers = [markers]
    buf = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rem = deadline - time.time()
        r, _, _ = select.select([fd], [], [], min(0.2, max(0.01, rem)))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            plain = strip_ansi(buf)
            for m in markers:
                if m in buf or m in plain:
                    return buf
    return buf


def drain_pty(fd, idle_s=0.35, max_s=2.0):
    buf = b""
    deadline = time.time() + max_s
    last_rx = time.time()
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            last_rx = time.time()
        elif time.time() - last_rx >= idle_s:
            break
    return buf


def cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, local_path, cpm_name):
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{cpm_name}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    res = subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, local_path, f"0:{cpm_name}"],
        capture_output=True,
    )
    return res.returncode == 0


def run_test():
    t0 = time.time()
    workspace_root = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    if not os.path.isdir(os.path.join(workspace_root, "tools")):
        workspace_root = os.path.abspath(
            os.path.join(REPO_ROOT, "..", "screen_editor")
        )
    img_dir = os.path.join(REPO_ROOT, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    golden_img = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
    )
    emu_bin = os.path.join(workspace_root, "tools", "rc2014_emu", "rc2014")
    rom_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    z80asm_bin = os.path.join(
        workspace_root, "tools", "z88dk", "bin", "z88dk-z80asm"
    )
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )

    print("[*] Step 1: Preparing workspace disk image with ZDBG1.COM, "
          "ZMLT1.COM, and Z80DBG.PRL...", flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmp_dir = tempfile.mkdtemp(prefix="z80dbg_mod_")
    try:
        zdbg_asm_p = os.path.join(tmp_dir, "ZDBG1.ASM")
        zdbg_com_p = os.path.join(tmp_dir, "ZDBG1.COM")
        zmlt_asm_p = os.path.join(tmp_dir, "ZMLT1.ASM")
        zmlt_com_p = os.path.join(tmp_dir, "ZMLT1.COM")
        znote_txt_p = os.path.join(tmp_dir, "ZNOTE.TXT")
        cfg_p = os.path.join(tmp_dir, "PLUGIN.CFG")

        with open(zdbg_asm_p, "wb") as f:
            f.write(ZDBG_MINI_ASM.replace("\n", "\r\n").encode("ascii"))
        with open(zmlt_asm_p, "wb") as f:
            f.write(ZMLT_MINI_ASM.replace("\n", "\r\n").encode("ascii"))
        with open(znote_txt_p, "wb") as f:
            f.write(b"NOT A COM FILE\r\n")

        for src_p, out_p in ((zdbg_asm_p, zdbg_com_p),
                             (zmlt_asm_p, zmlt_com_p)):
            res = subprocess.run(
                [z80asm_bin, "-b", f"-o={out_p}", src_p],
                capture_output=True, text=True,
            )
            if res.returncode != 0:
                print(f"[-] Step 1: Failed assembling {src_p}. "
                      f"Buffer: {repr(res.stderr)}", flush=True)
                return False

        cfg_lines = [
            b"SLOT0=Z80DBG.PRL,DYNAMIC\r\n",
            b"SLOT1=\r\n",
            b"SLOT2=\r\n",
            b"SLOT3=\r\n",
            b"SLOT4=\r\n",
            b"SLOT5=\r\n",
            b"SLOT6=\r\n",
            b"SLOT7=\r\n",
        ]
        cfg_data = b"".join(cfg_lines)
        if len(cfg_data) < 128:
            cfg_data += b"\x1a" * (128 - len(cfg_data))
        with open(cfg_p, "wb") as f:
            f.write(cfg_data)

        # Remove OUT.COM so (Untitled) startup triggers OPEN TARGET .COM modal
        subprocess.run(
            [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:OUT.COM"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

        inject_list = [
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL"), "Z80DBG.PRL"),
            (cfg_p, "PLUGIN.CFG"),
            (zdbg_com_p, "ZDBG1.COM"),
            (zmlt_com_p, "ZMLT1.COM"),
            (znote_txt_p, "ZNOTE.TXT"),
        ]
        for lp, cname in inject_list:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, lp, cname):
                print(f"[-] Step 1: cpmcp failed for {cname}.", flush=True)
                return False
        print("[+] Step 1: Disk image ready without OUT.COM.", flush=True)

        print("[*] Step 2: Booting RomWBW CP/M and entering SE.COM "
              "(Untitled)...", flush=True)
        master, slave = os.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = subprocess.Popen(
            [emu_bin, "-b", "-r", rom_bin, "-1", "-S", img_file],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)

        try:
            out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 2: Boot prompt missing. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c\r")
            if b"B>" not in read_until(master, b"B>", timeout=20.0):
                print("[-] Step 2: B> prompt missing.", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)

            os.write(master, b"SE\r")
            out = read_until(master, b"Plugin System", timeout=25.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.5)
            if b"Plugin System" not in strip_ansi(out):
                print(f"[-] Step 2: SE splash missing. "
                      f"Buffer: {repr(strip_ansi(out)[-300:])}", flush=True)
                return False
            os.write(master, b"e")
            out = read_until(master, b"Editor keys", timeout=15.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.5)
            if b"Editor keys" not in strip_ansi(out):
                print(f"[-] Step 2: Failed entering (Untitled) editor. "
                      f"Buffer: {repr(strip_ansi(out)[-300:])}", flush=True)
                return False
            print("[+] Step 2: Entered SE.COM (Untitled) cleanly.",
                  flush=True)

            print("[*] Step 3: Testing startup 'Select .COM file to debug' "
                  "browser (*.COM filter, File Not Found, ESC cancel)...",
                  flush=True)
            os.write(master, b"\x10")
            read_until(master, b"Z80DBG", timeout=12.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            os.write(master, b"\r")
            out = read_until(master, b"Enter filename to open:", timeout=15.0)
            out += drain_pty(master, idle_s=0.35, max_s=1.5)
            plain_m = strip_ansi(out)
            if (b"Select .COM file to debug" not in plain_m
                    or b"[*.COM]" not in plain_m
                    or b"SE.COM" not in plain_m
                    or b"ZNOTE.TXT" in plain_m
                    or b"PLUGIN.CFG" in plain_m):
                print(f"[-] Step 3: Startup browser title or *.COM filter "
                      f"mismatch. Buffer: {repr(plain_m[-600:])}", flush=True)
                return False

            # If multi-page, PgDn to Page 2 and confirm ZDBG1.COM/ZMLT1.COM
            if b"Page 1/2" in plain_m:
                os.write(master, b"\x1b[6~")
                out_p2 = read_until(master, b"Enter filename to open:",
                                    timeout=10.0)
                out_p2 += drain_pty(master, idle_s=0.3, max_s=1.2)
                plain_p2 = strip_ansi(out_p2)
                if (b"ZDBG1.COM" not in plain_p2
                        or b"ZMLT1.COM" not in plain_p2
                        or b"ZNOTE.TXT" in plain_p2):
                    print(f"[-] Step 3: Page 2 *.COM listing mismatch. "
                          f"Buffer: {repr(plain_p2[-600:])}", flush=True)
                    return False

            # Type missing filename (appended to prefilled C0:)
            os.write(master, b"NOFILE.COM\r")
            out = read_until(master, b"File Not Found", timeout=10.0)
            out += drain_pty(master, idle_s=0.25, max_s=1.0)
            if b"File Not Found" not in strip_ansi(out):
                print(f"[-] Step 3: Missing File Not Found alert. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False

            # Dismiss alert -> must return to 'Select .COM file to debug'
            os.write(master, b"\r")
            out = read_until(master, b"Select .COM file to debug",
                             timeout=10.0)
            out += drain_pty(master, idle_s=0.25, max_s=1.0)
            plain = strip_ansi(out)
            if b"Select .COM file to debug" not in plain:
                print(f"[-] Step 3: Did not return to debug browser screen. "
                      f"Buffer: {repr(plain[-400:])}", flush=True)
                return False

            # ESC cancels cleanly back to SE.COM
            os.write(master, b"\x1b")
            out = read_until(master, b"Editor keys", timeout=12.0)
            out += drain_pty(master, idle_s=0.35, max_s=1.2)
            if b"Editor keys" not in strip_ansi(out):
                print(f"[-] Step 3: ESC did not return cleanly to SE.COM. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False
            print("[+] Step 3: Startup browser, *.COM filter, File Not Found,"
                  " and ESC cancel verified.", flush=True)

            print("[*] Step 4: Loading 'ZMLT1' (bare stem on prefilled C0:) "
                  "via startup debug browser...", flush=True)
            os.write(master, b"\x10")
            read_until(master, b"Z80DBG", timeout=12.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            os.write(master, b"\r")
            out = read_until(master, b"Enter filename to open:", timeout=15.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            os.write(master, b"ZMLT1\r")
            out = read_until(master, b"C0:ZMLT1.COM", timeout=15.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.5)
            plain = strip_ansi(out)
            if (b"Z80DBG: C0:ZMLT1.COM [PAUSED]" not in plain
                    or b"[L]d" not in plain):
                print(f"[-] Step 4: Failed loading C0:ZMLT1 via browser. "
                      f"Buffer: {repr(plain[-400:])}", flush=True)
                return False

            os.write(master, b"r")
            out = read_until(master, b"[EXITED: Ctrl+] Debug]", timeout=15.0)
            out += drain_pty(master, idle_s=0.35, max_s=1.2)
            if b"MLT_MODAL:0084" not in strip_ansi(out):
                print(f"[-] Step 4: C0:ZMLT1.COM execution mismatch. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False
            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=10.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            print("[+] Step 4: Loaded and executed C0:ZMLT1.COM cleanly.",
                  flush=True)

            print("[*] Step 5: Testing [L] debug browser non-destructive error"
                  " and switching to 'ZDBG1.COM'...", flush=True)
            os.write(master, b"l")
            out_l = read_until(master, b"Enter filename to open:",
                               timeout=10.0)
            out_l += drain_pty(master, idle_s=0.25, max_s=1.0)
            plain_l = strip_ansi(out_l)
            if (b"Select .COM file to debug" not in plain_l
                    or b"[*.COM]" not in plain_l
                    or b"ZNOTE.TXT" in plain_l):
                print(f"[-] Step 5: [L] did not show filtered debug browser. "
                      f"Buffer: {repr(plain_l[-500:])}", flush=True)
                return False

            os.write(master, b"BADFILE\r")
            out = read_until(master, b"File Not Found", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            if b"File Not Found" not in strip_ansi(out):
                print(f"[-] Step 5: [L] File Not Found alert missing. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False

            # Dismiss alert -> ESC cancel -> verify C0:ZMLT1.COM preserved
            os.write(master, b"\r")
            read_until(master, b"Select .COM file to debug", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"\x1b")
            out = read_until(master, b"C0:ZMLT1.COM", timeout=10.0)
            out += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"C0:ZMLT1.COM" not in strip_ansi(out):
                print(f"[-] Step 5: Active session corrupted after bad [L]. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False

            # Press [L] and select 'ZDBG1.COM' (appended to prefilled C0:)
            os.write(master, b"l")
            read_until(master, b"Enter filename to open:", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"ZDBG1.COM\r")
            out = read_until(master, b"Target .COM loaded", timeout=15.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.5)
            plain = strip_ansi(out)
            if (b"Z80DBG: C0:ZDBG1.COM [PAUSED]" not in plain
                    or b"Target .COM loaded" not in plain):
                print(f"[-] Step 5: [L] failed switching to C0:ZDBG1.COM. "
                      f"Buffer: {repr(plain[-400:])}", flush=True)
                return False

            # Toggle Trace Ring and back via Tab, then Run to full Console
            os.write(master, b"\t")
            read_until(master, b"PC TRACE RING", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"\t")
            out_tab = read_until(master, b"REG POINTER MEMORY (16B)",
                                 timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            if b"REG POINTER MEMORY (16B)" not in strip_ansi(out_tab):
                print(f"[-] Step 5: Failed cycling back to Reg Memory. "
                      f"Buffer: {repr(strip_ansi(out_tab)[-300:])}",
                      flush=True)
                return False
            os.write(master, b"r")
            out_g = read_until(master, b"[EXITED: Ctrl+] Debug]",
                               timeout=15.0)
            out_g += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"ZDBG_MODAL_OK" not in strip_ansi(out_g):
                print(f"[-] Step 5: C0:ZDBG1.COM output missing. "
                      f"Buffer: {repr(strip_ansi(out_g)[-400:])}", flush=True)
                return False
            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=10.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            print("[+] Step 5: [L] debug browser error handling and target "
                  "switch verified.", flush=True)

            print("[*] Step 6: Testing [A] modal args ('ARG1 23'), "
                  "drive-prefixed switch 'C:ZMLT1.COM', and error...",
                  flush=True)
            os.write(master, b"a")
            read_until(master, b"TARGET .COM & CMDLINE ARGS", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"ARG1 23\r")
            read_until(master, b"C0:ZDBG1.COM", timeout=12.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"m")
            read_until(master, b"MEMORY DUMP ADDRESS", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"0080\r")
            out_m = read_until(master, b"ARG1 23", timeout=12.0)
            out_m += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"ARG1 23" not in strip_ansi(out_m):
                print(f"[-] Step 6: Virtual 0080H missing 'ARG1 23'. "
                      f"Buffer: {repr(strip_ansi(out_m)[-400:])}", flush=True)
                return False

            os.write(master, b"a")
            read_until(master, b"TARGET .COM & CMDLINE ARGS", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            # Clear pre-filled 'ARG1 23' (7 chars) and enter 'C:ZMLT1.COM'
            os.write(master, b"\x08" * 8 + b"C:ZMLT1.COM\r")
            out_a = read_until(master, b"Target .COM loaded", timeout=15.0)
            out_a += drain_pty(master, idle_s=0.4, max_s=1.5)
            plain_a = strip_ansi(out_a)
            if (b"Z80DBG: C:ZMLT1.COM [PAUSED]" not in plain_a
                    or b"Target .COM loaded" not in plain_a):
                print(f"[-] Step 6: [A] failed switching to C:ZMLT1.COM. "
                      f"Buffer: {repr(plain_a[-400:])}", flush=True)
                return False

            # Test non-destructive failure in [A]
            os.write(master, b"a")
            read_until(master, b"TARGET .COM & CMDLINE ARGS", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"C:MISSING.COM\r")
            out_e = read_until(master, b"Cannot open target .COM file",
                               timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            if b"Cannot open target .COM file" not in strip_ansi(out_e):
                print(f"[-] Step 6: [A] missing error notice. "
                      f"Buffer: {repr(strip_ansi(out_e)[-400:])}", flush=True)
                return False
            os.write(master, b"\r")
            out_r = read_until(master, b"C:ZMLT1.COM", timeout=10.0)
            out_r += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"C:ZMLT1.COM" not in strip_ansi(out_r):
                print(f"[-] Step 6: [A] corrupted C:ZMLT1.COM after miss. "
                      f"Buffer: {repr(strip_ansi(out_r)[-400:])}", flush=True)
                return False

            # Quit Z80DBG -> Quit SE.COM
            os.write(master, b"q")
            read_until(master, b"Editor keys", timeout=12.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"\x11")
            out_q = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in strip_ansi(out_q):
                print(f"[-] Step 6: Failed returning to C>. "
                      f"Buffer: {repr(out_q[-300:])}", flush=True)
                return False
            print("[+] Step 6: [A] drive-prefixed target switch and "
                  "non-destructive error verified.", flush=True)

            elapsed = time.time() - t0
            print(f"[+] All Z80DBG.PRL Target Modal tests PASSED in "
                  f"{elapsed:.2f}s!", flush=True)
            return True
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                os.close(master)
            except OSError:
                pass
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
