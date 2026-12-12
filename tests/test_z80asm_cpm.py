#!/usr/bin/env python3
"""
tests/test_z80asm_cpm.py - Automated RomWBW E2E Test for Z80ASM.PRL

Validates Phase 2 of Z80ASM.PRL (32K Far RAM, DYNAMIC) under SE.COM:
1. Opens HELLO.ASM in SE.COM and invokes DYNAMIC Z80ASM.PRL via Ctrl+P.
2. Verifies Tier 2 Build Report modal (HELLO.COM (OK), Errors : 0).
3. Exits SE.COM and executes the freshly assembled HELLO.COM directly
   under CP/M, verifying live console output ("HELLO FROM Z80ASM.PRL!").
4. Opens BAD.ASM, verifies Error Modal (Undefined symbol + JR range) and
   Down-arrow + Enter jump-to-error-line cursor placement.
5. Extracts HELLO.COM via cpmcp and verifies 100% byte-for-byte parity
   against z88dk-z80asm.
"""

import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "plugins"))
from build_plugins import find_z80asm  # noqa: E402


DEFS_INC = (
    "BDOS    EQU     0005H\r\n"
    "PRNSTR  EQU     9\r\n"
    "USE_OK  EQU     1\r\n"
)

HELLO_ASM = (
    "        ORG     0100H\r\n"
    "        INCLUDE \"DEFS.INC\"\r\n"
    "START:\r\n"
    "        LD      B, 3\r\n"
    "LOOP1:\r\n"
    "        NOP\r\n"
    "        DJNZ    LOOP1\r\n"
    "        LD      HL, MSG\r\n"
    "        PUSH    HL\r\n"
    "        POP     DE\r\n"
    "        IF      USE_OK\r\n"
    "        LD      A, 1\r\n"
    "        ELSE\r\n"
    "        LD      A, 0\r\n"
    "        ENDIF\r\n"
    "        IFDEF   PRNSTR\r\n"
    "        SET     2, A\r\n"
    "        ENDIF\r\n"
    "        IFNDEF  UNDEF_SYM\r\n"
    "        BIT     2, A\r\n"
    "        ENDIF\r\n"
    "        JR      Z, DONE\r\n"
    "        LD      C, PRNSTR\r\n"
    "        CALL    BDOS\r\n"
    "DONE:\r\n"
    "        RET\r\n"
    "MSG:\r\n"
    "        DB      \"HELLO FROM Z80ASM.PRL!\", 0DH, 0AH, \"$\"\r\n"
    "TABLE:\r\n"
    "        DW      START, MSG\r\n"
    "        DS      4, 55H\r\n"
)

HELLO_GOLD_ASM = (
    "        ORG     0100H\r\n"
    "BDOS    EQU     0005H\r\n"
    "PRNSTR  EQU     9\r\n"
    "START:\r\n"
    "        LD      B, 3\r\n"
    "LOOP1:\r\n"
    "        NOP\r\n"
    "        DJNZ    LOOP1\r\n"
    "        LD      HL, MSG\r\n"
    "        PUSH    HL\r\n"
    "        POP     DE\r\n"
    "        LD      A, 1\r\n"
    "        SET     2, A\r\n"
    "        BIT     2, A\r\n"
    "        JR      Z, DONE\r\n"
    "        LD      C, PRNSTR\r\n"
    "        CALL    BDOS\r\n"
    "DONE:\r\n"
    "        RET\r\n"
    "MSG:\r\n"
    "        DB      \"HELLO FROM Z80ASM.PRL!\", 0DH, 0AH, \"$\"\r\n"
    "TABLE:\r\n"
    "        DW      START, MSG\r\n"
    "        DS      4, 55H\r\n"
)

BAD_ASM = (
    "        ORG     0100H\r\n"
    "        LD      HL, NO_SUCH_SYM\r\n"
    "        JR      FAR_LBL\r\n"
    "        DS      140, 0\r\n"
    "FAR_LBL:\r\n"
    "        RET\r\n"
)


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
            for m in markers:
                if m in buf:
                    return buf
    return buf


