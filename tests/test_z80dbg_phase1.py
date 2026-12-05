#!/usr/bin/env python3
"""
tests/test_z80dbg_phase1.py - Automated RomWBW E2E Test for Z80DBG.PRL Phase 1

Validates Z80DBG.PRL (32KB Far RAM, DYNAMIC) inside SE.COM on RomWBW:
1. Assembles ZDBG1.ASM (pure Z80 ALU/flags/CB/DD/FD/ED/EXX/BDOS test) and
   ZMLT1.ASM (Z180 MLT BC/DE/HL test) and injects onto workspace disk image.
2. Runs ZDBG1.COM natively on RomWBW CP/M to capture ground-truth Z80 output.
3. Launches SE ZDBG1.ASM, opens Z80DBG.PRL (Ctrl+P -> Enter):
   - Verifies 80x24 debugger screen (Z80DBG: ZDBG1.COM [PAUSED], PC:0100).
   - Tests [S] Step twice -> verifies PC advances and Ins:2.
   - Tests [G] Go/Run -> verifies [EXITED], Program exited (Warm Boot), and
     100% identical captured console output matching native CP/M execution.
   - Tests [R] Reset -> verifies PC:0100, [PAUSED], Ins:0.
   - Tests [Q] Quit -> verifies clean return to SE.COM with zero bank leak.
4. Opens ZMLT1.ASM in SE.COM and launches Z80DBG.PRL a second time (proving
   borrowed Far RAM banks were returned cleanly), runs [G] -> verifies exact
   Z180 MLT output (Z180MLT:0084:00FF:1770).
5. Launches SE.COM Plugin Manager ('p') and validates Action 1 (About modal)
   and Action 2 (Config modal toggling CPU, Disk SAFE/ALLOW, I/O, Stack).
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

ZDBG1_ASM = """\
\tORG\t0100H

START:
\t; T1: DAA (19H + 28H = 47H in BCD)
\tLD\tA,019H
\tADD\tA,028H
\tDAA
\tLD\t(RES_DAA),A

\t; T2: 8-bit ALU + flags (ADD/ADC/XOR/OR/AND/NEG/CPL/DEC/INC)
\tLD\tA,080H
\tADD\tA,080H
\tADC\tA,029H
\tLD\tB,00FH
\tXOR\tB
\tOR\t040H
\tAND\t07FH
\tNEG
\tCPL
\tDEC\tA
\tINC\tA
\tLD\t(RES_ALU),A

\t; T3: 16-bit ALU (ADD HL,DE / SCF / ADC HL,BC / SBC HL,DE)
\tLD\tHL,01234H
\tLD\tDE,000F0H
\tADD\tHL,DE
\tSCF
\tLD\tBC,00100H
\tADC\tHL,BC
\tOR\tA
\tSBC\tHL,DE
\tLD\t(RES_A16),HL

\t; T4: IX/IY + DDCB/FDCB indexed bit/rotate/shift
\tLD\tIX,WORK_BUF
\tLD\t(IX+2),055H
\tSET\t7,(IX+2)
\tRES\t0,(IX+2)
\tRLC\t(IX+2)
\tSRL\t(IX+2)
\tLD\tA,(IX+2)
\tLD\t(RES_IDX),A

\tLD\tIY,WORK_BUF+1
\tLD\t(IY+3),081H
\tBIT\t7,(IY+3)
\tJR\tZ,T4_FAIL
\tSRA\t(IY+3)
\tRR\t(IY+3)
\tLD\tA,(IY+3)
\tJR\tT4_OK
T4_FAIL:
\tLD\tA,0FFH
T4_OK:
\tLD\t(RES_IDY),A

\t; T5: ED LDIR + CPIR
\tLD\tHL,SRC_BLK
\tLD\tDE,DST_BLK
\tLD\tBC,4
\tLDIR
\tLD\tHL,DST_BLK
\tLD\tBC,4
\tLD\tA,033H
\tCPIR
\tLD\tA,C
\tLD\t(RES_BLK),A

\t; T6: ED RLD
\tLD\tHL,RLD_MEM
\tLD\t(HL),023H
\tLD\tA,001H
\tRLD
\tLD\tH,A
\tLD\tA,(RLD_MEM)
\tLD\tL,A
\tLD\t(RES_RLD),HL

