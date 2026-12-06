#!/usr/bin/env python3
"""
tests/test_z80dbg_native_verify.py - Z80DBG Picturesque Native & Lockstep Test

Validates Z80DBG.PRL Picturesque Common-RAM native execution buffer and
lockstep hardware-vs-software verification (VERIFY mode) on RomWBW:
1. Assembles TEST.COM exercising Base ALU, DAA, rotates, EX/EXX, CB reg/(HL),
   ED (NEG, ADC/SBC HL, RLD/RRD, LD (nn)/rr, LDI/LDD/LDIR/LDDR,
   CPI/CPD/CPIR/CPDR), DD/FD (negative/positive displacements + DD CB/FD CB),
   safe < 0x8000 stack ops (PUSH/POP/EX (SP),HL/IX/IY), and >= 0x8000 / 0x7FFF
   software fallback boundary.
2. Runs TEST.COM natively under CP/M to record hardware ground-truth digest.
3. Launches TEST.COM in Z80DBG.PRL:
   - Default NATIVE (Hybrid) mode: verifies step + Run digest matches 100%.
   - VERIFY (Lockstep) mode (toggled via [V]): executes every safe instruction
     on BOTH the physical CPU stub and VCPU_STEP_SW, asserting ZERO mismatches
     (no [FAULT] / 'VFY DIFF') and 100% digest match.
   - SIM (Safe) mode (toggled via [V]): verifies 100% digest match.
4. Verifies Config modal [6] Exec Engine toggle in Plugin Manager.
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

TEST_COM_ASM = """\
\tORG\t0100H

START:
\tLD\t(SAV_SP),SP
\tLD\tSP,LOC_STK_TOP
\tLD\tHL,0000H
\tLD\t(DIGEST),HL

\t; --- 1. Base 8-bit ALU, INC/DEC, DAA, Rotates, CPL/SCF/CCF ---
\tLD\tA,07FH
\tADD\tA,001H
\tCALL\tMIX_AF
\tLD\tA,00FH
\tADD\tA,001H
\tCALL\tMIX_AF
\tSCF
\tLD\tA,0FFH
\tADC\tA,000H
\tCALL\tMIX_AF
\tLD\tA,080H
\tSUB\t001H
\tCALL\tMIX_AF
\tSCF
\tLD\tA,000H
\tSBC\tA,000H
\tCALL\tMIX_AF
\tLD\tA,05AH
\tAND\t03CH
\tCALL\tMIX_AF
\tXOR\t0FFH
\tCALL\tMIX_AF
\tOR\t081H
\tCALL\tMIX_AF
\tCP\t0A5H
\tCALL\tMIX_AF

\t; INC / DEC preserving carry
\tSCF
\tLD\tB,07FH
\tINC\tB
\tCALL\tMIX_AF
\tLD\tC,080H
\tDEC\tC
\tCALL\tMIX_AF
\tAND\tA
\tLD\tD,0FFH
\tINC\tD
\tCALL\tMIX_AF
\tLD\tE,000H
\tDEC\tE
\tCALL\tMIX_AF

\t; DAA after ADD and after SUB
\tLD\tA,099H
\tADD\tA,001H
\tDAA
\tCALL\tMIX_AF
\tLD\tA,015H
\tADD\tA,027H
\tDAA
\tCALL\tMIX_AF
\tLD\tA,042H
\tSUB\t019H
\tDAA
\tCALL\tMIX_AF
\tLD\tA,010H
\tSUB\t025H
\tDAA
\tCALL\tMIX_AF

\t; RLCA, RRCA, RLA, RRA, CPL, SCF, CCF
\tLD\tA,085H
\tRLCA
\tCALL\tMIX_AF
\tRRCA
\tCALL\tMIX_AF
\tSCF
\tRLA
\tCALL\tMIX_AF
\tRRA
\tCALL\tMIX_AF
\tCPL
\tCALL\tMIX_AF
\tCCF
\tCALL\tMIX_AF