def drain_pty(fd, idle_s=0.3, max_s=1.5):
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
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )
    z80asm_ref = find_z80asm(REPO_ROOT)

    print("[*] Step 1: Preparing workspace disk image, fixtures, and "
          "golden binary...", flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmpdir = tempfile.mkdtemp(prefix="se_z80asm_cpm_")
    try:
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        cfg_data = b"SLOT0=Z80ASM.PRL,DYNAMIC\r\n"
        cfg_data += b"\x1a" * (256 - len(cfg_data))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_data)

        defs_path = os.path.join(tmpdir, "DEFS.INC")
        with open(defs_path, "wb") as fp:
            fp.write(DEFS_INC.encode("ascii"))

        hello_path = os.path.join(tmpdir, "HELLO.ASM")
        with open(hello_path, "wb") as fp:
            fp.write(HELLO_ASM.encode("ascii"))

        gold_asm_path = os.path.join(tmpdir, "HELLO_G.ASM")
        with open(gold_asm_path, "wb") as fp:
            fp.write(HELLO_GOLD_ASM.encode("ascii"))

        bad_path = os.path.join(tmpdir, "BAD.ASM")
        with open(bad_path, "wb") as fp:
            fp.write(BAD_ASM.encode("ascii"))

        gold_bin = os.path.join(tmpdir, "HELLO_GOLD.bin")
        res = subprocess.run(
            [z80asm_ref, "-b", f"-o={gold_bin}", gold_asm_path],
            cwd=tmpdir,
            capture_output=True,
            text=True,
        )
        if res.returncode != 0 or not os.path.isfile(gold_bin):
            print(f"[-] Step 1: z88dk-z80asm failed: {res.stderr}", flush=True)
            return False
        with open(gold_bin, "rb") as fp:
            gold_bytes = fp.read()

        # Remove stale HELLO.COM / HELLO.SYM / BAD.COM before injecting
        for stale in ("HELLO.COM", "HELLO.SYM", "BAD.COM"):
            subprocess.run(
                [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{stale}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        files = [
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"), "Z80ASM.PRL"),
            (cfg_path, "PLUGIN.CFG"),
            (defs_path, "DEFS.INC"),
            (hello_path, "HELLO.ASM"),
            (bad_path, "BAD.ASM"),
        ]
        for src, dst in files:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, src, dst):
                print(f"[-] Step 1: Failed injecting {dst}.", flush=True)
                return False
        print(f"[+] Step 1: Disk image ready (golden={len(gold_bytes)} B).",
              flush=True)

        print("[*] Step 2: Booting RomWBW emulator and opening HELLO.ASM "
              "in SE.COM...", flush=True)
        master, slave = os.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = subprocess.Popen(
            [emu_bin, "-b", "-r", rom_bin, "-1", "-S", img_file],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            close_fds=True,
        )
        os.close(slave)
        try:
            out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 2: RomWBW boot prompt missing. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c\r")
            out = read_until(master, b"B>", timeout=20.0)
            if b"B>" not in out:
                print(f"[-] Step 2: CP/M prompt missing. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)

            os.write(master, b"SE HELLO.ASM\r")
            out_se = read_until(master, b"^K: Editor keys", timeout=25.0)
            if b"^K: Editor keys" not in out_se:
                print(f"[-] Step 2: SE.COM failed to open HELLO.ASM. "
                      f"Buffer: {repr(out_se[-300:])}", flush=True)
                return False
            drain_pty(master)
            print("[+] Step 2: SE.COM loaded HELLO.ASM on C:.", flush=True)

            print("[*] Step 3: Invoking DYNAMIC Z80ASM.PRL via Ctrl+P...",
                  flush=True)
            os.write(master, b"\x10")
            out_pm = read_until(master, b"Z80ASM", timeout=12.0)
            if b"Z80ASM" not in out_pm:
                print(f"[-] Step 3: Z80ASM missing in Ctrl+P menu. "
                      f"Buffer: {repr(out_pm[-300:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"\r")
            out_rep = read_until(master, b"Z80 ASSEMBLER REPORT", timeout=20.0)
            out_rep += drain_pty(master, idle_s=0.4, max_s=2.0)
            # Verify 50x7 Assembling Wait modal preceded Build Report
            wait_pos = out_rep.find(b"Z80 ASSEMBLER (Z80ASM)")
            rep_pos = out_rep.find(b"Z80 ASSEMBLER REPORT")
            if (wait_pos == -1 or rep_pos == -1 or wait_pos >= rep_pos or
                    b"\x1b[8;16H" not in out_rep or
                    b"Assembling HELLO.ASM -> HELLO.COM" not in out_rep or
                    b"Pass 1: Collecting symbols..." not in out_rep or
                    b"Pass 2: Generating binary..." not in out_rep or
                    b"Please wait..." not in out_rep):
                print(f"[-] Step 3: Assembling Wait modal missing/misordered. "
                      f"Buffer: {repr(out_rep[:400])}", flush=True)
                return False
            if (b"Z80 ASSEMBLER REPORT" not in out_rep or
                    b"HELLO.COM (OK)" not in out_rep or
                    b"Errors : 0" not in out_rep):
                print(f"[-] Step 3: Build Report modal mismatch. "
                      f"Buffer: {repr(out_rep[-350:])}", flush=True)
                return False
            os.write(master, b"s")
            out_sym = read_until(master, b"Wrote .SYM", timeout=10.0)
            if b"Wrote .SYM" not in out_sym:
                print(f"[-] Step 3: .SYM export failed. "
                      f"Buffer: {repr(out_sym[-250:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"\r")
            read_until(master, b"C:HELLO.ASM", timeout=12.0)
            drain_pty(master, idle_s=0.4, max_s=2.0)
            os.write(master, b"\x11")
            out_ex = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in out_ex:
                print(f"[-] Step 3: Failed exiting SE.COM to C>. "
                      f"Buffer: {repr(out_ex[-250:])}", flush=True)
                return False
            print("[+] Step 3: Z80ASM.PRL built HELLO.COM cleanly.",
                  flush=True)

            print("[*] Step 4: Executing freshly assembled HELLO.COM under "
                  "CP/M...", flush=True)
            drain_pty(master)
            os.write(master, b"HELLO\r")
            out_run = read_until(master, b"C>", timeout=10.0)
            if b"HELLO FROM Z80ASM.PRL!" not in out_run:
                print(f"[-] Step 4: HELLO.COM output mismatch. "
                      f"Buffer: {repr(out_run[-300:])}", flush=True)
                return False
            print("[+] Step 4: HELLO.COM executed on CP/M and printed "
                  "'HELLO FROM Z80ASM.PRL!'.", flush=True)

            print("[*] Step 5: Testing Error Modal and jump-to-error-line "
                  "with BAD.ASM...", flush=True)
            drain_pty(master)
            os.write(master, b"SE BAD.ASM\r")
            out_b = read_until(master, b"^K: Editor keys", timeout=25.0)
            if b"^K: Editor keys" not in out_b:
                print(f"[-] Step 5: SE.COM failed to open BAD.ASM. "
                      f"Buffer: {repr(out_b[-300:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"\x10")
            read_until(master, b"Z80ASM", timeout=12.0)
            drain_pty(master)
            os.write(master, b"\r")
            out_er = read_until(master, b"2 ERROR(S)", timeout=15.0)
            out_er += drain_pty(master, idle_s=0.4, max_s=2.0)
            if (b"Undefined symbol" not in out_er or
                    b"Relative jump out of range" not in out_er):
                print(f"[-] Step 5: Expected errors missing. "
                      f"Buffer: {repr(out_er[-350:])}", flush=True)
                return False
            # Down arrow -> select Line 3 error, Enter -> jump to line 3
            os.write(master, b"\x1b[B")
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"\r")
            out_jp = read_until(master, b"3/6", timeout=10.0)
            if b"3/6" not in out_jp:
                print(f"[-] Step 5: Cursor did not jump to line 3. "
                      f"Buffer: {repr(out_jp[-300:])}", flush=True)
                return False
            os.write(master, b"\x11")
            read_until(master, b"C>", timeout=10.0)
            print("[+] Step 5: Error Modal and cursor jump to line 3 "
                  "verified.", flush=True)
        finally:
            try:
                proc.kill()
                proc.wait(timeout=3.0)
            except OSError:
                pass
            try:
                os.close(master)
            except OSError:
                pass

        print("[*] Step 6: Extracting HELLO.COM via cpmcp and verifying "
              "byte-for-byte parity...", flush=True)
        ext_com = os.path.join(tmpdir, "HELLO_EXT.COM")
        res = subprocess.run(
            [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, "0:HELLO.COM", ext_com],
            capture_output=True,
        )
        if res.returncode != 0 or not os.path.isfile(ext_com):
            print("[-] Step 6: Failed extracting HELLO.COM via cpmcp.",
                  flush=True)
            return False
        with open(ext_com, "rb") as fp:
            got_bytes = fp.read()
        if got_bytes[:len(gold_bytes)] != gold_bytes:
            diff_off = -1
            for i in range(min(len(got_bytes), len(gold_bytes))):
                if got_bytes[i] != gold_bytes[i]:
                    diff_off = i
                    break
            print(f"[-] Step 6: Binary mismatch at 0x{diff_off:04X}: "
                  f"got=0x{got_bytes[diff_off]:02X} "
                  f"gold=0x{gold_bytes[diff_off]:02X}", flush=True)
            return False
        ext_sym = os.path.join(tmpdir, "HELLO_EXT.SYM")
        res_s = subprocess.run(
            [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, "0:HELLO.SYM", ext_sym],
            capture_output=True,
        )
        if res_s.returncode != 0 or not os.path.isfile(ext_sym):
            print("[-] Step 6: Failed extracting HELLO.SYM via cpmcp.",
                  flush=True)
            return False
        with open(ext_sym, "rb") as fp:
            sym_data = fp.read().split(b"\x1a")[0].decode("ascii", "ignore")
        if ("BDOS" not in sym_data or "0005H" not in sym_data or
                "START" not in sym_data or "0100H" not in sym_data):
            print(f"[-] Step 6: HELLO.SYM content invalid: "
                  f"{repr(sym_data[:200])}", flush=True)
            return False
        print(f"[+] Step 6: HELLO.COM matches z88dk-z80asm 100% "
              f"({len(gold_bytes)}B) and HELLO.SYM verified.", flush=True)

        elapsed = time.time() - t0
        print(f"[+] All CP/M Z80ASM.PRL tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
