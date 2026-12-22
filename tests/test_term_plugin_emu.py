#!/usr/bin/env python3
"""RomWBW Z80 Emulator End-to-End Test for TERM.PRL (CP/NET-TERM v1.0).

Boots unmodified SE.COM + DYNAMIC TERM.PRL on tools/rc2014_emu/rc2014 with a
resident virtual HBIOS Unit 1 CP/NET-TERM responder (TERMSIM.COM at 0xCD00).
Verifies:
  1. DYNAMIC Far RAM launch of TERM.PRL from SE.COM Plugin Manager (Ctrl+P).
  2. DRI FMT=0x80/0x81 TERM_PROBE, TERM_CHAL, and nonce-whitened TERM_AUTH.
  3. Wrong-password rejection modal + retry with masked '*' password echo
     (verifying plaintext password is never echoed to console).
  4. Interactive VT100 TERM_IO pass-through, keystroke echo, and multi-chunk
     FLAG_MORE_DATA burst rendering.
  5. Ctrl+] local escape menu: [R] TERM_RESIZE and [Q] TERM_CLOSE clean
     return to SE.COM with intact status bar.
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


def build_termsim_asm() -> str:
    """Build resident virtual Unit 1 CP/NET-TERM responder in 0xD000..0xD6FF."""
    return """; TERMSIM.ASM - Virtual CP/NET-TERM v1.0 Unit 1 responder
\tORG\t0100H

INSTALL:
\tLD\tHL,RES_SRC
\tLD\tDE,0D000H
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
\tJP\tLAUNCH_SE

MSG_INST:
\tDB\t"TERMSIM_OK$"

RES_SRC:
\tPHASE\t0D000H
RES_START:

LAUNCH_SE:
\tLD\tDE,FCB_SE
\tLD\tC,15
\tCALL\t0005H
\tINC\tA
\tJP\tZ,0000H
\tLD\tHL,0100H
LSE_RD:
\tPUSH\tHL
\tEX\tDE,HL
\tLD\tC,26
\tCALL\t0005H
\tLD\tDE,FCB_SE
\tLD\tC,20
\tCALL\t0005H
\tPOP\tHL
\tOR\tA
\tJR\tNZ,LSE_GO
\tLD\tDE,128
\tADD\tHL,DE
\tJR\tLSE_RD
LSE_GO:
\tLD\tDE,0080H
\tLD\tC,26
\tCALL\t0005H
\tXOR\tA
\tLD\t(0080H),A
\tJP\t0100H
FCB_SE:\tDB\t0,"SE      COM",0,0,0,0
\tDS\t20,0

HBIOS_HOOK:
\tLD\tA,B
\tCP\t0F8H
\tJR\tZ,HH_SYSGET
\tLD\tA,C
\tDEC\tA
\tJR\tNZ,SAVED_JP
\tLD\tA,B
\tCP\t3
\tJR\tZ,HH_OST
\tCP\t2
\tJR\tZ,HH_IST
\tOR\tA
\tJR\tZ,HH_IN
\tDEC\tA
\tJR\tZ,HH_OUT
SAVED_JP:
\tDS\t3,0

HH_OST:
\tLD\tA,1
\tRET

HH_SYSGET:
\tLD\tA,C
\tOR\tA
\tJR\tZ,HHS_CIO
\tCP\t0D0H
\tJR\tNZ,SAVED_JP
\t; Simulate RC2014 without CTC timer (SYSGET_TIMER frozen at 0)
\tLD\tHL,0
\tLD\tDE,0
\tXOR\tA
\tRET
HHS_CIO:
\tLD\tE,2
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
\tLD\tHL,RX_LEN
\tDEC\t(HL)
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

; State: 0=idle, 1=hdr(6B), 2=wait STX, 3=payload, 4=tail(3B)
HH_OUT_SM:
\tLD\tB,E
\tLD\tA,(ST)
\tOR\tA
\tJR\tZ,SM_IDLE
\tDEC\tA
\tJR\tZ,SM_HDR
\tDEC\tA
\tJR\tZ,SM_STX
\tDEC\tA
\tJR\tZ,SM_PAY
\tJR\tSM_TAIL

