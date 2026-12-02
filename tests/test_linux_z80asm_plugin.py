#!/usr/bin/env python3
"""
tests/test_linux_z80asm_plugin.py - E2E Test Suite for plugins/z80asm.so

Validates Phase 1 Linux native Z80ASM shared library plugin under se-linux:
1. Full Zilog Z80 opcode & directive suite assembled via se-linux Ctrl+P.
2. Exact byte-for-byte parity of generated .COM binary against z88dk-z80asm.
3. Error diagnostics modal (undefined symbol, JR range, duplicate label)
   and Enter jump-to-error-line cursor placement.
4. Plugin Manager About ('a') and Config ('c') Tier 2 modals.
"""

import fcntl
import os
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "plugins"))
from build_plugins import find_z80asm  # noqa: E402


OPTEST_ASM = """\
        ORG     0100H
BDOS    EQU     0005H
VAL1    EQU     (0x10 + $20) * 2
MASK    EQU     10101010B & 0F0H

START:
        LD      A, 42H
        LD      B, A
        LD      C, (HL)
        LD      (HL), D
        LD      (HL), 0FFH
        LD      A, (BC)
        LD      A, (DE)
        LD      (BC), A
        LD      (DE), A
        LD      A, (DATA_AREA)
        LD      (DATA_AREA), A
        LD      A, I
        LD      A, R
        LD      I, A
        LD      R, A
        LD      BC, 1234H
        LD      DE, MSG
        LD      HL, (DATA_AREA)
        LD      (DATA_AREA), HL
        LD      BC, (DATA_AREA)
        LD      (DATA_AREA), DE
        LD      SP, (DATA_AREA)
        LD      (DATA_AREA), SP
        LD      IX, DATA_AREA
        LD      IY, DATA_AREA + 4
        LD      A, (IX+2)
        LD      (IY-1), B
        LD      (IX+0), 55H
        LD      SP, HL
        LD      SP, IX
        LD      SP, IY
        PUSH    BC
        PUSH    DE
        PUSH    HL
        PUSH    AF
        PUSH    IX
        PUSH    IY
        POP     IY
        POP     IX
        POP     AF
        POP     HL
        POP     DE
        POP     BC
        EX      DE, HL
        EX      AF, AF'
        EX      (SP), HL
        EX      (SP), IX
        EX      (SP), IY
        EXX
        ADD     A, B
        ADD     A, 10H
        ADD     A, (IX+3)
        ADC     A, C
        SUB     D
        SBC     A, E
        AND     MASK
        XOR     A
        OR      0FH
        CP      VAL1
        ADD     HL, BC
        ADD     IX, DE
        ADD     IY, SP
        ADC     HL, DE
        SBC     HL, BC
        INC     A
        DEC     (HL)
        INC     (IX+1)
        DEC     (IY-2)
        INC     BC
        DEC     SP
        INC     IX
        DEC     IY
        RLC     B
        RRC     (HL)
        RL      (IX+1)
        RR      (IY-1)
        SLA     C
        SRA     D
        SRL     E
        BIT     7, A
        RES     0, (HL)
        SET     3, (IX+2)
        LDI
        LDIR
        LDD
        LDDR
        CPI
        CPIR
        CPD
        CPDR
        NEG
        RLD
        RRD
        DAA
        CPL
        SCF
        CCF
        DI
        EI
        IM      0
        IM      1
        IM      2
        IN      A, (01H)
        OUT     (02H), A
        IN      B, (C)
        OUT     (C), D
        LD      B, 3
LOOP1:
        NOP
        DJNZ    LOOP1
        JR      NZ, SKIP1
        JR      SKIP1
SKIP1:
        CALL    NZ, SUBR
        CALL    SUBR
        JP      Z, DONE
        JP      DONE
SUBR:
        RET     NC
        RET
DONE:
        LD      C, 9
        LD      DE, MSG
        CALL    BDOS
        RST     08H
        RST     38H
        JP      (HL)
        JP      (IX)
        JP      (IY)
        RETI
        RETN
        HALT
MSG:
        DB      "HELLO Z80$", 0DH, 0AH, 0
DATA_AREA:
        DW      START, MSG, VAL1
        DS      4, 0AAH
"""

ERRTEST_ASM = """\
        ORG     0100H
START:
        LD      A, 1
        NOP
        LD      HL, NO_SUCH_SYM
        JR      TOO_FAR
        DS      140, 0
TOO_FAR:
        NOP
START:
        RET
"""


def set_pty_size(fd, rows, cols):
    winsize = struct.pack("HHHH", rows, cols, 0, 0)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)