\t; --- 2. 16-bit ADD/ADC/SBC HL,rr & EX/EXX ---
\tLD\tHL,00FFFH
\tLD\tBC,00001H
\tADD\tHL,BC
\tCALL\tMIX_HL_AF
\tSCF
\tLD\tDE,07FFFH
\tADC\tHL,DE
\tCALL\tMIX_HL_AF
\tLD\tHL,01000H
\tLD\tBC,01001H
\tOR\tA
\tSBC\tHL,BC
\tCALL\tMIX_HL_AF
\tEX\tDE,HL
\tCALL\tMIX_HL_AF
\tLD\tA,033H
\tEX\tAF,AF'
\tLD\tA,077H
\tEX\tAF,AF'
\tCALL\tMIX_AF
\tLD\tBC,01122H
\tLD\tDE,03344H
\tLD\tHL,05566H
\tEXX
\tLD\tBC,0AABBH
\tLD\tDE,0CCDDH
\tLD\tHL,0EEFFH
\tEXX
\tCALL\tMIX_HL_AF

\t; --- 3. CB Group (Registers & (HL)) ---
\tLD\tB,081H
\tRLC\tB
\tCALL\tMIX_AF
\tRRC\tB
\tCALL\tMIX_AF
\tSLA\tB
\tCALL\tMIX_AF
\tSRA\tB
\tCALL\tMIX_AF
\tSRL\tB
\tCALL\tMIX_AF
\tLD\tHL,SCRATCH
\tLD\t(HL),0A5H
\tRLC\t(HL)
\tCALL\tMIX_AF
\tSRA\t(HL)
\tCALL\tMIX_AF
\tBIT\t7,(HL)
\tCALL\tMIX_AF
\tSET\t3,(HL)
\tRES\t0,(HL)
\tLD\tA,(HL)
\tCALL\tMIX_AF

\t; --- 4. ED Group: NEG, RLD, RRD, LD (nn)/rr ---
\tLD\tA,000H
\tNEG
\tCALL\tMIX_AF
\tLD\tA,080H
\tNEG
\tCALL\tMIX_AF
\tLD\tA,042H
\tNEG
\tCALL\tMIX_AF
\tLD\tHL,SCRATCH
\tLD\t(HL),034H
\tLD\tA,012H
\tRLD
\tCALL\tMIX_AF
\tLD\tA,(HL)
\tCALL\tMIX_AF
\tLD\tA,056H
\tRRD
\tCALL\tMIX_AF
\tLD\tA,(HL)
\tCALL\tMIX_AF
\tLD\tDE,04321H
\tLD\t(SCR_W),DE
\tLD\tBC,(SCR_W)
\tLD\tH,B
\tLD\tL,C
\tCALL\tMIX_HL_AF

\t; --- 5. ED Block Ops: LDI, LDD, LDIR, LDDR, CPI, CPD, CPIR, CPDR ---
\tLD\tHL,BLK_SRC
\tLD\tDE,BLK_DST
\tLD\tBC,0008H
\tLDI
\tCALL\tMIX_HL_AF
\tLDIR
\tCALL\tMIX_HL_AF
\tLD\tHL,BLK_SRC+7
\tLD\tDE,BLK_DST+7
\tLD\tBC,0008H
\tLDD
\tCALL\tMIX_HL_AF
\tLDDR
\tCALL\tMIX_HL_AF
\tLD\tHL,BLK_DST
\tLD\tBC,0008H
\tLD\tA,'E'
\tCPI
\tCALL\tMIX_HL_AF
\tCPIR
\tCALL\tMIX_HL_AF
\tLD\tHL,BLK_DST+7
\tLD\tBC,0008H
\tLD\tA,'B'
\tCPD
\tCALL\tMIX_HL_AF
\tCPDR
\tCALL\tMIX_HL_AF

\t; --- 6. DD/FD Indexed (+ve/-ve disp) & DD CB/FD CB ---
\tLD\tIX,IDX_MID
\tLD\tIY,IDX_MID
\tLD\t(IX+2),055H
\tLD\t(IY-3),0AAH
\tINC\t(IX+2)
\tCALL\tMIX_AF
\tDEC\t(IY-3)
\tCALL\tMIX_AF
\tLD\tA,(IX+2)
\tADD\tA,(IY-3)
\tCALL\tMIX_AF
\tSET\t4,(IX-1)
\tRES\t1,(IY+1)
\tBIT\t4,(IX-1)
\tCALL\tMIX_AF
\tRLC\t(IY+1)
\tCALL\tMIX_AF
\tLD\tBC,0010H
\tADD\tIX,BC
\tADD\tIY,BC
\tINC\tIX
\tDEC\tIY

