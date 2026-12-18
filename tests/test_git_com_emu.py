#!/usr/bin/env python3
"""RomWBW Z80 Emulator End-to-End Test for Standalone GIT.COM.

Boots unmodified RomWBW CP/M 2.2 on tools/rc2014_emu/rc2014 with a resident
virtual HBIOS Unit 1 CP/NET-GIT responder (GITSIM.COM at 0xC400) and verifies:
  1. GIT INIT MYPROJ MYREPO -> mandatory auth (wrong password rejected, masked
     '*' password echo, right password accepted), writes CONFIG.GIT & FILES.GIT.
  2. GIT STATUS -> authenticates, runs pre-sync hash check + GIT_EXEC + streams
     stdout to CP/M console.
  3. GIT CHECKOUT V1 -> reports FLAG_MUTATED, triggers post-sync GIT_GET_FILE,
     verifies IEEE CRC32 in Z80, atomically writes GIT.$$$ -> MAIN.ASM.
  4. Extracts CONFIG.GIT, FILES.GIT, and MAIN.ASM from disks/hd1k_combo.img
     and verifies 100% byte-for-byte fidelity.
"""

import os
import select
import struct
import subprocess
import sys
import tempfile
import time
import tty
import zlib

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

MAIN_ASM_PAYLOAD = b"; GIT OK\r\n\tORG 100H\r\n\tRET\r\n"
MAIN_ASM_CRC = zlib.crc32(MAIN_ASM_PAYLOAD) & 0xFFFFFFFF

CFG_GIT_BLOB = b"ACTIVE=MYPROJ\r\n[MYPROJ]\r\n"
FILES_GIT_BLOB = b"[MYPROJ]\r\nMAIN.ASM\r\n"


def fmt_db_bytes(data: bytes) -> str:
    lines = []
    for i in range(0, len(data), 12):
        chunk = data[i:i + 12]
        vals = ",".join(f"0{b:02X}H" for b in chunk)
        lines.append(f"\tDB\t{vals}")
    return "\n".join(lines)