SM_IDLE:
\tLD\tA,B
\tCP\t5
\tJR\tZ,SM_Q_ACK
\tDEC\tA
\tJR\tZ,SM_SOH
\tCP\t5
\tJR\tZ,SM_ACK
\tRET
SM_Q_ACK:
\tLD\tA,6
\tJP\tQ_ONE
SM_SOH:
\tLD\tA,1
\tLD\t(ST),A
\tLD\tA,6
\tLD\t(HCNT),A
\tRET

SM_HDR:
\tLD\tHL,HCNT
\tLD\tA,(HL)
\tCP\t3
\tJR\tNZ,SMH_SZ
\tLD\tA,B
\tLD\t(REQ_FNC),A
\tJR\tSMH_DEC
SMH_SZ:
\tCP\t2
\tJR\tNZ,SMH_DEC
\tLD\tA,B
\tINC\tA
\tLD\t(REQ_LEN),A
SMH_DEC:
\tDEC\t(HL)
\tRET\tNZ
\tLD\tA,2
\tLD\t(ST),A
\tJR\tSM_Q_ACK

SM_STX:
\tLD\tA,B
\tCP\t2
\tRET\tNZ
\tLD\tHL,REQ_BUF
\tLD\t(REQ_PTR),HL
\tLD\tA,(REQ_LEN)
\tLD\t(BCNT),A
\tLD\tA,3
\tLD\t(ST),A
\tRET

SM_PAY:
\tLD\tHL,(REQ_PTR)
\tLD\t(HL),B
\tINC\tHL
\tLD\t(REQ_PTR),HL
\tLD\tHL,BCNT
\tDEC\t(HL)
\tRET\tNZ
\tLD\tA,3
\tLD\t(HCNT),A
\tLD\tA,4
\tLD\t(ST),A
\tRET

SM_TAIL:
\tLD\tHL,HCNT
\tDEC\t(HL)
\tRET\tNZ
\tXOR\tA
\tLD\t(ST),A
\tINC\tA
\tLD\t(PEND),A
\tLD\tHL,RX_BUF
\tLD\t(RX_PTR),HL
\tLD\t(HL),6
\tINC\tHL
\tLD\t(HL),5
\tLD\tA,2
\tLD\t(RX_LEN),A
\tRET

SM_ACK:
\tLD\tHL,PEND
\tLD\tA,(HL)
\tOR\tA
\tRET\tZ
\tLD\t(HL),0
\tLD\tA,(REQ_FNC)
\tSUB\t10H
\tJR\tZ,RSP_PROBE
\tDEC\tA
\tJR\tZ,RSP_CHAL
\tDEC\tA
\tJR\tZ,RSP_AUTH
\tDEC\tA
\tJR\tZ,RSP_OPEN
\tDEC\tA
\tJP\tZ,RSP_IO
\tDEC\tA
\tJP\tZ,RSP_RESIZE
\tDEC\tA
\tJP\tZ,RSP_OK1
\tLD\tA,0FFH
\tJP\tBUILD_1B

RSP_PROBE:
\tLD\tDE,DAT_PROBE
\tLD\tB,7
\tPUSH\tDE
\tPUSH\tBC
\tCALL\tEMIT_HDR
\tPOP\tBC
\tCALL\tEMIT_STX
\tPOP\tDE
\tCALL\tPUT_MEM
\tJP\tFINISH_PKT

RSP_CHAL:
\tLD\tB,18
\tCALL\tEMIT_HDR
\tCALL\tEMIT_STX
\tXOR\tA
\tCALL\tPUT_CK
\tLD\tA,1
\tCALL\tPUT_CK
\tLD\tD,0A1H
\tLD\tB,16
RCH_LP:\tLD\tA,D
\tCALL\tPUT_CK
\tINC\tD
\tDJNZ\tRCH_LP
\tJP\tFINISH_PKT