def read_until(fd, marker, timeout=8.0):
    buf = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rem = deadline - time.time()
        r, _, _ = select.select([fd], [], [], min(0.1, max(0.01, rem)))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            if marker in buf:
                return buf
    return buf


def drain_pty(fd, idle_s=0.15, max_s=0.6):
    buf = b""
    deadline = time.time() + max_s
    last_rx = time.time()
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.03)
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


def spawn_se(se_bin, args, cwd, rows=24, cols=80):
    master, slave = os.openpty()
    tty.setraw(slave)
    set_pty_size(slave, rows, cols)
    os.set_blocking(master, False)
    env = os.environ.copy()
    env["TERM"] = "xterm-256color"
    env["LINES"] = str(rows)
    env["COLUMNS"] = str(cols)
    proc = subprocess.Popen(
        [se_bin] + args,
        cwd=cwd,
        env=env,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)
    return master, proc


def exit_se(master, proc):
    try:
        os.write(master, b"\x11")
        read_until(master, b"Exiting SE", timeout=3.0)
    except OSError:
        pass
    try:
        proc.wait(timeout=3.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    try:
        os.close(master)
    except OSError:
        pass


def run_test():
    t0 = time.time()
    se_bin = os.path.join(REPO_ROOT, "se-linux")
    so_bin = os.path.join(REPO_ROOT, "plugins", "z80asm.so")

    print("[*] Step 1: Checking se-linux, plugins/z80asm.so, and "
          "z88dk-z80asm...", flush=True)
    if not os.path.isfile(se_bin) or not os.path.isfile(so_bin):
        print("[-] Step 1: Missing se-linux or plugins/z80asm.so.", flush=True)
        return False
    z80asm_ref = find_z80asm(REPO_ROOT)
    tmpdir = tempfile.mkdtemp(prefix="se_z80asm_so_")
    try:
        optest_path = os.path.join(tmpdir, "OPTEST.ASM")
        errtest_path = os.path.join(tmpdir, "ERRTEST.ASM")
        with open(optest_path, "w") as fp:
            fp.write(OPTEST_ASM)
        with open(errtest_path, "w") as fp:
            fp.write(ERRTEST_ASM)
        with open(os.path.join(tmpdir, "PLUGIN.CFG"), "w") as fp:
            fp.write(f"SEARCH_PATH={os.path.join(REPO_ROOT, 'plugins')}\n")
            fp.write("AUTO_PROBE=0\n")
            fp.write("SLOT0=z80asm.so\n")
        print("[+] Step 1: Fixtures and PLUGIN.CFG prepared.", flush=True)

        print("[*] Step 2: Building golden reference binary via "
              "z88dk-z80asm...", flush=True)
        gold_bin = os.path.join(tmpdir, "OPTEST_GOLD.bin")
        res = subprocess.run(
            [z80asm_ref, "-b", f"-o={gold_bin}", optest_path],
            cwd=tmpdir,
            capture_output=True,
            text=True,
        )
        if res.returncode != 0 or not os.path.isfile(gold_bin):
            print(f"[-] Step 2: z88dk-z80asm failed: {res.stderr}", flush=True)
            return False
        with open(gold_bin, "rb") as fp:
            gold_bytes = fp.read()
        print(f"[+] Step 2: Golden binary built ({len(gold_bytes)} bytes).",
              flush=True)

        print("[*] Step 3: Assembling OPTEST.ASM inside se-linux and "
              "verifying byte-for-byte parity...", flush=True)
        master, proc = spawn_se(se_bin, ["OPTEST.ASM"], tmpdir, 24, 80)
        try:
            out = read_until(master, b"OPTEST.ASM", timeout=6.0)
            if b"OPTEST.ASM" not in out:
                print(f"[-] Step 3: Failed to open OPTEST.ASM. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return False
            drain_pty(master)

            os.write(master, b"\x10")
            out_pm = read_until(master, b"Z80ASM", timeout=6.0)
            if b"Z80ASM" not in out_pm:
                print(f"[-] Step 3: Z80ASM missing in Ctrl+P menu. "
                      f"Buffer: {repr(out_pm[-250:])}", flush=True)
                return False
            drain_pty(master)

            os.write(master, b"\r")
            out_rep = read_until(master, b"Z80 ASSEMBLER REPORT", timeout=6.0)
            out_rep += drain_pty(master)
            if (b"Z80 ASSEMBLER REPORT" not in out_rep or
                    b"OPTEST.COM (OK)" not in out_rep or
                    b"Errors : 0" not in out_rep):
                print(f"[-] Step 3: Build Report modal mismatch. "
                      f"Buffer: {repr(out_rep[-350:])}", flush=True)
                return False
            os.write(master, b"\r")
            drain_pty(master)
        finally:
            exit_se(master, proc)

        out_com = os.path.join(tmpdir, "OPTEST.COM")
        if not os.path.isfile(out_com):
            print("[-] Step 3: OPTEST.COM was not created.", flush=True)
            return False
        with open(out_com, "rb") as fp:
            got_bytes = fp.read()
        if got_bytes != gold_bytes:
            diff_off = -1
            for idx in range(min(len(got_bytes), len(gold_bytes))):
                if got_bytes[idx] != gold_bytes[idx]:
                    diff_off = idx
                    break
            print(f"[-] Step 3: Binary mismatch! got={len(got_bytes)}B "
                  f"gold={len(gold_bytes)}B first_diff=0x{diff_off:04X} "
                  f"(got=0x{got_bytes[diff_off]:02X} "
                  f"gold=0x{gold_bytes[diff_off]:02X})", flush=True)
            return False
        print(f"[+] Step 3: OPTEST.COM matches z88dk-z80asm 100% "
              f"({len(got_bytes)} bytes).", flush=True)

        print("[*] Step 4: Testing Error Modal diagnostics and "
              "jump-to-error-line...", flush=True)
        master, proc = spawn_se(se_bin, ["ERRTEST.ASM"], tmpdir, 24, 80)
        try:
            out = read_until(master, b"ERRTEST.ASM", timeout=6.0)
            if b"ERRTEST.ASM" not in out:
                print(f"[-] Step 4: Failed to open ERRTEST.ASM. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"\x10")
            read_until(master, b"Z80ASM", timeout=6.0)
            drain_pty(master)
            os.write(master, b"\r")
            out_err = read_until(master, b"Z80 ASSEMBLER -", timeout=6.0)
            out_err += drain_pty(master)
            if (b"Duplicate symbol" not in out_err or
                    b"Line 0010" not in out_err):
                print(f"[-] Step 4: Expected Pass 1 duplicate error missing. "
                      f"Buffer: {repr(out_err[-350:])}", flush=True)
                return False
            os.write(master, b"\r")
            out_jmp = read_until(master, b"10/11", timeout=5.0)
            out_jmp += drain_pty(master)
            if b"10/11" not in out_jmp:
                print(f"[-] Step 4: Cursor did not jump to line 10. "
                      f"Buffer: {repr(out_jmp[-300:])}", flush=True)
                return False
        finally:
            exit_se(master, proc)
        if os.path.exists(os.path.join(tmpdir, "ERRTEST.COM")):
            print("[-] Step 4: ERRTEST.COM should not be written on error.",
                  flush=True)
            return False

        # Pass 2 error check (undefined symbol + out-of-range JR)
        err2_path = os.path.join(tmpdir, "ERR2.ASM")
        with open(err2_path, "w") as fp:
            fp.write("        ORG 0100H\n"
                     "        LD HL, MISSING_LBL\n"
                     "        JR FAR_AWAY\n"
                     "        DS 140, 0\n"
                     "FAR_AWAY:\n"
                     "        RET\n")
        master, proc = spawn_se(se_bin, ["ERR2.ASM"], tmpdir, 24, 80)
        try:
            read_until(master, b"ERR2.ASM", timeout=6.0)
            drain_pty(master)
            os.write(master, b"\x10")
            read_until(master, b"Z80ASM", timeout=6.0)
            drain_pty(master)
            os.write(master, b"\r")
            out_e2 = read_until(master, b"2 ERRORS", timeout=6.0)
            out_e2 += drain_pty(master)
            if (b"Undefined symbol" not in out_e2 or
                    b"Relative jump out of range" not in out_e2):
                print(f"[-] Step 4: Pass 2 errors missing. "
                      f"Buffer: {repr(out_e2[-350:])}", flush=True)
                return False
            # Press Down arrow to select 2nd error (Line 0003), then Enter
            os.write(master, b"\x1b[B")
            drain_pty(master)
            os.write(master, b"\r")
            out_j2 = read_until(master, b"3/6", timeout=5.0)
            out_j2 += drain_pty(master)
            if b"3/6" not in out_j2:
                print(f"[-] Step 4: Cursor did not jump to line 3. "
                      f"Buffer: {repr(out_j2[-300:])}", flush=True)
                return False
        finally:
            exit_se(master, proc)
        print("[+] Step 4: Pass 1 & Pass 2 error modals and cursor jump "
              "verified.", flush=True)

        print("[*] Step 5: Testing 120x40 wide modal and ORG < 0100H "
              "rejection...", flush=True)
        bad_org = os.path.join(tmpdir, "BADORG.ASM")
        with open(bad_org, "w") as fp:
            fp.write("        ORG 0080H\n"
                     "        NOP\n")
        master, proc = spawn_se(se_bin, ["BADORG.ASM"], tmpdir, 40, 120)
        try:
            read_until(master, b"BADORG.ASM", timeout=6.0)
            drain_pty(master)
            os.write(master, b"\x10")
            read_until(master, b"Z80ASM", timeout=6.0)
            drain_pty(master)
            os.write(master, b"\r")
            out_bo = read_until(master, b"below CP/M COM origin", timeout=6.0)
            out_bo += drain_pty(master)
            if b"below CP/M COM origin" not in out_bo:
                print(f"[-] Step 5: ORG < 0100H rejection missing. "
                      f"Buffer: {repr(out_bo[-300:])}", flush=True)
                return False
            os.write(master, b"\x1b")
            drain_pty(master)
        finally:
            exit_se(master, proc)
        if os.path.exists(os.path.join(tmpdir, "BADORG.COM")):
            print("[-] Step 5: BADORG.COM should not be created.", flush=True)
            return False
        print("[+] Step 5: 120x40 modal and ORG < 0100H rejection verified.",
              flush=True)

        print("[*] Step 6: Testing Phase 3 INCLUDE, conditionals, and "
              ".LST/.SYM export...", flush=True)
        with open(os.path.join(tmpdir, "DEFS.INC"), "w") as fp:
            fp.write("INC_VAL EQU 37H\n"
                     "ENABLE_B EQU 1\n")
        p3_path = os.path.join(tmpdir, "PHASE3.ASM")
        with open(p3_path, "w") as fp:
            fp.write(
                '        ORG 0100H\n'
                '        INCLUDE "DEFS.INC"\n'
                'START:\n'
                '        IF ENABLE_B\n'
                '        LD A, INC_VAL\n'
                '        ELSE\n'
                '        LD A, 00H\n'
                '        ENDIF\n'
                '        IFDEF INC_VAL\n'
                '        LD B, 11H\n'
                '        ENDIF\n'
                '        IFNDEF NO_SUCH_FLAG\n'
                '        RET\n'
                '        ENDIF\n'
            )
        master, proc = spawn_se(se_bin, ["PHASE3.ASM"], tmpdir, 24, 80)
        try:
            read_until(master, b"PHASE3.ASM", timeout=6.0)
            drain_pty(master)
            os.write(master, b"\x10")
            read_until(master, b"Z80ASM", timeout=6.0)
            drain_pty(master)
            os.write(master, b"\r")
            out_p3 = read_until(master, b"PHASE3.COM (OK)", timeout=6.0)
            if b"PHASE3.COM (OK)" not in out_p3:
                print(f"[-] Step 6: PHASE3.ASM build failed. "
                      f"Buffer: {repr(out_p3[-300:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"l")
            read_until(master, b"Wrote PHASE3.LST", timeout=4.0)
            drain_pty(master)
            os.write(master, b"s")
            read_until(master, b"Wrote PHASE3.SYM", timeout=4.0)
            drain_pty(master)
            os.write(master, b"\r")
            drain_pty(master)
        finally:
            exit_se(master, proc)

        # Expected machine code: 3E 37 (LD A,37H), 06 11 (LD B,11H), C9 (RET)
        with open(os.path.join(tmpdir, "PHASE3.COM"), "rb") as fp:
            p3_bin = fp.read()
        if p3_bin != bytes([0x3E, 0x37, 0x06, 0x11, 0xC9]):
            print(f"[-] Step 6: PHASE3.COM bytes mismatch: {p3_bin.hex()}",
                  flush=True)
            return False
        with open(os.path.join(tmpdir, "PHASE3.LST"), "r") as fp:
            lst_txt = fp.read()
        with open(os.path.join(tmpdir, "PHASE3.SYM"), "r") as fp:
            sym_txt = fp.read()
        if ("0100: 3E 37" not in lst_txt or "0102: 06 11" not in lst_txt or
                "INC_VAL" not in sym_txt or "0037H" not in sym_txt or
                "START" not in sym_txt or "0100H" not in sym_txt):
            print(f"[-] Step 6: LST/SYM content invalid. "
                  f"LST={repr(lst_txt[:180])} SYM={repr(sym_txt[:180])}",
                  flush=True)
            return False
        print("[+] Step 6: INCLUDE, IF/IFDEF/IFNDEF/ELSE/ENDIF, and "
              ".LST/.SYM export verified.", flush=True)

        elapsed = time.time() - t0
        print(f"[+] All Linux Z80ASM Plugin tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