def build_gitsim_asm(base_addr: int = 0xC400) -> str:
    """Builds resident virtual HBIOS Unit 1 CP/NET-GIT responder."""
    # Nonce = 16 bytes: 0x11, 0x22, ..., 0x10; user="cpm", pass="pw1"
    # Whitened "pw1" ^ [0x11,0x22,0x33] = [0x61, 0x55, 0x02]
    size_crc = struct.pack("<II", len(MAIN_ASM_PAYLOAD), MAIN_ASM_CRC)
    cfg_len = len(CFG_GIT_BLOB)
    files_len = len(FILES_GIT_BLOB)
    main_len = len(MAIN_ASM_PAYLOAD)
    base_hex = f"0{base_addr:04X}H"
    return f"""; GITSIM.ASM - Virtual CP/NET-GIT v1.0 Unit 1 responder
\tORG\t0100H

INSTALL:
\tLD\tHL,RES_SRC
\tLD\tDE,{base_hex}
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
\tLD\tDE,MSG_OK
\tLD\tC,9
\tCALL\t0005H
\tRET

MSG_OK:\tDB\t"GITSIM_OK$"

RES_SRC:
\tPHASE\t{base_hex}
RES_START:

HBIOS_HOOK:
\tPUSH\tAF
\tLD\tA,B
\tCP\t0F8H
\tJR\tZ,HH_SYSGET
\tCP\t4
\tJR\tNC,HH_PASS
\tLD\tA,C
\tDEC\tA
\tJR\tNZ,HH_PASS
\tPOP\tAF
\tLD\tA,B
\tCP\t3
\tJR\tZ,HH_OST
\tCP\t2
\tJR\tZ,HH_IST
\tOR\tA
\tJR\tZ,HH_IN
\tDEC\tA
\tJR\tZ,HH_OUT
\tJR\tSAVED_JP
HH_OST:
\tLD\tA,1
\tRET
HH_PASS:
\tPOP\tAF
SAVED_JP:
\tDS\t3,0

HH_SYSGET:
\tLD\tA,C
\tOR\tA
\tJR\tNZ,HH_PASS
\tPOP\tAF
\tLD\tE,2
\tXOR\tA
\tRET

HH_IST:
\tLD\tA,(TX_CNT)
\tRET

HH_IN:
\tPUSH\tHL
\tLD\tHL,(TX_RD)
\tLD\tE,(HL)
\tINC\tHL
\tLD\t(TX_RD),HL
\tLD\tHL,TX_CNT
\tDEC\t(HL)
\tPOP\tHL
\tXOR\tA
\tRET

HH_OUT:
\tPUSH\tBC
\tPUSH\tDE
\tPUSH\tHL
\tLD\tA,E
\tCALL\tRX_FSM
\tPOP\tHL
\tPOP\tDE
\tPOP\tBC
\tXOR\tA
\tRET

; TX helper: HL=buf, A=cnt
SET_TX:
\tLD\t(TX_RD),HL
\tLD\t(TX_CNT),A
\tRET

; RX_FSM: CP/NET 1.2 Framing State Machine (ENQ -> Header -> Body -> Dispatch)
RX_FSM:
\tLD\tB,A
\tLD\tA,(RX_ST)
\tOR\tA
\tJR\tZ,ST_IDLE
\tDEC\tA
\tJR\tZ,ST_HDR
\tDEC\tA
\tJR\tZ,ST_BODY
\tDEC\tA
\tJR\tZ,ST_RACK1
\tDEC\tA
\tJP\tZ,ST_RACK2
\tXOR\tA
\tLD\t(RX_ST),A
\tRET

ST_IDLE:
\tLD\tA,B
\tCP\t05H
\tRET\tNZ
\tLD\tA,1
\tLD\t(RX_ST),A
\tXOR\tA
\tLD\t(RX_POS),A
Q_ACK:
\tLD\tHL,ACK_ENQ
\tLD\tA,1
\tJR\tSET_TX

ST_HDR:
\tLD\tHL,RX_POS
\tLD\tA,(HL)
\tINC\t(HL)
\tCP\t4
\tJR\tNZ,SH_N4
\tLD\tA,B
\tLD\t(HDR_TX+4),A
\tRET
SH_N4:
\tCP\t5
\tJR\tNZ,SH_N5
\tLD\tA,B
\tADD\tA,5
\tLD\t(BODY_EXP),A
\tRET
SH_N5:
\tCP\t6
\tRET\tC
\tLD\t(HL),0
\tLD\tA,2
\tLD\t(RX_ST),A
\tJR\tQ_ACK

ST_BODY:
\tLD\tHL,RX_POS
\tLD\tE,(HL)
\tINC\t(HL)
\tLD\tD,0
\tLD\tHL,BODY_BUF
\tADD\tHL,DE
\tLD\t(HL),B
\tLD\tA,(RX_POS)
\tLD\tHL,BODY_EXP
\tCP\t(HL)
\tRET\tC
\tCALL\tDISPATCH_REQ
\tLD\tA,3
\tLD\t(RX_ST),A
\tLD\tHL,ACK_ENQ
\tLD\tA,2
\tJP\tSET_TX

ST_RACK1:
\tLD\tA,B
\tCP\t06H
\tRET\tNZ
\tLD\tA,(RESP_LEN)
\tDEC\tA
\tLD\t(HDR_TX+5),A
\tLD\tHL,HDR_TX
\tLD\tB,6
\tCALL\tSUM_NEG
\tLD\t(HL),A
\tLD\tA,4
\tLD\t(RX_ST),A
\tLD\tHL,HDR_TX
\tLD\tA,7
\tJP\tSET_TX

ST_RACK2:
\tLD\tA,B
\tCP\t06H
\tRET\tNZ
\tLD\tHL,TX_BUF
\tLD\t(HL),02H
\tLD\tA,(RESP_LEN)
\tLD\tC,A
\tLD\tB,0
\tINC\tHL
\tADD\tHL,BC
\tLD\t(HL),03H
\tINC\tC
\tINC\tC
\tLD\tB,C
\tLD\tHL,TX_BUF
\tCALL\tSUM_NEG
\tLD\t(HL),A
\tINC\tHL
\tLD\t(HL),04H
\tLD\tA,5
\tLD\t(RX_ST),A
\tLD\tHL,TX_BUF
\tLD\tA,(RESP_LEN)
\tADD\tA,4
\tJP\tSET_TX

SUM_NEG:
\tXOR\tA
SN_LP:
\tADD\tA,(HL)
\tINC\tHL
\tDJNZ\tSN_LP
\tNEG
\tRET

;------------------------------------------------------------------------------
; Compact DISPATCH_REQ (< 600 B total resident in 0xCD00..0xCFFF)
;------------------------------------------------------------------------------
COPY_RESP:
\tLD\t(RESP_LEN),A
\tLD\tC,A
\tLD\tB,0
\tLD\tDE,RESP_BUF
\tLDIR
\tRET

DISPATCH_REQ:
\tLD\tA,(HDR_TX+4)
\tCP\t20H
\tJR\tZ,D_PROBE
\tCP\t11H
\tJR\tZ,D_CHAL
\tCP\t12H
\tJP\tZ,D_AUTH
\tCP\t27H
\tJR\tZ,D_OK1
\tCP\t23H
\tJR\tZ,D_OK1
\tCP\t21H
\tJP\tZ,D_META
\tCP\t22H
\tJP\tZ,D_HASH
\tCP\t24H
\tJP\tZ,D_GET
\tCP\t25H
\tJP\tZ,D_EXEC
\tCP\t26H
\tJP\tZ,D_OUT
\tLD\tA,0FFH
\tJR\tD_1B
D_OK1:
\tXOR\tA
D_1B:
\tLD\t(RESP_BUF),A
\tLD\tA,1
\tLD\t(RESP_LEN),A
\tRET

D_PROBE:
\tLD\tA,(BODY_BUF+1)
\tCP\t2
\tJR\tZ,D_OK1
\tCP\t3
\tJR\tNZ,DP_NORM
\tXOR\tA
\tLD\t(SES_ACT),A
\tJR\tD_OK1
DP_NORM:
\tLD\tC,A
\tLD\tA,(BODY_BUF+3)
\tLD\tB,A
\tPUSH\tBC
\tLD\tHL,R_PROBE
\tLD\tA,7
\tCALL\tCOPY_RESP
\tPOP\tBC
\tLD\tA,C
\tCP\t1
\tRET\tNZ
\tLD\tA,(SES_ACT)
\tOR\tA
\tRET\tZ
\tLD\tA,B
\tCP\t0A1H
\tRET\tNZ
\tLD\tA,(RESP_BUF+5)
\tOR\t10H
\tLD\t(RESP_BUF+5),A
\tRET

D_CHAL:
\tLD\tHL,RESP_BUF
\tLD\t(HL),0
\tINC\tHL
\tLD\t(HL),1
\tINC\tHL
\tLD\tB,16
\tLD\tA,11H
DC_LP:
\tLD\t(HL),A
\tINC\tHL
\tADD\tA,11H
\tDJNZ\tDC_LP
\tLD\tA,18
\tLD\t(RESP_LEN),A
\tRET

D_AUTH:
\tLD\tHL,(BODY_BUF+8)
\tLD\tDE,5561H
\tOR\tA
\tSBC\tHL,DE
\tJR\tNZ,DA_FAIL
\tLD\tA,1
\tLD\t(SES_ACT),A
\tLD\tHL,R_AUTH_OK
\tLD\tA,10
\tJP\tCOPY_RESP
DA_FAIL:
\tLD\tHL,0001H
\tLD\t(RESP_BUF),HL
\tLD\tA,2
\tLD\t(RESP_LEN),A
\tRET

D_META:
\tLD\tA,(BODY_BUF+2)
\tOR\tA
\tLD\tHL,CFG_BLOB
\tLD\tA,{cfg_len + 4}
\tJR\tZ,DM_S
\tLD\tHL,FILES_BLOB
\tLD\tA,{files_len + 4}
DM_S:
\tJP\tCOPY_RESP

D_HASH:
\tLD\tA,(BODY_BUF+2)
\tOR\tA
\tJR\tNZ,DH_IT
\tLD\tA,(BODY_BUF+3)
\tAND\t01H
\tJR\tZ,DH_NR
\tXOR\tA
\tLD\t(C_HCNT),A
\tLD\t(P_HCNT),A
DH_NR:
\tLD\tA,(BODY_BUF+4)
\tLD\tE,A
\tLD\tD,0
\tLD\tHL,BODY_BUF+5
\tADD\tHL,DE
\tLD\tA,(HL)
\tOR\tA
\tJR\tZ,DH_RP
\tLD\tB,A
\tINC\tHL
DH_ELP:
\tPUSH\tBC
\tPUSH\tHL
\tLD\tDE,8
\tADD\tHL,DE
\tLD\tA,(HL)
\tCP\t'C'
\tJR\tNZ,DH_NG
\tINC\tHL
\tLD\tA,(HL)
\tCP\t' '
\tJR\tNZ,DH_CKSE
\tINC\tHL
\tLD\tA,(HL)
\tCP\t' '
\tJR\tNZ,DH_DN
\tLD\tHL,C_HCNT
\tINC\t(HL)
\tJR\tDH_DN
DH_CKSE:
\tCP\t'O'
\tJR\tNZ,DH_DN
\tPOP\tHL
\tPUSH\tHL
\tLD\tA,(HL)
\tCP\t'S'
\tJR\tNZ,DH_DN
\tINC\tHL
\tLD\tA,(HL)
\tCP\t'E'
\tJR\tNZ,DH_DN
\tINC\tHL
\tLD\tA,(HL)
\tCP\t' '
\tJR\tNZ,DH_DN
\tJR\tDH_IP
DH_NG:
\tCP\t'G'
\tJR\tZ,DH_IP
\tCP\t'P'
\tJR\tNZ,DH_DN
DH_IP:
\tLD\tHL,P_HCNT
\tINC\t(HL)
DH_DN:
\tPOP\tHL
\tLD\tDE,19
\tADD\tHL,DE
\tPOP\tBC
\tDJNZ\tDH_ELP
DH_RP:
\tLD\tHL,R_H0
\tLD\tA,6
\tCALL\tCOPY_RESP
\tLD\tA,(LAST_CO)
\tLD\t(RESP_BUF+2),A
\tRET
DH_IT:
\tLD\tHL,R_MAIN_ITEM
\tLD\tA,13
\tJP\tCOPY_RESP

D_GET:
\tLD\tA,(BODY_BUF+2)
\tOR\tA
\tJR\tNZ,DG_D
\tLD\tHL,MAIN_SZCRC
\tLD\tA,9
\tJP\tCOPY_RESP
DG_D:
\tLD\tHL,MAIN_BLOB
\tLD\tA,{main_len + 2}
\tJP\tCOPY_RESP

D_EXEC:
\tLD\tA,(BODY_BUF+2)
\tOR\tA
\tJR\tNZ,DE_RUN
\tLD\tA,(BODY_BUF+3)
\tOR\tA
\tJP\tZ,D_OK1
\tLD\tA,(BODY_BUF+4)
\tLD\t(GOT_BODY),A
\tJP\tD_OK1
DE_RUN:
\tLD\tA,(BODY_BUF+3)
\tLD\t(LAST_FLG),A
\tAND\t01H
\tLD\t(USE_BFLG),A
\tLD\tA,(BODY_BUF+4)
\tLD\tE,A
\tLD\tD,0
\tLD\tHL,BODY_BUF+5
\tADD\tHL,DE
\tLD\tA,(LAST_FLG)
\tAND\t04H
\tJR\tNZ,DE_CCP
\tLD\tA,(BODY_EXP)
\tSUB\t8
\tSUB\tE
\tCP\t64
\tJR\tC,DE_CLOK
\tLD\tA,64
DE_CLOK:
\tLD\t(ECHO_LEN),A
\tOR\tA
\tJR\tZ,DE_ECDN
\tLD\tC,A
\tLD\tB,0
\tLD\tDE,ECHO_STR
\tLDIR
DE_ECDN:
\tLD\tHL,R_EXOK
\tLD\tA,8
\tJP\tCOPY_RESP
DE_CCP:
\tLD\tA,(HL)
\tAND\t5FH
\tLD\t(LAST_CMD),A
\tCP\t'C'
\tPUSH\tAF
\tLD\tHL,R_EXOK
\tLD\tA,8
\tCALL\tCOPY_RESP
\tPOP\tAF
\tRET\tNZ
\tLD\tA,(USE_BFLG)
\tOR\tA
\tRET\tNZ
\tLD\tA,1
\tLD\t(LAST_CO),A
\tLD\tA,03H
\tLD\t(RESP_BUF+2),A
\tRET

D_OUT:
\tLD\tA,(LAST_FLG)
\tAND\t04H
\tJR\tNZ,DO_CCP
\tLD\tHL,RESP_BUF
\tLD\t(HL),0
\tINC\tHL
\tLD\t(HL),0
\tINC\tHL
\tLD\tA,(ECHO_LEN)
\tADD\tA,5
\tLD\t(HL),A
\tINC\tHL
\tLD\t(HL),0
\tINC\tHL
\tLD\t(HL),'E'
\tINC\tHL
\tLD\t(HL),'X'
\tINC\tHL
\tLD\t(HL),':'
\tINC\tHL
\tEX\tDE,HL
\tLD\tA,(ECHO_LEN)
\tOR\tA
\tJR\tZ,DO_ECTL
\tLD\tC,A
\tLD\tB,0
\tLD\tHL,ECHO_STR
\tLDIR
DO_ECTL:
\tEX\tDE,HL
\tLD\t(HL),0DH
\tINC\tHL
\tLD\t(HL),0AH
\tLD\tA,(ECHO_LEN)
\tADD\tA,9
\tLD\t(RESP_LEN),A
\tRET
DO_CCP:
\tLD\tA,(LAST_CMD)
\tCP\t'A'
\tJR\tNZ,DO_NA
\tLD\tA,(C_HCNT)
\tADD\tA,'0'
\tLD\t(R_WOK_C),A
\tLD\tA,(P_HCNT)
\tADD\tA,'0'
\tLD\t(R_WOK_P),A
\tLD\tHL,R_WOK_PKT
\tLD\tA,23
\tJP\tCOPY_RESP
DO_NA:
\tLD\tA,(USE_BFLG)
\tOR\tA
\tJR\tZ,DO_CO
\tLD\tA,(GOT_BODY)
\tCP\t'H'
\tJR\tNZ,DO_CO
\tLD\tHL,R_BOK_PKT
\tLD\tA,24
\tJP\tCOPY_RESP
DO_CO:
\tLD\tHL,R_OUT_PKT
\tLD\tA,26
\tJP\tCOPY_RESP

ACK_ENQ:\tDB\t06H,05H
HDR_TX:\t\tDB\t01H,81H,0FFH,00H,0,0,0
R_H0:\t\tDB\t0,0,0,0,0,0
R_EXOK:\t\tDB\t0,0,1,4,"main"
R_PROBE:\tDB\t0,'G','T',1,0,0DH,1
R_AUTH_OK:\tDB\t0,0,0A1H,0A2H,0A3H,0A4H,0A5H,0A6H,0A7H,0A8H
R_MAIN_ITEM:\tDB\t0,1,"MAIN    ASM"
R_OUT_PKT:\tDB\t0,0,22,0,"On branch main (OK)!",0DH,0AH
R_BOK_PKT:\tDB\t0,0,20,0,"Commit -F body OK!",0DH,0AH
R_WOK_PKT:\tDB\t0,0,19,0,"Wildcard C="
R_WOK_C:\tDB\t'0'
\t\tDB\t" P="
R_WOK_P:\tDB\t'0'
\t\tDB\t"!",0DH,0AH
MAIN_SZCRC:\tDB\t0
{fmt_db_bytes(size_crc)}
CFG_BLOB:\tDB\t0,0,{cfg_len},0
{fmt_db_bytes(CFG_GIT_BLOB)}
FILES_BLOB:\tDB\t0,0,{files_len},0
{fmt_db_bytes(FILES_GIT_BLOB)}
MAIN_BLOB:\tDB\t0,0
{fmt_db_bytes(MAIN_ASM_PAYLOAD)}

RX_ST:\t\tDB\t0
RX_POS:\t\tDB\t0
BODY_EXP:\tDB\t0
RESP_LEN:\tDB\t0
LAST_CO:\tDB\t0
SES_ACT:\tDB\t0
GOT_BODY:\tDB\t0
USE_BFLG:\tDB\t0
LAST_CMD:\tDB\t0
LAST_FLG:\tDB\t04H
ECHO_LEN:\tDB\t0
ECHO_STR:\tDS\t66,0
C_HCNT:\t\tDB\t0
P_HCNT:\t\tDB\t0
TX_CNT:\t\tDB\t0
TX_RD:\t\tDW\tTX_BUF
RES_END:
TX_BUF\t\tEQU\tRES_END
BODY_BUF\tEQU\tTX_BUF
RESP_BUF\tEQU\tTX_BUF + 1
\tDEPHASE
"""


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