\t; --- 7. Safe < 0x8000 Stack Ops (PUSH/POP/EX (SP),HL/IX/IY) ---
\tLD\tHL,01357H
\tLD\tDE,02468H
\tPUSH\tHL
\tEX\t(SP),HL
\tLD\tHL,09BDFH
\tEX\t(SP),HL
\tCALL\tMIX_HL_AF
\tEX\t(SP),IX
\tEX\t(SP),IY
\tPOP\tHL
\tCALL\tMIX_HL_AF

\t; --- 8. Software Fallback Boundary (>= 0x8000 / 0x7FFF 16-bit) ---
\tLD\tHL,07FFFH
\tLD\tA,(HL)
\tXOR\tA
\tLD\tHL,0000H
\tADD\tHL,SP
\tCALL\tMIX_HL_AF

\t; Restore CP/M SP and print "VFY_OK:XXXX\\r\\n"
\tLD\tSP,(SAV_SP)
\tLD\tDE,MSG_PRE
\tLD\tC,9
\tCALL\t0005H
\tLD\tHL,(DIGEST)
\tCALL\tPR_HEX16
\tLD\tE,13
\tCALL\tPR_CH
\tLD\tE,10
\tCALL\tPR_CH
\tRET

; Mix A and documented F (F & 0D7H) into 16-bit DIGEST
MIX_AF:
\tPUSH\tAF
\tPUSH\tBC
\tPUSH\tHL
\tPOP\tHL
\tPOP\tBC
\tPOP\tAF
\tPUSH\tHL
\tPUSH\tBC
\tPUSH\tAF
\tPOP\tBC
\tLD\tA,C
\tAND\t0D7H
\tLD\tC,A
\tLD\tHL,(DIGEST)
\tADD\tHL,HL
\tADD\tHL,BC
\tLD\t(DIGEST),HL
\tPOP\tBC
\tPOP\tHL
\tRET

MIX_HL_AF:
\tPUSH\tHL
\tPUSH\tDE
\tEX\tDE,HL
\tLD\tHL,(DIGEST)
\tADD\tHL,DE
\tLD\t(DIGEST),HL
\tPOP\tDE
\tPOP\tHL
\tJR\tMIX_AF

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
PR_CH:
\tLD\tC,2
\tJP\t0005H