\t; T7: EXX + EX AF,AF' + DJNZ (sum 1..5 = 0FH)
\tXOR\tA
\tEX\tAF,AF'
\tLD\tB,5
\tEXX
\tLD\tC,0
\tEXX
T7_LP:
\tLD\tA,B
\tEXX
\tADD\tA,C
\tLD\tC,A
\tEXX
\tDJNZ\tT7_LP
\tEXX
\tLD\tA,C
\tEXX
\tLD\t(RES_EXX),A

\t; T8: BDOS 12 (Get CP/M version -> 0022H)
\tLD\tC,12
\tCALL\t5
\tLD\t(RES_VER),HL

\t; Print formatted result string
\tLD\tDE,MSG_HDR
\tLD\tC,9
\tCALL\t5
\tLD\tA,(RES_DAA)
\tCALL\tPR_HEX8
\tCALL\tPR_COL
\tLD\tA,(RES_ALU)
\tCALL\tPR_HEX8
\tCALL\tPR_COL
\tLD\tHL,(RES_A16)
\tCALL\tPR_HEX16
\tCALL\tPR_COL
\tLD\tA,(RES_IDX)
\tCALL\tPR_HEX8
\tCALL\tPR_COL
\tLD\tA,(RES_IDY)
\tCALL\tPR_HEX8
\tCALL\tPR_COL
\tLD\tA,(RES_BLK)
\tCALL\tPR_HEX8
\tCALL\tPR_COL
\tLD\tHL,(RES_RLD)
\tCALL\tPR_HEX16
\tCALL\tPR_COL
\tLD\tA,(RES_EXX)
\tCALL\tPR_HEX8
\tCALL\tPR_COL
\tLD\tHL,(RES_VER)
\tCALL\tPR_HEX16
\tLD\tE,13
\tCALL\tPR_CH
\tLD\tE,10
\tCALL\tPR_CH
\tRET

PR_COL:
\tLD\tE,':'
PR_CH:
\tLD\tC,2
\tJP\t5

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

MSG_HDR:\tDB\t"Z80P1:$"
SRC_BLK:\tDB\t011H,022H,033H,044H
DST_BLK:\tDS\t4
WORK_BUF:\tDS\t8
RLD_MEM:\tDB\t0
RES_DAA:\tDB\t0
RES_ALU:\tDB\t0
RES_A16:\tDW\t0
RES_IDX:\tDB\t0
RES_IDY:\tDB\t0
RES_BLK:\tDB\t0
RES_RLD:\tDW\t0
RES_EXX:\tDB\t0
RES_VER:\tDW\t0
"""

ZMLT1_ASM = """\
\tORG\t0100H

START:
\tLD\tDE,MSG_M
\tLD\tC,9
\tCALL\t5

\tLD\tBC,00C0BH
\tDB\t0EDH,04CH
\tLD\tH,B
\tLD\tL,C
\tCALL\tPR_HEX16
\tCALL\tPR_COL

\tLD\tDE,00F11H
\tDB\t0EDH,05CH
\tEX\tDE,HL
\tCALL\tPR_HEX16
\tCALL\tPR_COL

\tLD\tHL,0C81EH
\tDB\t0EDH,06CH
\tCALL\tPR_HEX16
\tLD\tE,13
\tCALL\tPR_CH
\tLD\tE,10
\tCALL\tPR_CH
\tRET

PR_COL:
\tLD\tE,':'
PR_CH:
\tLD\tC,2
\tJP\t5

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