RSP_AUTH:
\tLD\tHL,REQ_BUF + 2
\tLD\tA,(HL)
\tCP\t5
\tJR\tNZ,RA_FAIL
\tINC\tHL
\tLD\tDE,STR_USER
\tLD\tB,5
\tCALL\tCMP_MEM
\tJR\tNZ,RA_FAIL
\tLD\tA,(HL)
\tCP\t6
\tJR\tNZ,RA_FAIL
\tINC\tHL
\tLD\tDE,STR_PASS
\tLD\tB,6
\tLD\tC,0A1H
RA_PLP:\tLD\tA,(HL)
\tXOR\tC
\tEX\tDE,HL
\tCP\t(HL)
\tEX\tDE,HL
\tJR\tNZ,RA_FAIL
\tINC\tHL
\tINC\tDE
\tINC\tC
\tDJNZ\tRA_PLP
\tJR\tRSP_OK1
RA_FAIL:
\tLD\tA,1
\tJP\tBUILD_1B

RSP_OPEN:
\tLD\tHL,REQ_BUF + 3
\tLD\tA,(HL)
\tCP\t5
\tJR\tNZ,RA_FAIL
\tINC\tHL
\tLD\tDE,STR_XTERM
\tLD\tB,5
\tCALL\tCMP_MEM
\tJR\tNZ,RA_FAIL
\tXOR\tA
\tLD\t(IO_STAGE),A
\tLD\t(RSZ_PEND),A
RSP_OK1:
\tXOR\tA
\tJP\tBUILD_1B

CMP_MEM:
\tLD\tA,(DE)
\tCP\t(HL)
\tRET\tNZ
\tINC\tHL
\tINC\tDE
\tDJNZ\tCMP_MEM
\tRET

RSP_RESIZE:
\tLD\tA,1
\tLD\t(RSZ_PEND),A
\tJR\tRSP_OK1