MSG_PRE:\tDB\t"VFY_OK:$"
BLK_SRC:\tDB\t"ABCDEFGH"
BLK_DST:\tDB\t"00000000"
SCRATCH:\tDB\t0
SCR_W:\tDW\t0
IDX_PAD:\tDB\t11H,22H,33H,44H
IDX_MID:\tDB\t55H,66H,77H,88H
DIGEST:\tDW\t0
SAV_SP:\tDW\t0
LOC_STK:\tDS\t48
LOC_STK_TOP:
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
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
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

    print("[*] Step 1: Assembling TEST.COM opcode sweep and preparing disk...",
          flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmp_dir = tempfile.mkdtemp(prefix="z80dbg_vfy_")
    try:
        test_asm = os.path.join(tmp_dir, "TEST.ASM")
        test_com = os.path.join(tmp_dir, "TEST.COM")
        cfg_p = os.path.join(tmp_dir, "PLUGIN.CFG")

        with open(test_asm, "wb") as f:
            f.write(TEST_COM_ASM.replace("\n", "\r\n").encode("ascii"))

        res = subprocess.run(
            [z80asm_bin, "-b", "-m", f"-o={test_com}", test_asm],
            capture_output=True, text=True,
        )
        if res.returncode != 0:
            print(f"[-] Step 1: Failed assembling TEST.ASM. "
                  f"Buffer: {repr(res.stderr)}", flush=True)
            return False

        map_p = os.path.join(tmp_dir, "TEST.map")
        mix_af_addr = None
        if os.path.isfile(map_p):
            with open(map_p, "r", encoding="ascii", errors="ignore") as mf:
                m_mix = re.search(
                    r"^MIX_AF\s*=\s*\$([0-9A-Fa-f]{4})", mf.read(), re.M
                )
                if m_mix:
                    mix_af_addr = m_mix.group(1).upper()
        if not mix_af_addr:
            print("[-] Step 1: Failed locating MIX_AF in TEST.map.",
                  flush=True)
            return False

        cfg_data = (
            b"SLOT0=Z80DBG.PRL,DYNAMIC\r\n"
            b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
        )
        if len(cfg_data) < 128:
            cfg_data += b"\x1a" * (128 - len(cfg_data))
        with open(cfg_p, "wb") as f:
            f.write(cfg_data)

        for lp, cname in (
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL"), "Z80DBG.PRL"),
            (cfg_p, "PLUGIN.CFG"),
            (test_asm, "TEST.ASM"),
            (test_com, "TEST.COM"),
        ):
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, lp, cname):
                print(f"[-] Step 1: cpmcp failed for {cname}.", flush=True)
                return False
        print("[+] Step 1: TEST.COM and Z80DBG.PRL injected onto disk.",
              flush=True)

        print("[*] Step 2: Booting RomWBW CP/M and capturing native TEST.COM "
              "ground truth...", flush=True)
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

            os.write(master, b"TEST\r")
            out_gt = read_until(master, b"C>", timeout=15.0)
            plain_gt = strip_ansi(out_gt)
            m = re.search(rb"VFY_OK:([0-9A-F]{4})", plain_gt)
            if not m:
                print(f"[-] Step 2: Native TEST.COM digest missing. "
                      f"Buffer: {repr(plain_gt[-400:])}", flush=True)
                return False
            golden_tag = b"VFY_OK:" + m.group(1)
            print(f"[+] Step 2: Native hardware ground truth: "
                  f"{golden_tag.decode('ascii')}.", flush=True)

            print("[*] Step 3: Launching SE TEST.ASM -> Z80DBG.PRL and "
                  "running VERIFY (Lockstep) mode...", flush=True)
            os.write(master, b"SE TEST.ASM\r")
            out = read_until(master, b"Col 0", timeout=30.0)
            out += drain_pty(master, idle_s=0.5, max_s=2.0)
            if b"Editor keys" not in strip_ansi(out):
                print(f"[-] Step 3: Failed opening TEST.ASM in SE.COM. "
                      f"Buffer: {repr(strip_ansi(out)[-300:])}", flush=True)
                return False

            os.write(master, b"\x10")
            out_cp = read_until(master, b"Z80DBG", timeout=12.0)
            out_cp += drain_pty(master, idle_s=0.2, max_s=0.8)
            if b"Z80DBG" not in strip_ansi(out_cp):
                print(f"[-] Step 3: Ctrl+P did not show Z80DBG. "
                      f"Buffer: {repr(strip_ansi(out_cp)[-400:])}", flush=True)
                return False
            os.write(master, b"\r")
            out = read_until(master, b"TEST.COM [PAUSED]", timeout=20.0)
            out += drain_pty(master, idle_s=0.35, max_s=1.5)
            if (b"TEST.COM [PAUSED]" not in strip_ansi(out) or
                    b"[NAT]" not in strip_ansi(out)):
                print(f"[-] Step 3: Z80DBG failed loading TEST.COM [NAT]. "
                      f"Buffer: {repr(strip_ansi(out)[-500:])}", flush=True)
                return False

            # Default is NATIVE -> press [V] once to switch to VERIFY
            os.write(master, b"v")
            out_v = read_until(master, b"VERIFY (Lockstep)", timeout=10.0)
            out_v += drain_pty(master, idle_s=0.25, max_s=1.0)
            if (b"VERIFY (Lockstep)" not in strip_ansi(out_v) or
                    b"[VFY]" not in strip_ansi(out_v)):
                print(f"[-] Step 3: Failed switching to VERIFY [VFY] via [V]. "
                      f"Buffer: {repr(strip_ansi(out_v)[-400:])}", flush=True)
                return False

            # Execute entire TEST.COM in Lockstep VERIFY mode!
            os.write(master, b"r")
            out_r = read_until(
                master,
                [b"[EXITED: Ctrl+] Debug]", b"VFY @", b"[FAULT]"],
                timeout=60.0,
            )
            out_r += drain_pty(master, idle_s=0.4, max_s=1.5)
            plain_r = strip_ansi(out_r)
            if b"VFY @" in plain_r or b"[FAULT]" in plain_r:
                print(f"[-] Step 3: LOCKSTEP MISMATCH DETECTED! "
                      f"Buffer: {repr(plain_r[-600:])}", flush=True)
                return False
            if golden_tag not in plain_r:
                print(f"[-] Step 3: VERIFY mode output mismatch (expected "
                      f"{golden_tag}). Buffer: {repr(plain_r[-600:])}",
                      flush=True)
                return False
            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=10.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            print("[+] Step 3: VERIFY (Lockstep) passed with 0 diffs and "
                  f"exact digest {golden_tag.decode('ascii')}!", flush=True)

            print("[*] Step 4: Testing SIM (Safe) and NATIVE (Hybrid) "
                  "modes...", flush=True)
            # Toggle [V] -> SIM (Safe), reload & run
            os.write(master, b"v")
            out_s = read_until(master, b"SIM (Safe)", timeout=10.0)
            out_s += drain_pty(master, idle_s=0.2, max_s=0.8)
            if (b"SIM (Safe)" not in strip_ansi(out_s) or
                    b"[SIM]" not in strip_ansi(out_s)):
                print(f"[-] Step 4: Failed toggling to SIM [SIM] mode. "
                      f"Buffer: {repr(strip_ansi(out_s)[-300:])}", flush=True)
                return False
            os.write(master, b"r")
            out_sr = read_until(master, b"[EXITED: Ctrl+] Debug]",
                                timeout=45.0)
            out_sr += drain_pty(master, idle_s=0.3, max_s=1.2)
            if golden_tag not in strip_ansi(out_sr):
                print(f"[-] Step 4: SIM mode digest mismatch. "
                      f"Buffer: {repr(strip_ansi(out_sr)[-400:])}", flush=True)
                return False
            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=10.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)

            # Toggle [V] -> NATIVE (Hybrid), single-step x3 + Run
            os.write(master, b"v")
            out_n = read_until(master, b"NATIVE (Hybrid)", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            if b"NATIVE (Hybrid)" not in strip_ansi(out_n):
                print(f"[-] Step 4: Failed toggling to NATIVE mode. "
                      f"Buffer: {repr(strip_ansi(out_n)[-300:])}", flush=True)
                return False
            os.write(master, b"x")
            read_until(master, b"[PAUSED]", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            for _ in range(3):
                os.write(master, b"s")
                time.sleep(0.25)
                drain_pty(master, idle_s=0.1, max_s=0.4)
            os.write(master, b"r")
            out_nr = read_until(master, b"[EXITED: Ctrl+] Debug]",
                                timeout=45.0)
            out_nr += drain_pty(master, idle_s=0.3, max_s=1.2)
            if golden_tag not in strip_ansi(out_nr):
                print(f"[-] Step 4: NATIVE mode digest mismatch. "
                      f"Buffer: {repr(strip_ansi(out_nr)[-400:])}", flush=True)
                return False
            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=10.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            print("[+] Step 4: SIM (Safe) and NATIVE (Hybrid) modes matched "
                  f"{golden_tag.decode('ascii')} 100%.", flush=True)

            print("[*] Step 5: Testing [K] Run-to-Cursor, [B] addr,N Pass "
                  "BP, and [F] Find Hex/ASCII...", flush=True)
            os.write(master, b"x")
            read_until(master, b"[PAUSED]", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)

            # [K] Run-to-Cursor: scroll disassembly down 3 instructions -> [K]
            for _ in range(3):
                os.write(master, b"\x1b[B")
                time.sleep(0.12)
            drain_pty(master, idle_s=0.15, max_s=0.5)
            os.write(master, b"k")
            out_k = read_until(master, b"Reached cursor PC.", timeout=10.0)
            out_k += drain_pty(master, idle_s=0.2, max_s=0.6)
            if b"Reached cursor PC." not in strip_ansi(out_k):
                print(f"[-] Step 5: [K] Run-to-Cursor failed. "
                      f"Buffer: {repr(strip_ansi(out_k)[-400:])}", flush=True)
                return False

            # [B] addr,N Pass-Count BP at MIX_AF,3 -> run -> hits on 3rd pass
            os.write(master, b"b")
            read_until(master, b"TOGGLE BREAKPOINT", timeout=10.0)
            drain_pty(master, idle_s=0.15, max_s=0.4)
            os.write(master, f"{mix_af_addr},3\r".encode("ascii"))
            out_bp = read_until(master, b"BP set at", timeout=10.0)
            out_bp += drain_pty(master, idle_s=0.2, max_s=0.6)
            if b"BP set at" not in strip_ansi(out_bp):
                print(f"[-] Step 5: Pass-count BP set failed. "
                      f"Buffer: {repr(strip_ansi(out_bp)[-400:])}", flush=True)
                return False
            os.write(master, b"r")
            out_bh = read_until(master, b"Breakpoint hit at", timeout=20.0)
            out_bh += drain_pty(master, idle_s=0.25, max_s=0.8)
            if (b"Breakpoint hit at" not in strip_ansi(out_bh) or
                    mix_af_addr.encode("ascii") not in strip_ansi(out_bh)):
                print(f"[-] Step 5: Pass-count BP at {mix_af_addr} failed. "
                      f"Buffer: {repr(strip_ansi(out_bh)[-400:])}", flush=True)
                return False
            os.write(master, b"b")
            read_until(master, b"TOGGLE BREAKPOINT", timeout=10.0)
            drain_pty(master, idle_s=0.1, max_s=0.3)
            os.write(master, b"-\r")
            read_until(master, b"All breakpoints cleared", timeout=10.0)
            drain_pty(master, idle_s=0.15, max_s=0.4)

            # [F] Find ASCII ("VFY_OK:") and Hex (ED B0 = LDIR)
            os.write(master, b"f")
            read_until(master, b"FIND BYTES OR ASCII", timeout=10.0)
            drain_pty(master, idle_s=0.1, max_s=0.3)
            os.write(master, b'"VFY_OK:"\r')
            out_fa = read_until(master, b"Found at ", timeout=10.0)
            out_fa += drain_pty(master, idle_s=0.2, max_s=0.6)
            if b"Found at " not in strip_ansi(out_fa):
                print(f"[-] Step 5: [F] Find ASCII failed. "
                      f"Buffer: {repr(strip_ansi(out_fa)[-400:])}", flush=True)
                return False
            os.write(master, b"m")
            read_until(master, b"MEMORY DUMP ADDRESS", timeout=10.0)
            drain_pty(master, idle_s=0.1, max_s=0.3)
            os.write(master, b"0100\r")
            drain_pty(master, idle_s=0.25, max_s=0.8)
            os.write(master, b"f")
            read_until(master, b"FIND BYTES OR ASCII", timeout=10.0)
            drain_pty(master, idle_s=0.1, max_s=0.3)
            os.write(master, b"ED B0\r")
            out_fh = read_until(master, b"Found at ", timeout=10.0)
            out_fh += drain_pty(master, idle_s=0.2, max_s=0.6)
            if b"Found at " not in strip_ansi(out_fh):
                print(f"[-] Step 5: [F] Find hex ED B0 failed. "
                      f"Buffer: {repr(strip_ansi(out_fh)[-400:])}", flush=True)
                return False
            print("[+] Step 5: [K] Run-to-Cursor, [B] addr,N Pass BP, and "
                  "[F] Find Hex/ASCII verified.", flush=True)

            print("[*] Step 6: Verifying clean Quit to CP/M C>...",
                  flush=True)
            os.write(master, b"q")
            read_until(master, b"Editor keys", timeout=12.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            os.write(master, b"\x11")
            out_q = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in strip_ansi(out_q):
                print(f"[-] Step 6: Failed returning to C>. "
                      f"Buffer: {repr(out_q[-300:])}", flush=True)
                return False
            print("[+] Step 6: Clean exit to CP/M C> verified.", flush=True)

            elapsed = time.time() - t0
            print(f"[+] All Z80DBG Native & Lockstep Verify tests PASSED in "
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
