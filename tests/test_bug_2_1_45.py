#!/usr/bin/env python3
"""Regression Test for Bugs 2.1.45 & 2.1.46: FILEMGR CPNET:/HELLO.ASM -> J0:.

Verifies on the RomWBW Z80 emulator (using a resident virtual Unit 1 CP/NET
1.2 responder in 0xCD00..0xCFFF) that copying HELLO.ASM (11 CP/M records) from
CPNET: to J0: inside FILEMGR.PRL preserves existing files on J: (KEEPME.TXT),
creates J:HELLO.ASM with intact content, and produces zero directory corruption.
"""

import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def read_until(fd, markers, timeout=20.0):
    if isinstance(markers, (bytes, bytearray)):
        markers = [markers]
    buf = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rem = deadline - time.monotonic()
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


def drain(fd, idle_s=0.35, max_s=1.2):
    buf = b""
    deadline = time.monotonic() + max_s
    last = time.monotonic()
    while time.monotonic() < deadline:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                c = os.read(fd, 4096)
            except OSError:
                break
            if not c:
                break
            buf += c
            last = time.monotonic()
        elif time.monotonic() - last >= idle_s:
            break
    return buf


def cpm_put(cpmrm, cpmcp, img, src, dst):
    subprocess.run(
        [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"],
        check=True,
    )


def build_cpnsim_asm() -> str:
    """Build resident virtual Unit 1 CP/NET 1.2 responder in 0xCD00..0xCFFF."""
    rec_text = b"; HELLO.ASM Hello World Demo!!\r\n"
    assert len(rec_text) == 32
    rec_db = "\n".join(
        "\tDB\t" + ",".join(f"0{b:02X}H" for b in rec_text[i:i + 12])
        for i in range(0, 32, 12)
    )
    return f"""; CPNSIM.ASM - Virtual CP/NET 1.2 Unit 1 responder
\tORG\t0100H

INSTALL:
\tLD\tHL,RES_SRC
\tLD\tDE,0CD00H
\tLD\tBC,RES_END - RES_START
\tLDIR
\tLD\tHL,0FFF0H
\tLD\tDE,SAVED_JP
\tLD\tBC,3
\tLDIR
\tDI
\tLD\tA,0C3H
\tLD\t(0FFF0H),A
\tLD\tHL,HBIOS_HOOK
\tLD\t(0FFF1H),HL
\tEI
\tLD\tDE,MSG_INST
\tLD\tC,9
\tCALL\t0005H
\tRET

MSG_INST:
\tDB\t"CPNSIM_OK$"

RES_SRC:
\tPHASE\t0CD00H
RES_START:

HBIOS_HOOK:
\tLD\tA,B
\tCP\t0F8H
\tJR\tZ,HH_SYSGET
\tLD\tA,C
\tCP\t01H
\tJR\tNZ,SAVED_JP
\tLD\tA,B
\tCP\t03H
\tJR\tZ,HH_OST
\tCP\t02H
\tJR\tZ,HH_IST
\tCP\t00H
\tJR\tZ,HH_IN
\tCP\t01H
\tJR\tZ,HH_OUT
SAVED_JP:
\tDS\t3,0

HH_OST:
\tLD\tA,1
\tRET

HH_SYSGET:
\tLD\tA,C
\tOR\tA
\tJR\tZ,HH_CIOCNT
\tCP\t0D0H
\tJR\tZ,HH_TIMER
\tJR\tSAVED_JP
HH_CIOCNT:
\tLD\tE,2
\tXOR\tA
\tRET
HH_TIMER:
\tLD\tDE,0
\tLD\tHL,0
\tXOR\tA
\tRET

HH_IST:
\tLD\tA,(RX_LEN)
\tRET

HH_IN:
\tPUSH\tHL
\tLD\tHL,(RX_PTR)
\tLD\tE,(HL)
\tINC\tHL
\tLD\t(RX_PTR),HL
\tLD\tA,(RX_LEN)
\tDEC\tA
\tLD\t(RX_LEN),A
\tPOP\tHL
\tXOR\tA
\tRET

HH_OUT:
\tPUSH\tBC
\tPUSH\tDE
\tPUSH\tHL
\tCALL\tHH_OUT_SM
\tPOP\tHL
\tPOP\tDE
\tPOP\tBC
\tXOR\tA
\tRET

HH_OUT_SM:
\tLD\tB,E
\tLD\tA,(ST)
\tOR\tA
\tJR\tNZ,SM_PKT
\tLD\tA,B
\tCP\t05H
\tJR\tZ,SM_Q_ACK
\tCP\t01H
\tJR\tZ,SM_SOH
\tCP\t06H
\tJR\tZ,SM_ACK
\tRET

SM_Q_ACK:
\tLD\tA,06H
\tJP\tQ_ONE

SM_SOH:
\tLD\tA,1
\tLD\t(ST),A
\tLD\tA,6
\tLD\t(HCNT),A
\tRET

SM_PKT:
\tCP\t1
\tJR\tNZ,SM_BODY
\tLD\tA,(HCNT)
\tCP\t3
\tJR\tNZ,SM_HDEC
\tLD\tA,B
\tLD\t(REQ_FNC),A
SM_HDEC:
\tLD\tA,(HCNT)
\tDEC\tA
\tLD\t(HCNT),A
\tRET\tNZ
\tLD\tA,2
\tLD\t(ST),A
\tLD\tA,06H
\tJP\tQ_ONE

SM_BODY:
\tLD\tA,B
\tCP\t04H
\tRET\tNZ
\tXOR\tA
\tLD\t(ST),A
\tLD\tA,1
\tLD\t(PEND),A
\tLD\tHL,RX_BUF
\tLD\t(RX_PTR),HL
\tLD\t(HL),06H
\tINC\tHL
\tLD\t(HL),05H
\tLD\tA,2
\tLD\t(RX_LEN),A
\tRET

SM_ACK:
\tLD\tA,(PEND)
\tOR\tA
\tRET\tZ
\tXOR\tA
\tLD\t(PEND),A
\tLD\tHL,RX_BUF
\tLD\t(RX_PTR),HL
\tLD\tA,(REQ_FNC)
\tCP\t64
\tJR\tZ,RSP_OK1
\tCP\t14
\tJR\tZ,RSP_OK1
\tCP\t65
\tJR\tZ,RSP_OK1
\tCP\t80H
\tJR\tZ,RSP_FF1
\tCP\t17
\tJR\tZ,RSP_SFIRST
\tCP\t18
\tJR\tZ,RSP_FF1
\tCP\t15
\tJR\tZ,RSP_OPEN
\tCP\t20
\tJR\tZ,RSP_READ
\tCP\t16
\tJR\tZ,RSP_FCB_OK
\tJR\tRSP_FF1

RSP_OK1:
\tXOR\tA
\tJP\tBUILD_1B
RSP_FF1:
\tLD\tA,0FFH
\tJP\tBUILD_1B

RSP_SFIRST:
\tLD\tB,33
\tCALL\tEMIT_HDR
\tLD\tC,0
\tLD\tA,02H
\tCALL\tPUT_CK
\tXOR\tA
\tCALL\tPUT_CK
\tXOR\tA
\tCALL\tPUT_CK
\tLD\tDE,STR_HELLO11
\tLD\tB,11
RSF_N:\tLD\tA,(DE)
\tINC\tDE
\tCALL\tPUT_CK
\tDJNZ\tRSF_N
\tLD\tB,3
RSF_Z1:\tXOR\tA
\tCALL\tPUT_CK
\tDJNZ\tRSF_Z1
\tLD\tA,11
\tCALL\tPUT_CK
\tLD\tB,16
RSF_Z2:\tXOR\tA
\tCALL\tPUT_CK
\tDJNZ\tRSF_Z2
\tJP\tFINISH_PKT

RSP_OPEN:
\tXOR\tA
\tLD\t(RD_CNT),A
RSP_FCB_OK:
\tLD\tB,37
\tCALL\tEMIT_HDR
\tLD\tC,0
\tLD\tA,02H
\tCALL\tPUT_CK
\tXOR\tA
\tCALL\tPUT_CK
\tCALL\tPUT_FCB36
\tJP\tFINISH_PKT

RSP_READ:
\tLD\tA,(RD_CNT)
\tCP\t11
\tJR\tC,RR_DATA
\tLD\tB,165
\tCALL\tEMIT_HDR
\tLD\tC,0
\tLD\tA,02H
\tCALL\tPUT_CK
\tLD\tA,1
\tCALL\tPUT_CK
\tCALL\tPUT_FCB36
\tLD\tB,128
RR_Z:\tXOR\tA
\tCALL\tPUT_CK
\tDJNZ\tRR_Z
\tJP\tFINISH_PKT

RR_DATA:
\tINC\tA
\tLD\t(RD_CNT),A
\tLD\tB,165
\tCALL\tEMIT_HDR
\tLD\tC,0
\tLD\tA,02H
\tCALL\tPUT_CK
\tXOR\tA
\tCALL\tPUT_CK
\tCALL\tPUT_FCB36
\tCALL\tPUT_REC32
\tCALL\tPUT_REC32
\tCALL\tPUT_REC32
\tCALL\tPUT_REC32
\tJP\tFINISH_PKT

PUT_REC32:
\tLD\tDE,HELLO_REC
\tLD\tB,32
PR32:\tLD\tA,(DE)
\tINC\tDE
\tCALL\tPUT_CK
\tDJNZ\tPR32
\tRET

PUT_FCB36:
\tXOR\tA
\tCALL\tPUT_CK
\tLD\tDE,STR_HELLO11
\tLD\tB,11
PF3_N:\tLD\tA,(DE)
\tINC\tDE
\tCALL\tPUT_CK
\tDJNZ\tPF3_N
\tLD\tB,24
PF3_Z:\tXOR\tA
\tCALL\tPUT_CK
\tDJNZ\tPF3_Z
\tRET

BUILD_1B:
\tPUSH\tAF
\tLD\tB,1
\tCALL\tEMIT_HDR
\tLD\tC,0
\tLD\tA,02H
\tCALL\tPUT_CK
\tPOP\tAF
\tCALL\tPUT_CK
FINISH_PKT:
\tLD\tA,03H
\tCALL\tPUT_CK
\tLD\tA,C
\tNEG
\tLD\t(HL),A
\tINC\tHL
\tLD\t(HL),04H
\tINC\tHL
\tLD\tDE,RX_BUF
\tOR\tA
\tSBC\tHL,DE
\tLD\tA,L
\tLD\t(RX_LEN),A
\tRET

EMIT_HDR:
\tLD\tC,0
\tLD\tA,01H
\tCALL\tPUT_CK
\tLD\tA,01H
\tCALL\tPUT_CK
\tLD\tA,0FFH
\tCALL\tPUT_CK
\tXOR\tA
\tCALL\tPUT_CK
\tLD\tA,(REQ_FNC)
\tCALL\tPUT_CK
\tLD\tA,B
\tDEC\tA
\tCALL\tPUT_CK
\tLD\tA,C
\tNEG
\tLD\t(HL),A
\tINC\tHL
\tRET

PUT_CK:
\tLD\t(HL),A
\tINC\tHL
\tADD\tA,C
\tLD\tC,A
\tRET

Q_ONE:
\tLD\tHL,RX_BUF
\tLD\t(RX_PTR),HL
\tLD\t(HL),A
\tLD\tA,1
\tLD\t(RX_LEN),A
\tRET

STR_HELLO11:\tDB\t"HELLO   ASM"
ST:\t\tDB\t0
HCNT:\t\tDB\t0
PEND:\t\tDB\t0
REQ_FNC:\tDB\t0
RD_CNT:\t\tDB\t0
RX_LEN:\t\tDB\t0
RX_PTR:\t\tDW\tRX_BUF

HELLO_REC:
{rec_db}

RX_BUF:\t\tDS\t176,0
RES_END:
\tDEPHASE
"""


def run_test() -> bool:
    t0 = time.monotonic()
    ws = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    if not os.path.isdir(os.path.join(ws, "tools")):
        ws3 = os.path.abspath(os.path.join(REPO_ROOT, "..", "..", ".."))
        if os.path.isdir(os.path.join(ws3, "tools")):
            ws = ws3
        else:
            ws = os.path.abspath(os.path.join(REPO_ROOT, "..", "screen_editor"))

    emu = os.path.join(ws, "tools", "rc2014_emu", "rc2014")
    rom = os.path.join(ws, "tools", "romwbw_src", "Binary", "RC2014_std.rom")
    cpmcp = os.path.join(ws, "tools", "romwbw_src", "Tools", "Linux", "cpmcp")
    cpmrm = os.path.join(ws, "tools", "romwbw_src", "Tools", "Linux", "cpmrm")
    golden = os.path.join(ws, "tools", "romwbw_src", "Binary",
                          "hd1k_combo.img")
    z80asm = os.path.join(ws, "tools", "z88dk", "bin", "z88dk-z80asm")

    img_dir = os.path.join(REPO_ROOT, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(["cp", "--sparse=always", golden, img_file], check=True)
        os.chmod(img_file, 0o644)
    if os.path.getsize(img_file) < 64 * 1024 * 1024:
        os.truncate(img_file, 64 * 1024 * 1024)

    tmpdir = tempfile.mkdtemp(prefix="bug_2_1_45_")
    try:
        print("[*] Step 1: Assembling CPNSIM.COM and injecting SE/FILEMGR/"
              "CPNET...", flush=True)
        asm_p = os.path.join(tmpdir, "CPNSIM.ASM")
        with open(asm_p, "w", encoding="ascii") as fp:
            fp.write(build_cpnsim_asm())
        com_p = os.path.join(tmpdir, "CPNSIM.COM")
        res = subprocess.run(
            [z80asm, "-b", f"-o={com_p}", asm_p],
            cwd=tmpdir, capture_output=True, text=True,
        )
        if res.returncode != 0:
            print(f"[-] Step 1: CPNSIM assembly failed:\n{res.stderr}",
                  flush=True)
            return False

        cfg_p = os.path.join(tmpdir, "PLUGIN.CFG")
        raw = (
            b"SLOT0=FILEMGR.PRL,DYNAMIC\r\n"
            b"SLOT1=CPNET.PRL,RESIDENT\r\n"
        )
        with open(cfg_p, "wb") as fp:
            fp.write(raw + b"\x1a" * (256 - len(raw)))

        for src, dst in (
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "FILEMGR.PRL"), "FILEMGR.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "CPNET.PRL"), "CPNET.PRL"),
            (cfg_p, "PLUGIN.CFG"),
            (com_p, "CPNSIM.COM"),
        ):
            cpm_put(cpmrm, cpmcp, img_file, src, dst)
        print("[+] Step 1: Workspace disk image prepared.", flush=True)

        print("[*] Step 2: Booting RomWBW, formatting J:, creating sentinel "
              "KEEPME.TXT, and loading CPNSIM...", flush=True)
        master, slave = os.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img_file],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            read_until(master, b"Boot [H=Help]:", timeout=20.0)
            time.sleep(0.25)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=20.0)
            time.sleep(0.25)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain(master, 0.15, 0.4)

            os.write(master, b"B:CLRDIR J:\r")
            out_clr = read_until(master, [b"CAPITAL Y", b"C>"], timeout=12.0)
            if b"CAPITAL Y" in out_clr:
                os.write(master, b"Y")
                read_until(master, b"C>", timeout=12.0)
            drain(master, 0.4, 1.0)

            os.write(master, b"SAVE 1 J:KEEPME.TXT\r")
            read_until(master, b"C>", timeout=10.0)
            drain(master, 0.25, 0.6)

            os.write(master, b"CPNSIM\r")
            out_sim = read_until(master, b"CPNSIM_OK", timeout=10.0)
            read_until(master, b"C>", timeout=10.0)
            if b"CPNSIM_OK" not in out_sim:
                print(f"[-] Step 2: CPNSIM failed. "
                      f"Buffer: {repr(out_sim[-250:])}", flush=True)
                return False
            drain(master, 0.15, 0.4)
            print("[+] Step 2: Fresh J: drive and virtual CP/NET ready.",
                  flush=True)

            print("[*] Step 3: Copying CPNET:/HELLO.ASM -> J0: inside "
                  "FILEMGR.PRL...", flush=True)
            os.write(master, b"SE\r")
            read_until(master, b"Select", timeout=20.0)
            drain(master, 0.25, 0.7)
            os.write(master, b"e")
            read_until(master, b"^K: Editor keys", timeout=15.0)
            drain(master, 0.3, 1.0)
            os.write(master, b"\x10")
            read_until(master, b"FILEMGR", timeout=12.0)
            drain(master, 0.2, 0.5)
            os.write(master, b"\r")
            read_until(master, b"CPNET:/", timeout=20.0)
            drain(master, 0.4, 1.2)

            # Log J0: in Destination pane
            os.write(master, b"\t")
            drain(master, 0.25, 0.6)
            os.write(master, b"L")
            read_until(master, b"Log Drive", timeout=10.0)
            drain(master, 0.15, 0.3)
            os.write(master, b"J0\r")
            read_until(master, b"KEEPME", timeout=12.0)
            drain(master, 0.3, 0.8)

            # Mount CPNET:/ in Source pane via Tree
            for _ in range(3):
                os.write(master, b"\t")
                t_out = drain(master, 0.25, 0.6)
                if b"Pane:Tree" in t_out:
                    break
            for _ in range(12):
                os.write(master, b"\x1b[B")
                time.sleep(0.05)
            drain(master, 0.2, 0.5)
            os.write(master, b"\r")
            out_cpn = read_until(master, b"HELLO", timeout=15.0)
            out_cpn += drain(master, 0.4, 1.0)
            if b"HELLO" not in out_cpn:
                print(f"[-] Step 3: CPNET:/ HELLO.ASM missing. "
                      f"Buffer: {repr(out_cpn[-300:])}", flush=True)
                return False

            # Copy HELLO.ASM -> J0:
            os.write(master, b"C")
            read_until(master, b"Copy", timeout=10.0)
            drain(master, 0.15, 0.3)
            os.write(master, b"\r")
            drain(master, 1.0, 4.0)

            # Exit FILEMGR and SE cleanly
            os.write(master, b"\x1b")
            read_until(master, b"^K: Editor keys", timeout=12.0)
            drain(master, 0.2, 0.5)
            os.write(master, b"\x11")
            read_until(master, b"C>", timeout=12.0)
            drain(master, 0.2, 0.5)
            print("[+] Step 3: Copy completed and exited cleanly to C>.",
                  flush=True)

            print("[*] Step 4: Auditing J: directory integrity and "
                  "J:HELLO.ASM contents...", flush=True)
            os.write(master, b"DIR J:\r")
            out_dir = read_until(master, b"C>", timeout=12.0)
            os.write(master, b"TYPE J:HELLO.ASM\r")
            out_type = read_until(master, b"C>", timeout=12.0)

            if (b"KEEPME   TXT" not in out_dir or
                    b"HELLO    ASM" not in out_dir or
                    b"?" in out_dir or
                    b"Hello World Demo!!" not in out_type):
                print(f"[-] Step 4: J: corruption or content mismatch. "
                      f"DIR={repr(out_dir)} TYPE={repr(out_type[:200])}",
                      flush=True)
                return False
            print("[+] Step 4: J: directory clean (KEEPME.TXT + HELLO.ASM) "
                  "and HELLO.ASM content verified.", flush=True)

            elapsed = time.monotonic() - t0
            print(f"[+] All Bug 2.1.45/2.1.46 tests PASSED in "
                  f"{elapsed:.2f}s!", flush=True)
            return True
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
            os.close(master)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