RSP_IO:
\tLD\tA,(RSZ_PEND)
\tOR\tA
\tJR\tZ,RIO_NORM
\tXOR\tA
\tLD\t(RSZ_PEND),A
\tLD\tDE,STR_RSZ
\tLD\tB,5
\tJP\tEMIT_IO_STR
RIO_NORM:
\tLD\tA,(IO_STAGE)
\tOR\tA
\tJR\tNZ,RIO_CHK_B
\tINC\tA
\tLD\t(IO_STAGE),A
\tLD\tDE,STR_PROMPT
\tLD\tB,25
\tXOR\tA
\tJP\tEMIT_IO_STR
RIO_CHK_B:
\tCP\t2
\tJR\tZ,RIO_IDLE_WAIT
\tCP\t4
\tJR\tZ,RIO_B1
\tCP\t3
\tJR\tZ,RIO_B2
\tLD\tA,(REQ_BUF + 1)
\tLD\tB,A
\tOR\tA
\tJR\tZ,EMIT_IO_STR
\t; Check atomic Home SS3 (1BH,'O','H') or End CSI (1BH,'[','4','~')
\tLD\tHL,REQ_BUF + 2
\tCP\t3
\tJR\tNZ,RIO_CHK_END
\tLD\tDE,SEQ_HOME
\tCALL\tCMP_MEM
\tJR\tNZ,RIO_ECHO
\tLD\tDE,STR_HOME_OK
\tLD\tB,4
\tXOR\tA
\tJR\tEMIT_IO_STR
RIO_CHK_END:
\tCP\t4
\tJR\tNZ,RIO_ECHO
\tLD\tDE,SEQ_END
\tCALL\tCMP_MEM
\tJR\tNZ,RIO_ECHO
\tLD\tDE,STR_END_OK
\tLD\tB,4
\tXOR\tA
\tJR\tEMIT_IO_STR
RIO_ECHO:
\tLD\tA,(REQ_BUF + 1)
\tLD\tB,A
\tLD\tDE,REQ_BUF + 2
\tPUSH\tBC
\tPUSH\tDE
RIO_SCN:\tLD\tA,(DE)
\tCP\t0DH
\tJR\tNZ,RIO_SNX
\tLD\tA,2
\tLD\t(IO_STAGE),A
RIO_SNX:\tINC\tDE
\tDJNZ\tRIO_SCN
\tPOP\tDE
\tPOP\tBC
\tXOR\tA
\tJR\tEMIT_IO_STR
RIO_IDLE_WAIT:
\t; Emit one empty idle poll (rx=0, flags=0) to exercise IDLE_WAIT_KBD
\tLD\tA,4
\tLD\t(IO_STAGE),A
\tLD\tB,0
\tXOR\tA
\tJR\tEMIT_IO_STR
RIO_B1:
\tLD\tA,3
\tLD\t(IO_STAGE),A
\tLD\tDE,STR_BURST1
\tLD\tA,1
\tLD\tB,21
\tJR\tEMIT_IO_STR
RIO_B2:
\tLD\tA,1
\tLD\t(IO_STAGE),A
\tLD\tDE,STR_BURST2
\tXOR\tA
\tLD\tB,STR_BURST2_END - STR_BURST2
EMIT_IO_STR:
\tPUSH\tDE
\tPUSH\tAF
\tPUSH\tBC
\tLD\tA,B
\tADD\tA,3
\tLD\tB,A
\tCALL\tEMIT_HDR
\tPOP\tBC
\tCALL\tEMIT_STX
\tXOR\tA
\tCALL\tPUT_CK
\tPOP\tAF
\tCALL\tPUT_CK
\tLD\tA,B
\tCALL\tPUT_CK
\tPOP\tDE
\tLD\tA,B
\tOR\tA
\tCALL\tNZ,PUT_MEM
\tJR\tFINISH_PKT

BUILD_1B:
\tPUSH\tAF
\tLD\tB,1
\tCALL\tEMIT_HDR
\tCALL\tEMIT_STX
\tPOP\tAF
\tCALL\tPUT_CK
FINISH_PKT:
\tLD\tA,3
\tCALL\tPUT_CK
\tLD\tA,C
\tNEG
\tCALL\tPUT_RAW
\tLD\tA,4
\tCALL\tPUT_RAW
\tLD\tDE,RX_BUF
\tOR\tA
\tSBC\tHL,DE
\tLD\tA,L
\tLD\t(RX_LEN),A
\tRET

EMIT_HDR:
\tLD\tHL,RX_BUF
\tLD\t(RX_PTR),HL
\tLD\tC,0
\tLD\tA,1
\tCALL\tPUT_CK
\tLD\tA,81H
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
\tJR\tPUT_RAW

EMIT_STX:
\tLD\tC,0
\tLD\tA,2
\tJR\tPUT_CK

PUT_MEM:
\tLD\tA,(DE)
\tINC\tDE
\tCALL\tPUT_CK
\tDJNZ\tPUT_MEM
\tRET

PUT_CK:
\tPUSH\tAF
\tADD\tA,C
\tLD\tC,A
\tPOP\tAF
PUT_RAW:
\tLD\t(HL),A
\tINC\tHL
\tRET

Q_ONE:
\tLD\tHL,RX_BUF
\tLD\t(RX_PTR),HL
\tLD\t(HL),A
\tLD\tA,1
\tLD\t(RX_LEN),A
\tRET