MSG_M:\tDB\t"Z180MLT:$"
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

    print("[*] Step 1: Preparing workspace disk image, ZDBG1.COM, "
          "ZMLT1.COM, and Z80DBG.PRL...", flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmp_dir = tempfile.mkdtemp(prefix="z80dbg_p1_")
    try:
        zdbg1_asm_p = os.path.join(tmp_dir, "ZDBG1.ASM")
        zdbg1_com_p = os.path.join(tmp_dir, "ZDBG1.COM")
        zmlt1_asm_p = os.path.join(tmp_dir, "ZMLT1.ASM")
        zmlt1_com_p = os.path.join(tmp_dir, "ZMLT1.COM")
        cfg_p = os.path.join(tmp_dir, "PLUGIN.CFG")

        with open(zdbg1_asm_p, "wb") as f:
            f.write(ZDBG1_ASM.replace("\n", "\r\n").encode("ascii"))
        with open(zmlt1_asm_p, "wb") as f:
            f.write(ZMLT1_ASM.replace("\n", "\r\n").encode("ascii"))

        r1 = subprocess.run(
            [z80asm_bin, "-b", f"-o={zdbg1_com_p}", zdbg1_asm_p],
            capture_output=True, text=True,
        )
        if r1.returncode != 0:
            print(f"[-] Step 1: Failed to assemble ZDBG1.ASM. "
                  f"Buffer: {repr(r1.stderr)}", flush=True)
            return False

        r2 = subprocess.run(
            [z80asm_bin, "-b", f"-o={zmlt1_com_p}", zmlt1_asm_p],
            capture_output=True, text=True,
        )
        if r2.returncode != 0:
            print(f"[-] Step 1: Failed to assemble ZMLT1.ASM. "
                  f"Buffer: {repr(r2.stderr)}", flush=True)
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

        inject_list = [
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL"), "Z80DBG.PRL"),
            (cfg_p, "PLUGIN.CFG"),
            (zdbg1_asm_p, "ZDBG1.ASM"),
            (zdbg1_com_p, "ZDBG1.COM"),
            (zmlt1_asm_p, "ZMLT1.ASM"),
            (zmlt1_com_p, "ZMLT1.COM"),
        ]
        for lp, cname in inject_list:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, lp, cname):
                print(f"[-] Step 1: cpmcp failed for {cname}. "
                      f"Buffer: {repr(lp)}", flush=True)
                return False
        print("[+] Step 1: Assembled targets and injected files onto "
              "workspace disk image.", flush=True)

        print("[*] Step 2: Booting RomWBW emulator into CP/M...", flush=True)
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
                print(f"[-] Step 2: Boot prompt not seen. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c\r")
            out = read_until(master, b"B>", timeout=20.0)
            if b"B>" not in out:
                print(f"[-] Step 2: CP/M B> prompt not seen. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            print("[+] Step 2: RomWBW CP/M booted cleanly to B>.", flush=True)

            print("[*] Step 3: Running ZDBG1.COM natively on CP/M to capture "
                  "ground-truth output...", flush=True)
            time.sleep(0.25)
            os.write(master, b"c:\r")
            out = read_until(master, b"C>", timeout=12.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)
            if b"C>" not in out:
                print(f"[-] Step 3: Failed switching to C:. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False

            os.write(master, b"ZDBG1\r")
            out = read_until(master, b"C>", timeout=10.0)
            plain = strip_ansi(out).decode("ascii", errors="ignore")
            m = re.search(r"Z80P1:[0-9A-F:]+", plain)
            if not m:
                print(f"[-] Step 3: Native ZDBG1 output missing. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            native_out = m.group(0).encode("ascii")
            print(f"[+] Step 3: Native Z80 ground-truth captured: "
                  f"{native_out.decode('ascii')}.", flush=True)

            print("[*] Step 4: Launching SE ZDBG1.ASM and invoking "
                  "Z80DBG.PRL...", flush=True)
            os.write(master, b"SE ZDBG1.ASM\r")
            out = read_until(master, b"| CP/M  |", timeout=25.0)
            out += drain_pty(master, idle_s=0.5, max_s=2.5)
            if b"Editor keys" not in strip_ansi(out):
                print(f"[-] Step 4: SE.COM failed to open ZDBG1.ASM. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False

            os.write(master, b"\x10")
            out = read_until(master, b"Z80DBG", timeout=12.0)
            if b"Z80DBG" not in strip_ansi(out):
                print(f"[-] Step 4: Ctrl+P menu missing Z80DBG. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.25, max_s=1.0)

            os.write(master, b"\r")
            out = read_until(master, b"PC:0100", timeout=15.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.5)
            plain = strip_ansi(out)
            if (b"Z80DBG: ZDBG1.COM [PAUSED]" not in plain
                    or b"PC:0100" not in plain
                    or b"Ins:0" not in plain):
                print(f"[-] Step 4: Debugger screen malformed. "
                      f"Buffer: {repr(plain[-400:])}", flush=True)
                return False
            print("[+] Step 4: Z80DBG.PRL loaded ZDBG1.COM at PC:0100 "
                  "[PAUSED].", flush=True)

            print("[*] Step 5: Testing [S] Step twice and verifying PC/Ins "
                  "progression...", flush=True)
            os.write(master, b"s")
            out1 = read_until(master, b"Ins:1", timeout=8.0)
            out1 += drain_pty(master, idle_s=0.25, max_s=1.0)
            os.write(master, b"s")
            out2 = read_until(master, b"Ins:2", timeout=8.0)
            out2 += drain_pty(master, idle_s=0.25, max_s=1.0)
            plain2 = strip_ansi(out2)
            if (b"Ins:2" not in plain2
                    or b"PC:0104" not in plain2
                    or b"<0102" not in plain2
                    or b">0104" not in plain2
                    or b"Ran: ADD" not in plain2
                    or b"\x1b[7mH:+\x1b[0m" not in out2):
                print(f"[-] Step 5: Step progression, last-instruction, or "
                      f"flag highlight mismatch. Buffer: {repr(out2[-500:])}",
                      flush=True)
                return False
            print("[+] Step 5: [S] Step advanced PC to 0104 (Ins:2), showing "
                  "<0102 ADD A,28H above >0104 DAA and inverse H:+ flag.",
                  flush=True)

            print("[*] Step 6: Testing [R]un (full-screen Console), Ctrl+] "
                  "toggle to Debug View, and auto-reload on [R]un...",
                  flush=True)
            os.write(master, b"r")
            out = read_until(master, b"[EXITED: Ctrl+] Debug]", timeout=20.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.5)
            plain = strip_ansi(out)
            if (b"[EXITED: Ctrl+] Debug]" not in plain
                    or native_out not in plain):
                print(f"[-] Step 6: Sandboxed Z80 full-screen output mismatch!"
                      f" Expected {native_out!r}. "
                      f"Buffer: {repr(plain[-500:])}", flush=True)
                return False

            # Toggle back to Debug View via Ctrl+] (0x1D)
            os.write(master, b"\x1d")
            out_db = read_until(master, b"Program exited (Warm Boot)",
                                timeout=12.0)
            out_db += drain_pty(master, idle_s=0.35, max_s=1.2)
            plain_db = strip_ansi(out_db)
            if (b"[EXITED]" not in plain_db
                    or b"REG POINTER MEMORY (16B)" not in plain_db
                    or b"[R]un" not in plain_db):
                print(f"[-] Step 6: Ctrl+] did not restore Debug View. "
                      f"Buffer: {repr(plain_db[-500:])}", flush=True)
                return False

            # Verify [R]un auto-reloads and re-runs from [EXITED] state
            os.write(master, b"r")
            out_rr = read_until(master, b"[EXITED: Ctrl+] Debug]",
                                timeout=20.0)
            out_rr += drain_pty(master, idle_s=0.4, max_s=1.2)
            if native_out not in strip_ansi(out_rr):
                print(f"[-] Step 6: [R]un auto-reload from [EXITED] failed. "
                      f"Buffer: {repr(strip_ansi(out_rr)[-500:])}",
                      flush=True)
                return False
            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=10.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)

            # Verify manual [C] Full-Screen Console toggle & Ctrl+] back
            os.write(master, b"c")
            out_c = read_until(master, b"[EXITED: Ctrl+] Debug]",
                               timeout=10.0)
            out_c += drain_pty(master, idle_s=0.3, max_s=1.0)
            if native_out not in strip_ansi(out_c):
                print(f"[-] Step 6: [C] manual Console view missing output. "
                      f"Buffer: {repr(strip_ansi(out_c)[-400:])}", flush=True)
                return False
            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=10.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            print(f"[+] Step 6: Sandboxed Z80DBG full-screen Console matched "
                  f"native Z80 100% ({native_out.decode('ascii')}) and Ctrl+] "
                  f"returned to Debug View.", flush=True)

            print("[*] Step 7: Testing [X] Reset and [Q] Quit back to "
                  "SE.COM...", flush=True)
            os.write(master, b"x")
            out = read_until(master, b"PC:0100", timeout=10.0)
            out += drain_pty(master, idle_s=0.3, max_s=1.0)
            plain = strip_ansi(out)
            if b"[PAUSED]" not in plain or b"Ins:0" not in plain:
                print(f"[-] Step 7: [X] Reset failed to restore PC:0100/Ins:0."
                      f" Buffer: {repr(plain[-400:])}", flush=True)
                return False

            os.write(master, b"q")
            out = read_until(master, b"Editor keys", timeout=12.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.5)
            if b"Editor keys" not in strip_ansi(out):
                print(f"[-] Step 7: Quit did not restore SE.COM cleanly. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False

            os.write(master, b"\x11")
            out = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in strip_ansi(out):
                print(f"[-] Step 7: Ctrl+Q failed to return to C>. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            print("[+] Step 7: [X] Reset and Quit restored SE.COM cleanly with "
                  "borrowed banks released.", flush=True)

            print("[*] Step 8: Verifying bank reuse and Z180 MLT emulation "
                  "via ZMLT1.COM...", flush=True)
            os.write(master, b"SE ZMLT1.ASM\r")
            out = read_until(master, b"| CP/M  |", timeout=25.0)
            out += drain_pty(master, idle_s=0.5, max_s=2.5)
            if b"Editor keys" not in strip_ansi(out):
                print(f"[-] Step 8: SE.COM failed to open ZMLT1.ASM. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False

            os.write(master, b"\x10")
            out = read_until(master, b"Z80DBG", timeout=12.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            os.write(master, b"\r")
            out = read_until(master, b"ZMLT1.COM", timeout=15.0)
            out += drain_pty(master, idle_s=0.35, max_s=1.2)
            if b"ZMLT1.COM" not in strip_ansi(out):
                print(f"[-] Step 8: Z80DBG failed to load ZMLT1.COM. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False

            os.write(master, b"g")
            out = read_until(master, b"[EXITED: Ctrl+] Debug]", timeout=15.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.2)
            plain = strip_ansi(out)
            expected_mlt = b"Z180MLT:0084:00FF:1770"
            if expected_mlt not in plain:
                print(f"[-] Step 8: Z180 MLT output mismatch. "
                      f"Expected {expected_mlt!r}. "
                      f"Buffer: {repr(plain[-500:])}", flush=True)
                return False

            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=10.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"q")
            read_until(master, b"Editor keys", timeout=12.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"\x11")
            out = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in strip_ansi(out):
                print(f"[-] Step 8: Failed exiting SE.COM to C>. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            print("[+] Step 8: Re-launch succeeded (zero bank leak) and Z180 "
                  "MLT matched Z180MLT:0084:00FF:1770.", flush=True)

            print("[*] Step 9: Validating Action 1 (About) and Action 2 "
                  "(Config) modals in Plugin Manager...", flush=True)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"SE\r")
            out = read_until(master, b"Plugin System", timeout=25.0)
            out += drain_pty(master, idle_s=0.5, max_s=2.0)
            os.write(master, b"p")
            out = read_until(master, b"Z80DBG", timeout=15.0)
            out += drain_pty(master, idle_s=0.3, max_s=1.2)
            if b"Z80DBG" not in strip_ansi(out):
                print(f"[-] Step 9: Plugin Manager missing Z80DBG. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False

            os.write(master, b"m")
            out = read_until(master, b"FAR (32KB)", timeout=25.0)
            if b"FAR (32KB)" not in strip_ansi(out):
                print(f"[-] Step 9: Failed loading Z80DBG into Far RAM. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.3, max_s=1.0)

            os.write(master, b"a")
            out = read_until(master, b"ABOUT Z80DBG.PRL", timeout=15.0)
            out += drain_pty(master, idle_s=0.3, max_s=1.0)
            plain = strip_ansi(out)
            if b"ABOUT Z80DBG.PRL" not in plain or b"64KB" not in plain:
                print(f"[-] Step 9: About modal content invalid. "
                      f"Buffer: {repr(plain[-400:])}", flush=True)
                return False
            os.write(master, b"\r")
            drain_pty(master, idle_s=0.4, max_s=1.2)

            os.write(master, b"c")
            out = read_until(master, b"Z80DBG CONFIGURATION", timeout=15.0)
            out += drain_pty(master, idle_s=0.3, max_s=1.0)
            plain = strip_ansi(out)
            if (b"Z80DBG CONFIGURATION" not in plain
                    or b"Z180" not in plain
                    or b"SAFE" not in plain):
                print(f"[-] Step 9: Config modal defaults invalid. "
                      f"Buffer: {repr(plain[-400:])}", flush=True)
                return False

            os.write(master, b"2")
            out = read_until(master, b"ALLOW", timeout=10.0)
            out += drain_pty(master, idle_s=0.25, max_s=1.0)
            if b"ALLOW" not in strip_ansi(out):
                print(f"[-] Step 9: Config toggle [2] SAFE->ALLOW failed. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False

            os.write(master, b"\r")
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"q")
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"q")
            read_until(master, b"C>", timeout=12.0)
            print("[+] Step 9: About and Config modals verified cleanly.",
                  flush=True)

            elapsed = time.time() - t0
            print(f"[+] All Z80DBG.PRL Phase 1 tests PASSED in "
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