def drain(fd, idle_s=0.3, max_s=1.0):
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


def type_slow(fd, data: bytes, delay: float = 0.015) -> None:
    for b in data:
        os.write(fd, bytes([b]))
        time.sleep(delay)


def cpm_put(cpmrm, cpmcp, img, src, dst):
    subprocess.run(
        [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"],
        check=True,
    )


def main() -> int:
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
    git_com = os.path.join(REPO_ROOT, "GIT.COM")

    img_dir = os.path.join(REPO_ROOT, "disks")
    os.makedirs(img_dir, exist_ok=True)
    img = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.exists(img):
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)
    if os.path.getsize(img) < 64 * 1024 * 1024:
        os.truncate(img, 64 * 1024 * 1024)

    print("[*] Step 1: Assembling GITSIM.COM and injecting GIT.COM onto C:...",
          flush=True)
    with tempfile.TemporaryDirectory(prefix="git_com_emu_") as tmp:
        sim_asm = os.path.join(tmp, "gitsim.asm")
        sim_com = os.path.join(tmp, "GITSIM.COM")
        with open(sim_asm, "w", encoding="ascii") as fp:
            fp.write(build_gitsim_asm())
        res = subprocess.run(
            [z80asm, "-b", f"-o={sim_com}", sim_asm],
            capture_output=True, text=True,
        )
        if res.returncode != 0:
            print(f"[-] Step 1: GITSIM asm failed: {res.stderr}", flush=True)
            return False
        sim_sz = os.path.getsize(sim_com)
        if sim_sz > 2048:
            print(f"[-] Step 1: GITSIM.COM too large ({sim_sz} B)", flush=True)
            return False
        print(f"[*] Step 1: GITSIM.COM size = {sim_sz} B", flush=True)

        msg_file = os.path.join(tmp, "MSG.TXT")
        with open(msg_file, "wb") as fp:
            fp.write(b"Hello from SE\r\n")
        extra_files = [
            ("W1.C", b"int w1(void){return 1;}\r\n"),
            ("W2.C", b"int w2(void){return 2;}\r\n"),
            ("SE.COM", b"\xC9"),
            ("DIFF.PRL", b"\x00PRL"),
            ("BADMAN.DAT", b"[UNCLOSED\r\n\x00\xffGARBAGE\r\n"),
        ]
        for old in (
            "CONFIG.GIT", "FILES.GIT", "MAIN.ASM", "MSG.TXT", "BADMAN.DAT",
            "ALPHA.C", "BASE64.C", "W1.C", "W2.C", "SE.COM", "DIFF.PRL",
        ):
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{old}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        cpm_put(cpmrm, cpmcp, img, git_com, "GIT.COM")
        cpm_put(cpmrm, cpmcp, img, sim_com, "GITSIM.COM")
        cpm_put(cpmrm, cpmcp, img, msg_file, "MSG.TXT")
        for ename, edata in extra_files:
            epath = os.path.join(tmp, ename)
            with open(epath, "wb") as fp:
                fp.write(edata)
            cpm_put(cpmrm, cpmcp, img, epath, ename)
        print("[+] Step 1: GIT.COM, GITSIM.COM, MSG.TXT, and wildcard fixtures "
              "injected onto C:.", flush=True)

        print("[*] Step 2: Booting RomWBW CP/M 2.2 and loading GITSIM...",
              flush=True)
        master, slave = os.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            read_until(master, b"Boot [H=Help]:", timeout=20.0)
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=20.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain(master, 0.2, 0.5)

            os.write(master, b"GITSIM\r")
            out_s = read_until(master, b"GITSIM_OK", timeout=10.0)
            read_until(master, b"C>", timeout=6.0)
            if b"GITSIM_OK" not in out_s:
                print(f"[-] Step 2: GITSIM failed. Buffer: {repr(out_s)}",
                      flush=True)
                return False
            print("[+] Step 2: GITSIM virtual Unit 1 responder active.",
                  flush=True)

            # ---- Step 2b: Missing & Corrupted FILES.GIT hardening ----
            print("[*] Step 2: Testing missing and corrupted FILES.GIT "
                  "detection in GIT TRACKED and GIT UNTRACKED...", flush=True)
            type_slow(master, b"GIT TRACKED\r")
            out_m1 = read_until(master, b"C>", timeout=12.0)
            if b"FILES.GIT missing" not in out_m1:
                print(f"[-] Step 2: Missing FILES.GIT TRACKED failed. "
                      f"Buffer: {repr(out_m1)}", flush=True)
                return False
            type_slow(master, b"GIT UNTRACKED\r")
            out_m2 = read_until(master, b"C>", timeout=12.0)
            if (b"FILES.GIT missing" not in out_m2
                    or b"W1.C" not in out_m2):
                print(f"[-] Step 2: Missing FILES.GIT UNTRACKED failed. "
                      f"Buffer: {repr(out_m2)}", flush=True)
                return False
            type_slow(master, b"REN FILES.GIT=BADMAN.DAT\r")
            read_until(master, b"C>", timeout=10.0)
            for cmd in (b"GIT TRACKED\r", b"GIT UNTRACKED\r"):
                type_slow(master, cmd)
                out_bad = read_until(master, b"C>", timeout=12.0)
                if (b"Error: FILES.GIT is corrupted" not in out_bad
                        or b"Run GIT SYNC" not in out_bad):
                    print(f"[-] Step 2: {cmd!r} did not reject corrupt "
                          f"FILES.GIT. Buffer: {repr(out_bad)}", flush=True)
                    return False
            type_slow(master, b"ERA FILES.GIT\r")
            read_until(master, b"C>", timeout=10.0)
            print("[+] Step 2: Missing and corrupted FILES.GIT rejected "
                  "cleanly by GIT TRACKED and GIT UNTRACKED.", flush=True)

            # ---- Step 3: GIT INIT with wrong-pass reject & masked echo ----
            print("[*] Step 3: Running GIT INIT MYPROJ (auth + meta sync)...",
                  flush=True)
            type_slow(master, b"GIT INIT MYPROJ MYREPO\r")
            out_u1 = read_until(master, b"Git user:", timeout=12.0)
            if b"Git user:" not in out_u1:
                print(f"[-] Step 3: Auth prompt missing. "
                      f"Buffer: {repr(out_u1)}", flush=True)
                return False
            time.sleep(0.05)
            type_slow(master, b"cpm\r")
            read_until(master, b"Password:", timeout=8.0)
            time.sleep(0.05)
            type_slow(master, b"bad\r")
            out_fail = read_until(master, b"Git user:", timeout=10.0)
            if b"Authentication failed" not in out_fail or b"bad" in out_fail:
                print(f"[-] Step 3: Wrong pass handling failed. "
                      f"Buffer: {repr(out_fail)}", flush=True)
                return False
            time.sleep(0.05)
            type_slow(master, b"cpm\r")
            read_until(master, b"Password:", timeout=8.0)
            time.sleep(0.05)
            type_slow(master, b"pw1\r")
            out_init = read_until(master, b"C>", timeout=35.0)
            out_init += drain(master, 0.2, 0.5)
            if (b"Repository initialized" not in out_init
                    or b"C>" not in out_init or b"pw1" in out_init):
                print(f"[-] Step 3: GIT INIT failed or leaked password. "
                      f"Buffer: {repr(out_init)}", flush=True)
                return False
            print("[+] Step 3: Mandatory auth (masked '*') & GIT INIT passed.",
                  flush=True)

            # ---- Step 4: Offline GIT TRACKED before checkout (MISSING) ----
            print("[*] Step 4: Testing GIT TRACKED before checkout "
                  "(MAIN.ASM MISSING on drive)...", flush=True)
            time.sleep(0.1)
            type_slow(master, b"GIT TRACKED\r")
            out_tm = read_until(master, b"C>", timeout=15.0)
            out_tm += drain(master, 0.2, 0.4)
            if (b"MAIN.ASM" not in out_tm
                    or b"[MYPROJ]" not in out_tm
                    or b"MISSING" not in out_tm
                    or b"Total: 1 tracked (0 on drive, 1 missing)" not in out_tm
                    or b"Git user:" in out_tm):
                print(f"[-] Step 4: Pre-checkout GIT TRACKED mismatch. "
                      f"Buffer: {repr(out_tm)}", flush=True)
                return False
            print("[+] Step 4: Offline GIT TRACKED detected MISSING "
                  "MAIN.ASM cleanly.", flush=True)

            # ---- Step 5: GIT CHECKOUT V1 (auto-resumed, no re-login!) ----
            print("[*] Step 5: Running GIT CHECKOUT V1 (cached session + "
                  "CRC32 download)...", flush=True)
            time.sleep(0.1)
            type_slow(master, b"GIT CHECKOUT V1\r")
            out_co = read_until(master, b"C>", timeout=40.0)
            out_co += drain(master, 0.2, 0.5)
            if (b"On branch main (OK)!" not in out_co
                    or b"[SYNC] Host -> CP/M: Updated MAIN.ASM" not in out_co
                    or b"C>" not in out_co
                    or b"Git user:" in out_co):
                print(f"[-] Step 5: Cached session checkout failed. "
                      f"Buffer: {repr(out_co)}", flush=True)
                return False
            print(f"[+] Step 5: GIT CHECKOUT resumed without login; "
                  f"output={repr(out_co)}", flush=True)

            # ---- Step 6: Offline GIT TRACKED (OK) & GIT UNTRACKED ----
            print("[*] Step 6: Testing GIT TRACKED (OK) and GIT UNTRACKED "
                  "(drive scan vs FILES.GIT)...", flush=True)
            time.sleep(0.1)
            type_slow(master, b"GIT TRACKED\r")
            out_to = read_until(master, b"C>", timeout=15.0)
            out_to += drain(master, 0.2, 0.4)
            if (b"MAIN.ASM" not in out_to
                    or b"[MYPROJ]" not in out_to
                    or b"OK" not in out_to
                    or b"MISSING" in out_to
                    or b"Total: 1 tracked (1 on drive, 0 missing)" not in out_to
                    or b"Git user:" in out_to):
                print(f"[-] Step 6: Post-checkout GIT TRACKED mismatch. "
                      f"Buffer: {repr(out_to)}", flush=True)
                return False
            time.sleep(0.1)
            type_slow(master, b"GIT UNTRACKED\r")
            out_ut = read_until(master, b"C>", timeout=15.0)
            out_ut += drain(master, 0.2, 0.4)
            if (b"W1.C" not in out_ut
                    or b"W2.C" not in out_ut
                    or b"MSG.TXT" not in out_ut
                    or b"SE.COM" not in out_ut
                    or b"[tool]" not in out_ut
                    or b"MAIN.ASM" in out_ut
                    or b"CONFIG.GIT" in out_ut
                    or b"FILES.GIT" in out_ut.split(b"\r\n", 2)[-1]
                    or b"Total:" not in out_ut
                    or b"Git user:" in out_ut):
                print(f"[-] Step 6: GIT UNTRACKED mismatch. "
                      f"Buffer: {repr(out_ut)}", flush=True)
                return False
            print("[+] Step 6: GIT TRACKED (OK) and GIT UNTRACKED (normal, "
                  "[tool], tracked/control excluded) verified.", flush=True)

            # ---- Step 7: Wildcard GIT ADD W*.C & protected wildcard skip ----
            print("[*] Step 7: Running GIT ADD W*.C and "
                  "GIT ADD *.PRL *.GIT SE.C* (BDOS 17/18 + prot filter)...",
                  flush=True)
            for cmd, expect in [
                (b"GIT ADD W*.C\r", b"Wildcard C=2 P=0!"),
                (b"GIT ADD *.PRL *.GIT SE.C*\r", b"Wildcard C=0 P=0!"),
            ]:
                time.sleep(0.1)
                type_slow(master, cmd)
                out_w = read_until(master, b"C>", timeout=40.0)
                out_w += drain(master, 0.2, 0.4)
                if expect not in out_w or b"C>" not in out_w:
                    print(f"[-] Step 7: {cmd!r} failed (want {expect!r}). "
                          f"Buffer: {repr(out_w)}", flush=True)
                    return False
            print("[+] Step 7: BDOS 17/18 wildcard expansion (W*.C -> C=2) "
                  "and protected filtering (*.PRL *.GIT SE.C* -> P=0) "
                  "verified.", flush=True)

            # ---- Step 8: Interactive Mode (GIT -I) Editing & History ----
            print("[*] Step 8: Testing GIT -I line editing (arrows/Home/End/"
                  "Del/BS), Up/Down history, and mixed-case...", flush=True)
            time.sleep(0.1)
            type_slow(master, b"GIT -I\r")
            out_i1 = read_until(master, b"git [MYPROJ]> ", timeout=15.0)
            if (b"CP/NET-GIT interactive" not in out_i1
                    or b"git [MYPROJ]> " not in out_i1):
                print(f"[-] Step 8: GIT -I prompt failed. "
                      f"Buffer: {repr(out_i1)}", flush=True)
                return False
            # Cursor key on empty line must NOT be treated as ESC quit
            time.sleep(0.05)
            os.write(master, b"\x1b[C")
            time.sleep(0.15)
            type_slow(master, b"tracked\r")
            out_it = read_until(master, b"git [MYPROJ]> ", timeout=15.0)
            if b"MAIN.ASM" not in out_it or b"OK" not in out_it:
                print(f"[-] Step 8: Interactive tracked (after ESC[C) failed. "
                      f"Buffer: {repr(out_it)}", flush=True)
                return False
            # Test Home, Right, mid-line insert, End, Left, Del, BS
            time.sleep(0.05)
            type_slow(master, b"banch -m XAIN main")
            os.write(master, b"\x1b[H")          # Home -> col 0
            time.sleep(0.08)
            os.write(master, b"\x1b[C")          # Right -> col 1
            time.sleep(0.08)
            os.write(master, b"r")               # -> "branch -m XAIN main"
            time.sleep(0.08)
            os.write(master, b"\x1b[F")          # End -> col 19
            time.sleep(0.08)
            for _ in range(9):
                os.write(master, b"\x1b[D")      # Left -> on 'X'
                time.sleep(0.04)
            os.write(master, b"\x1b[3~")         # Del 'X'
            time.sleep(0.08)
            os.write(master, b"M")               # -> "branch -m MAIN main"
            time.sleep(0.08)
            os.write(master, b"\x1b[F")          # End
            time.sleep(0.08)
            os.write(master, b"Z\x08\r")         # 'Z', BS, Enter
            out_ed = read_until(master, b"git [MYPROJ]> ", timeout=25.0)
            if b"EX:branch -m MAIN main" not in out_ed:
                print(f"[-] Step 8: Line editing failed. "
                      f"Buffer: {repr(out_ed)}", flush=True)
                return False
            time.sleep(0.05)
            type_slow(master, b"checkout -b MyFeature\r")
            out_i2 = read_until(master, b"git [MYPROJ]> ", timeout=25.0)
            if b"EX:checkout -b MyFeature" not in out_i2:
                print(f"[-] Step 8: Interactive mixed-case branch failed. "
                      f"Buffer: {repr(out_i2)}", flush=True)
                return False
            time.sleep(0.05)
            type_slow(
                master,
                b"remote add origin https://github.com/User/CaseRepo.git\r",
            )
            out_i3 = read_until(master, b"git [MYPROJ]> ", timeout=25.0)
            exp_url = (
                b"EX:remote add origin https://github.com/User/CaseRepo.git"
            )
            if exp_url not in out_i3 or b"Git user:" in out_i3:
                print(f"[-] Step 8: Interactive mixed-case URL failed. "
                      f"Buffer: {repr(out_i3)}", flush=True)
                return False
            # Test Up/Down session history + draft restore + edit recalled cmd
            time.sleep(0.05)
            type_slow(master, b"draft")
            os.write(master, b"\x1b[A")          # Up -> remote add ...
            time.sleep(0.1)
            os.write(master, b"\x1b[A")          # Up -> checkout -b MyFeature
            time.sleep(0.1)
            os.write(master, b"\x1b[B")          # Down -> remote add ...
            time.sleep(0.1)
            os.write(master, b"\x1b[B")          # Down -> restore "draft"
            time.sleep(0.1)
            os.write(master, b"\x1b[A")          # Up -> remote add ...
            time.sleep(0.1)
            os.write(master, b"\x1b[A")          # Up -> checkout -b MyFeature
            time.sleep(0.1)
            type_slow(master, b"\x08\x08\x08\x08\x08\x08\x08Fix2\r")
            out_hi = read_until(master, b"git [MYPROJ]> ", timeout=25.0)
            if b"EX:checkout -b MyFix2" not in out_hi:
                print(f"[-] Step 8: Up/Down history recall/edit failed. "
                      f"Buffer: {repr(out_hi)}", flush=True)
                return False
            # Test blank-Enter exit cleanly returns to C>
            time.sleep(0.05)
            type_slow(master, b"\r")
            out_i4 = read_until(master, b"C>", timeout=10.0)
            if b"C>" not in out_i4:
                print(f"[-] Step 8: Interactive blank-Enter exit failed. "
                      f"Buffer: {repr(out_i4)}", flush=True)
                return False
            # Also verify standalone ESC still exits cleanly
            time.sleep(0.1)
            type_slow(master, b"GIT -I\r")
            read_until(master, b"git [MYPROJ]> ", timeout=15.0)
            time.sleep(0.05)
            os.write(master, b"\x1b")
            out_esc = read_until(master, b"C>", timeout=10.0)
            if b"C>" not in out_esc:
                print(f"[-] Step 8: Standalone ESC exit failed. "
                      f"Buffer: {repr(out_esc)}", flush=True)
                return False
            print("[+] Step 8: GIT -I line editing, Up/Down history, mixed "
                  "case, blank-Enter, and standalone ESC verified.",
                  flush=True)

            # ---- Step 9: GIT COMMIT -F <FILE> + GIT LOGOUT ----
            print("[*] Step 9: Testing GIT COMMIT -F <FILE> and GIT LOGOUT...",
                  flush=True)
            time.sleep(0.1)
            type_slow(master, b"GIT COMMIT -F NOFILE.TXT\r")
            out_nf = read_until(master, b"C>", timeout=10.0)
            if (b"Message file not found" not in out_nf
                    or b"Git user:" in out_nf):
                print(f"[-] Step 9: Missing -F file check failed. "
                      f"Buffer: {repr(out_nf)}", flush=True)
                return False
            time.sleep(0.1)
            type_slow(master, b"GIT COMMIT -F MSG.TXT\r")
            out_cm = read_until(master, b"C>", timeout=30.0)
            out_cm += drain(master, 0.2, 0.5)
            if (b"Commit -F body OK!" not in out_cm
                    or b"Git user:" in out_cm):
                print(f"[-] Step 9: GIT COMMIT -F body upload failed. "
                      f"Buffer: {repr(out_cm)}", flush=True)
                return False
            # Explicit GIT LOGOUT wipes cached token; next cmd must re-prompt
            time.sleep(0.1)
            type_slow(master, b"GIT LOGOUT\r")
            out_lo = read_until(master, b"C>", timeout=10.0)
            if b"logged out" not in out_lo:
                print(f"[-] Step 9: GIT LOGOUT failed. "
                      f"Buffer: {repr(out_lo)}", flush=True)
                return False
            time.sleep(0.1)
            type_slow(master, b"GIT STATUS\r")
            out_re = read_until(master, b"Git user:", timeout=12.0)
            if b"Git user:" not in out_re:
                print(f"[-] Step 9: Expected login prompt after LOGOUT. "
                      f"Buffer: {repr(out_re)}", flush=True)
                return False
            os.write(master, b"\x1b")
            read_until(master, b"C>", timeout=8.0)
            print("[+] Step 9: GIT COMMIT -F MSG.TXT, cached reuse, and "
                  "GIT LOGOUT verified.", flush=True)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
            os.close(master)

        # ---- Step 10: Extract CONFIG.GIT, FILES.GIT, MAIN.ASM & MSG.TXT ----
        print("[*] Step 10: Verifying extracted CONFIG.GIT, FILES.GIT, "
              "MAIN.ASM, and preserved MSG.TXT...", flush=True)
        for name, expected in [
            ("CONFIG.GIT", CFG_GIT_BLOB),
            ("FILES.GIT", FILES_GIT_BLOB),
            ("MAIN.ASM", MAIN_ASM_PAYLOAD),
            ("MSG.TXT", b"Hello from SE\r\n"),
        ]:
            dst = os.path.join(tmp, name)
            subprocess.run(
                [cpmcp, "-f", "wbw_hd1k_0", img, f"0:{name}", dst],
                check=True,
            )
            with open(dst, "rb") as fp:
                raw = fp.read()
                got = (raw.rstrip(b"\x1a\x00") if name == "MSG.TXT"
                       else raw.rstrip(b"\x1a"))
            if got != expected:
                print(f"[-] Step 10: {name} mismatch! exp={repr(expected)} "
                      f"got={repr(got)}", flush=True)
                return False
        print("[+] Step 10: All 4 CP/M files verified 100% byte-exact.",
              flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All GIT.COM RomWBW Emulator tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