DAT_PROBE:
\tDB\t0,'T','M',1,0,1,1
STR_USER:
\tDB\t"alice"
STR_PASS:
\tDB\t"s3cr3t"
STR_PROMPT:
\tDB\t1BH,"]0;alice@pc: ~/w",07H,"alice$ "
STR_BURST1:
\tDB\t0DH,0AH,"HI_TERM",0DH,0AH,"C1",0DH,0AH,1BH,"]2;TI"
STR_BURST2:
\tDB\t"TLE",1BH,5CH,1BH,"[?1049h",1BH,"[1;1H",1BH,"[>c"
\tDB\t1BH,"[?25lC2",1BH,"[?1049l",1BH,"[>4;m",1BH,"[?25h"
\tDB\t0DH,0AH,"alice$ "
STR_BURST2_END:
STR_RSZ:
\tDB\t"[RSZ]"
STR_XTERM:
\tDB\t"xterm"
SEQ_HOME:
\tDB\t1BH,"OH"
SEQ_END:
\tDB\t1BH,"[4~"
STR_HOME_OK:
\tDB\t"[HM]"
STR_END_OK:
\tDB\t"[EN]"

ST:\tDB\t0
HCNT:\tDB\t0
BCNT:\tDB\t0
PEND:\tDB\t0
REQ_FNC:\tDB\t0
REQ_LEN:\tDB\t0
IO_STAGE:\tDB\t0
RSZ_PEND:\tDB\t0
RX_LEN:\tDB\t0
RX_PTR:\tDW\tRX_BUF
REQ_PTR:\tDW\tREQ_BUF
RES_END:
REQ_BUF\tEQU\tRES_END
RX_BUF\tEQU\tREQ_BUF + 128
\tDEPHASE
"""


def main():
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
    os.makedirs(img_dir, exist_ok=True)
    img = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.exists(img):
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)
    if os.path.getsize(img) < 64 * 1024 * 1024:
        os.truncate(img, 64 * 1024 * 1024)

    for p, nm in [(emu, "rc2014"), (rom, "rom"), (cpmcp, "cpmcp"),
                  (cpmrm, "cpmrm"), (z80asm, "z88dk-z80asm")]:
        if not p or not os.path.exists(p):
            print(f"[-] Step 1: Missing dependency {nm}: {p}", flush=True)
            sys.exit(1)

    print("[*] Step 1: Assembling TERMSIM.COM and preparing disk image...",
          flush=True)
    tmp_dir = tempfile.mkdtemp(prefix="se_term_emu_")
    sim_asm = os.path.join(tmp_dir, "termsim.asm")
    sim_com = os.path.join(tmp_dir, "TERMSIM.COM")
    with open(sim_asm, "w") as f:
        f.write(build_termsim_asm())
    subprocess.run([z80asm, "-b", f"-o={sim_com}", sim_asm], check=True)
    sim_sz = os.path.getsize(sim_com)
    res_sz = sim_sz - 53
    if res_sz + 256 > 1792:
        print(f"[-] Step 1: TERMSIM too large (res={res_sz}+256 > 1792B)!",
              flush=True)
        sys.exit(1)

    cfg_path = os.path.join(tmp_dir, "PLUGIN.CFG")
    cfg = b"SLOT0=TERM.PRL,DYNAMIC\r\n"
    cfg += b"\x1a" * (256 - len(cfg))
    with open(cfg_path, "wb") as f:
        f.write(cfg)

    cpm_put(cpmrm, cpmcp, img, os.path.join(REPO_ROOT, "SE.COM"), "SE.COM")
    cpm_put(cpmrm, cpmcp, img,
            os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL")
    cpm_put(cpmrm, cpmcp, img,
            os.path.join(REPO_ROOT, "plugins", "TERM.PRL"), "TERM.PRL")
    cpm_put(cpmrm, cpmcp, img, cfg_path, "PLUGIN.CFG")
    cpm_put(cpmrm, cpmcp, img, sim_com, "TERMSIM.COM")
    print("[+] Step 1: TERMSIM.COM and TERM.PRL injected into disk image.",
          flush=True)

    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    proc = None
    try:
        print("[*] Step 2: Booting RomWBW, installing TERMSIM, launching SE...",
              flush=True)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)

        out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
        if b"Boot [H=Help]:" not in out:
            print(f"[-] Step 2: Boot timeout. Buffer: {repr(out[-300:])}",
                  flush=True)
            sys.exit(1)
        time.sleep(0.2)
        os.write(master, b"c\r")
        out = read_until(master, b"B>", timeout=20.0)
        if b"B>" not in out:
            print(f"[-] Step 2: CP/M timeout. Buffer: {repr(out[-300:])}",
                  flush=True)
            sys.exit(1)

        time.sleep(0.2)
        os.write(master, b"c:\r")
        read_until(master, b"C>", timeout=12.0)
        drain(master, 0.15, 0.4)
        os.write(master, b"TERMSIM\r")
        out = read_until(master, b"Plugin System", timeout=25.0)
        if b"TERMSIM_OK" not in out or b"Plugin System" not in out:
            print(f"[-] Step 2: TERMSIM / SE launch failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        drain(master, 0.25, 0.7)
        os.write(master, b"e")
        out = read_until(master, b"^K: Editor keys", timeout=15.0)
        if b"^K: Editor keys" not in out:
            print(f"[-] Step 2: Editor mode failed. Buffer: {repr(out[-300:])}",
                  flush=True)
            sys.exit(1)
        drain(master, 0.25, 0.7)
        print("[+] Step 2: TERMSIM installed and SE.COM entered editor mode.",
              flush=True)

        print("[*] Step 3: Launching DYNAMIC TERM.PRL via Ctrl+P...",
              flush=True)
        os.write(master, b"\x10")
        out = read_until(master, b"TERM", timeout=10.0)
        if b"TERM" not in out:
            print(f"[-] Step 3: TERM not in Plugin Manager. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        os.write(master, b"\r")
        out = read_until(master, b"Remote BASH Shell Login", timeout=12.0)
        if b"Remote BASH Shell Login" not in out:
            print(f"[-] Step 3: Login modal not displayed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        print("[+] Step 3: TERM.PRL probed host and rendered Login modal.",
              flush=True)

        print("[*] Step 4: Testing wrong password rejection and masked echo...",
              flush=True)
        os.write(master, b"alice\twrong\r")
        out = read_until(master, b"Authentication failed", timeout=10.0)
        if b"Authentication failed" not in out:
            print(f"[-] Step 4: Auth failure modal missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        if b"wrong" in out:
            print(f"[-] Step 4: Plaintext password leaked! "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        if b"*****" not in out:
            print(f"[-] Step 4: Masked '*' echo missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        os.write(master, b"\r")
        out = read_until(master, b"Remote BASH Shell Login", timeout=10.0)
        if b"Remote BASH Shell Login" not in out:
            print(f"[-] Step 4: Login retry modal missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        print("[+] Step 4: Wrong password rejected with masked '*' echo.",
              flush=True)

        print("[*] Step 5: Authenticating alice/s3cr3t and testing TERM_IO...",
              flush=True)
        os.write(master, b"alice\ts3cr3t\r")
        out = read_until(master, b"alice$ ", timeout=12.0)
        if b"alice$ " not in out:
            print(f"[-] Step 5: Remote BASH prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        if b"\x1b[?7h\x1b[0m\x1b[2J\x1b[H" not in out:
            print(f"[-] Step 5: DECAWM (?7h) auto-wrap enable missing on "
                  f"PTY entry. Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        if b"s3cr3t" in out:
            print(f"[-] Step 5: Plaintext password 's3cr3t' leaked! "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        if b"0;alice@pc" in out:
            print(f"[-] Step 5: OSC 0 window title leaked into prompt! "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)

        os.write(master, b"echo hi\r")
        out = read_until(master, b"alice$ ", timeout=12.0)
        exp_filt = (
            b"\x1b[1;1H\x1b[?25lC2"
            b"\x1b[?7h\x1b[0m\x1b[2J\x1b[H\x1b[?25h"
        )
        if (b"HI_TERM" not in out or
                b"C1" not in out or
                exp_filt not in out or
                b"TITLE" in out or b"2;TI" in out or
                b"1049" in out or b">c" in out or b"4;m" in out):
            print(f"[-] Step 5: Multi-chunk TERM_IO/xterm filter mismatch. "
                  f"Buffer: {repr(out[-400:])}", flush=True)
            sys.exit(1)
        drain(master, 0.2, 0.5)

        # Send Home (\x1bOH) and End (\x1b[4~) with inter-byte serial delay
        # and verify TERM.PRL coalesces each into ONE atomic TERM_IO packet
        for ch in (b"\x1b", b"O", b"H"):
            os.write(master, ch)
            time.sleep(0.001)
        out_hm = read_until(master, b"[HM]", timeout=10.0)
        if b"[HM]" not in out_hm:
            print(f"[-] Step 5: Home ESC sequence split/dropped! "
                  f"Buffer: {repr(out_hm[-300:])}", flush=True)
            sys.exit(1)
        drain(master, 0.15, 0.4)

        for ch in (b"\x1b", b"[", b"4", b"~"):
            os.write(master, ch)
            time.sleep(0.001)
        out_en = read_until(master, b"[EN]", timeout=10.0)
        if b"[EN]" not in out_en:
            print(f"[-] Step 5: End CSI sequence split/dropped! "
                  f"Buffer: {repr(out_en[-300:])}", flush=True)
            sys.exit(1)
        drain(master, 0.15, 0.4)

        # Zero-delay 220-byte paste burst (>2x MAX_TX_BURST=96) through 2KB
        # CON_RX_RING verifying 100% byte fidelity with zero dropped chars
        paste_seq = (
            b"PASTE00:"
            + b"".join(f"S{i:02d}_".encode("ascii") for i in range(52))
            + b"ENDP"
        )
        os.write(master, paste_seq)
        out_p = read_until(master, b"ENDP", timeout=15.0)
        if paste_seq not in out_p:
            print(f"[-] Step 5: 220B paste burst dropped/corrupted bytes! "
                  f"Got {len(out_p)}B: {repr(out_p[-300:])}", flush=True)
            sys.exit(1)
        drain(master, 0.15, 0.4)
        print("[+] Step 5: xterm TERM, MORE_DATA burst, atomic Home/End ESC, "
              "and 220B paste burst verified.", flush=True)

        print("[*] Step 6: Testing Ctrl+] escape menu ([R] resize, [Q] quit)"
              "...", flush=True)
        os.write(master, b"\x1d")
        out = read_until(master, b"Remote Terminal Menu", timeout=8.0)
        if b"Remote Terminal Menu" not in out:
            print(f"[-] Step 6: Ctrl+] escape menu missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        os.write(master, b"r")
        out = read_until(master, b"[RSZ]", timeout=8.0)
        if b"[RSZ]" not in out:
            print(f"[-] Step 6: TERM_RESIZE RPC not observed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)

        os.write(master, b"\x1d")
        out = read_until(master, b"Remote Terminal Menu", timeout=8.0)
        if b"Remote Terminal Menu" not in out:
            print(f"[-] Step 6: Second Ctrl+] menu missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        os.write(master, b"q")
        out = read_until(master, b"^K: Editor keys", timeout=12.0)
        if (b"^K: Editor keys" not in out
                or b"\x1b[?1l\x1b>\x1b[r\x1b[?7h" not in out
                or b"1049l" in out):
            print(f"[-] Step 6: Clean return / VT100 reset invalid. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            sys.exit(1)
        print("[+] Step 6: Ctrl+] resize, VT100 DECCKM/DECKPNM/DECSTBM reset "
              "(no ?1049l), and SE.COM return OK.", flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All TERM.PRL Emulator tests PASSED in {elapsed:.2f}s!",
              flush=True)
    finally:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
        try:
            os.close(master)
        except OSError:
            pass
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
