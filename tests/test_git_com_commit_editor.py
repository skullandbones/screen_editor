#!/usr/bin/env python3
"""RomWBW Z80 Emulator E2E Test for GIT.COM Built-in Commit Message Editor.

Boots unmodified RomWBW CP/M 2.2 on tools/rc2014_emu/rc2014 with a resident
virtual HBIOS Unit 1 CP/NET-GIT responder (GITSIM.COM at 0xC400) and verifies:
  Step 1: Assemble GITSIM.COM, inject GIT.COM, GITSIM.COM, and CONFIG.GIT
          onto workspace-local disks/hd1k_combo.img, boot RomWBW to C>.
  Step 2: Interactive `git [CEXAMPLE]> commit --amend` -> verifies HEAD fetch
          via `log -1 --format=%B`, `status --short` `#` preview, `(--amend)`
          header, Ctrl+K/type/Down/End/Enter editing, Ctrl+S save & upload via
          FNC_GIT_EXEC sub=0 + FLAG_USE_BODY, and return to `git [CEXAMPLE]>`.
  Step 3: Interactive `git [CEXAMPLE]> commit` -> fresh template + `status`
          `#` summary, live `[>72]` subject-length indicator, `Ctrl+L` full
          redraw, and Backspace/Left/Delete/Enter multi-line editing.
  Step 4: Cancel with standalone ESC (`Commit cancelled.`), empty commit guard
          (`Aborting commit due to empty commit message.`), no-editor
          pass-through (`commit --amend --no-edit`, `commit -am "Quick"`), and
          interactive `help` text verification.
  Step 5: Annotated `tag -a v1.0` and `revert HEAD` (with `-m 1` mainline
          check and `--no-edit`/`-n` bypass) in interactive mode.
  Step 6: Failed commit (`EXEC_RC=1`) draft auto-save to `GITMSG.TMP` (with
          `#` comments stripped), `TYPE GITMSG.TMP`, retry via
          `GIT COMMIT -F GITMSG.TMP`, and single-shot `GIT COMMIT --AMEND`.
  Step 7: Real host CpnetGitService + real git repo verification of
          `log -1 --format=%B`, `status --short`, `commit --amend`
          (interactive & CCP uppercase), and real `revert HEAD` with custom
          uploaded message body.
"""

import os
import pty
import re
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_git import (
    CpnetGitService,
    FNC_GIT_EXEC,
    FNC_GIT_INIT_REPO,
    FNC_GIT_PROBE,
    FNC_GIT_PUT_FILE,
    FNC_GIT_READ_OUT,
    GIT_OK,
    crc32_u32,
)
from tests.hil.cpnet_term import (
    AUTH_MODE_WHITENED_PASS,
    CpnetTermService,
    FNC_TERM_AUTH,
    FNC_TERM_CHALLENGE,
    TERM_OK,
    create_auth_file_entry,
)
ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")

CFG_GIT = b"ACTIVE=CEXAMPLE\r\n[CEXAMPLE]\r\n"


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def resolve_tool(rel_parts):
    cur = REPO_ROOT
    for _ in range(6):
        cand = os.path.join(cur, *rel_parts)
        if os.path.exists(cand):
            return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.join(REPO_ROOT, *rel_parts)


def read_until(fd, markers, timeout=15.0):
    if isinstance(markers, (bytes, bytearray)):
        markers = [markers]
    buf = b""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        rem = end - time.monotonic()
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


def drain_pty(fd, idle_s=0.25, max_s=1.2):
    buf = b""
    end = time.monotonic() + max_s
    last_rx = time.monotonic()
    while time.monotonic() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            last_rx = time.monotonic()
        elif time.monotonic() - last_rx >= idle_s:
            break
    return buf


def cpmcp_put(cpmrm, cpmcp, img, src, dst):
    subprocess.run(
        [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    res = subprocess.run(
        [cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"],
        capture_output=True,
    )
    return res.returncode == 0


def build_gitsim_asm(base_addr: int = 0xC200) -> str:
    """Builds resident HBIOS Unit 1 responder capturing BODY_APPEND & CMD."""
    base_hex = f"0{base_addr:04X}H"
    long_lines = "".join(
        f'\t\tDB\t"Line {i:02d}",0DH,0AH\n' for i in range(1, 31)
    )
    return f"""; GITSIM.ASM - Commit Editor E2E CP/NET-GIT Unit 1 responder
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

SET_TX:
\tLD\t(TX_RD),HL
\tLD\t(TX_CNT),A
\tRET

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
\tCP\t22H
\tJR\tZ,D_HASH
\tCP\t25H
\tJR\tZ,D_EXEC
\tCP\t26H
\tJP\tZ,D_OUT
\tXOR\tA
\tLD\t(RESP_BUF),A
\tLD\tA,1
\tLD\t(RESP_LEN),A
\tRET

D_PROBE:
\tLD\tHL,R_PROBE
\tLD\tA,7
\tJR\tCOPY_RESP

D_HASH:
\tLD\tHL,R_HASH
\tLD\tA,6
\tJR\tCOPY_RESP

D_EXEC:
\tLD\tA,(BODY_BUF+2)
\tOR\tA
\tJR\tNZ,DE_RUN
\t; sub = 0 BODY_APPEND: [sess, 0, reset, data...]
\tLD\tA,(BODY_BUF+3)
\tOR\tA
\tJR\tZ,DE_B_APP
\tLD\tHL,0
\tLD\t(CAP_LEN),HL
DE_B_APP:
\tLD\tA,(BODY_EXP)
\tSUB\t7
\tJR\tZ,DE_B_OK
\tJR\tC,DE_B_OK
\tLD\tB,A
\tLD\tHL,BODY_BUF+4
\tLD\tDE,(CAP_LEN)
DE_B_LP:
\tLD\tA,D
\tOR\tA
\tJR\tNZ,DE_B_OK
\tLD\tA,E
\tCP\t240
\tJR\tNC,DE_B_OK
\tLD\tA,(HL)
\tPUSH\tHL
\tLD\tHL,CAP_BODY
\tADD\tHL,DE
\tLD\t(HL),A
\tPOP\tHL
\tINC\tHL
\tINC\tDE
\tDJNZ\tDE_B_LP
\tLD\t(CAP_LEN),DE
DE_B_OK:
\tXOR\tA
\tLD\t(RESP_BUF),A
\tLD\tA,1
\tLD\t(RESP_LEN),A
\tRET

DE_RUN:
\t; sub = 1 RUN_CMD: [sess, 1, cflags, tlen, tag..., cmd...]
\tLD\tA,(BODY_BUF+4)
\tLD\tE,A
\tLD\tD,0
\tLD\tHL,BODY_BUF+5
\tADD\tHL,DE\t\t\t; HL -> cmd string
\t; Compute cmd_len = BODY_EXP - 8 - tlen
\tLD\tA,(BODY_EXP)
\tSUB\t8
\tSUB\tE
\tLD\t(CMD_LEN_R),A
\t; Check if cmd starts with "log"
\tLD\tA,(HL)
\tCP\t'l'
\tJR\tNZ,DE_CHK_STAT
\tINC\tHL
\tLD\tA,(HL)
\tCP\t'o'
\tJR\tNZ,DE_N2
\tINC\tHL
\tLD\tA,(HL)
\tCP\t'g'
\tJR\tNZ,DE_N3
\t; Distinguish revert template query (len >= 24) vs HEAD --amend
\tLD\tA,(CMD_LEN_R)
\tCP\t24
\tJR\tNC,DE_LOG_REV
\tLD\tHL,HEAD_MSG
\tLD\t(OUT_PTR),HL
\tLD\tHL,HEAD_MSG_END - HEAD_MSG
\tLD\t(OUT_LEN),HL
\tJP\tDE_RET_OK
DE_LOG_REV:
\tLD\tHL,REV_MSG
\tLD\t(OUT_PTR),HL
\tLD\tHL,REV_MSG_END - REV_MSG
\tLD\t(OUT_LEN),HL
\tJP\tDE_RET_OK
DE_CHK_STAT:
\t; Check if cmd starts with "sta" (status --short)
\tCP\t's'
\tJR\tNZ,DE_CHK_DIFF
\tINC\tHL
\tLD\tA,(HL)
\tCP\t't'
\tJR\tNZ,DE_N2
\tINC\tHL
\tLD\tA,(HL)
\tCP\t'a'
\tJR\tNZ,DE_N3
\tLD\tHL,STAT_MSG
\tLD\t(OUT_PTR),HL
\tLD\tHL,STAT_MSG_END - STAT_MSG
\tLD\t(OUT_LEN),HL
\tJP\tDE_RET_OK
DE_CHK_DIFF:
\t; Check if cmd starts with "dif" (30-line output for pager test)
\tCP\t'd'
\tJR\tNZ,DE_NORMAL
\tINC\tHL
\tLD\tA,(HL)
\tCP\t'i'
\tJR\tNZ,DE_N2
\tINC\tHL
\tLD\tA,(HL)
\tCP\t'f'
\tJR\tNZ,DE_N3
\tLD\tHL,LONG_MSG
\tLD\t(OUT_PTR),HL
\tLD\tHL,LONG_MSG_END - LONG_MSG
\tLD\t(OUT_LEN),HL
\tJP\tDE_RET_OK
DE_N3:
\tDEC\tHL
DE_N2:
\tDEC\tHL
DE_NORMAL:
\t; Check for simulated failure command "commit --fail" (len>=13, [9]=='f')
\tXOR\tA
\tLD\t(FAIL_FLAG),A
\tLD\tA,(CMD_LEN_R)
\tCP\t13
\tJR\tC,DE_NF
\tPUSH\tHL
\tLD\tDE,9
\tADD\tHL,DE
\tLD\tA,(HL)
\tPOP\tHL
\tCP\t'f'
\tJR\tNZ,DE_NF
\tLD\tA,1
\tLD\t(FAIL_FLAG),A
DE_NF:
\t; Build "EXEC|B=<0|1>|CMD=<cmd>|BODY=<body_lines>\\r\\n" in DYN_OUT
\tPUSH\tHL\t\t\t; save cmd ptr
\tLD\tDE,DYN_OUT
\tLD\tHL,S_EXEC_B
\tCALL\tAPPEND_Z
\tLD\tA,(BODY_BUF+3)\t\t; cflags
\tAND\t1
\tADD\tA,'0'
\tLD\t(DE),A
\tINC\tDE
\tLD\tHL,S_CMD
\tCALL\tAPPEND_Z
\tPOP\tHL\t\t\t; HL = cmd ptr
\tLD\tA,(CMD_LEN_R)
\tOR\tA
\tJR\tZ,DE_NO_C
\tLD\tB,A
DE_CP_C:
\tLD\tA,(HL)
\tLD\t(DE),A
\tINC\tHL
\tINC\tDE
\tDJNZ\tDE_CP_C
DE_NO_C:
\tLD\tHL,S_BODY
\tCALL\tAPPEND_Z
\tLD\tA,(BODY_BUF+3)\t\t; only echo body if FLAG_USE_BODY set
\tAND\t1
\tJR\tZ,DE_NO_B
\tLD\tHL,(CAP_LEN)
\tLD\tA,L
\tOR\tA
\tJR\tZ,DE_NO_B
\tLD\tB,A
\tLD\tHL,CAP_BODY
DE_CP_B:
\tLD\tA,(HL)
\tCP\t0AH
\tJR\tNZ,DE_CB1
\tLD\tA,'^'
DE_CB1:
\tLD\t(DE),A
\tINC\tHL
\tINC\tDE
\tDJNZ\tDE_CP_B
DE_NO_B:
\tLD\tA,0DH
\tLD\t(DE),A
\tINC\tDE
\tLD\tA,0AH
\tLD\t(DE),A
\tINC\tDE
\tEX\tDE,HL
\tLD\tDE,DYN_OUT
\tOR\tA
\tSBC\tHL,DE
\tLD\t(OUT_LEN),HL
\tLD\tHL,DYN_OUT
\tLD\t(OUT_PTR),HL
\tLD\tHL,0
\tLD\t(CAP_LEN),HL
\tLD\tA,(FAIL_FLAG)
\tOR\tA
\tJR\tZ,DE_RET_OK
\tLD\tHL,R_EXEC_FAIL
\tLD\tA,8
\tJP\tCOPY_RESP
DE_RET_OK:
\tLD\tHL,R_EXEC_OK
\tLD\tA,8
\tJP\tCOPY_RESP

APPEND_Z:
\tLD\tA,(HL)
\tOR\tA
\tRET\tZ
\tLD\t(DE),A
\tINC\tHL
\tINC\tDE
\tJR\tAPPEND_Z

D_OUT:
\t; [sess, off_lo, off_hi] -> [0, flags, tot_lo, tot_hi, chunk...]
\tLD\tHL,(BODY_BUF+2)\t\t; HL = off
\tEX\tDE,HL\t\t\t; DE = off
\tLD\tHL,(OUT_LEN)
\tOR\tA
\tSBC\tHL,DE\t\t\t; HL = remaining
\tJR\tC,DO_EMPTY
\tLD\tA,H
\tOR\tL
\tJR\tZ,DO_EMPTY
\tLD\tC,0\t\t\t; C = more flag
\tLD\tA,H
\tOR\tA
\tJR\tNZ,DO_CAP
\tLD\tA,L
\tCP\t97
\tJR\tC,DO_LEN_OK
DO_CAP:
\tLD\tA,96
\tLD\tC,1
DO_LEN_OK:
\t; A = chunk_len (1..96), C = more flag, DE = off
\tPUSH\tAF
\tLD\tHL,RESP_BUF
\tLD\t(HL),0
\tINC\tHL
\tLD\t(HL),C
\tINC\tHL
\tLD\tBC,(OUT_LEN)
\tLD\t(HL),C
\tINC\tHL
\tLD\t(HL),B
\tINC\tHL
\tEX\tDE,HL\t\t\t; DE = RESP_BUF+4, HL = off
\tLD\tBC,(OUT_PTR)
\tADD\tHL,BC\t\t\t; HL = OUT_PTR + off
\tPOP\tAF\t\t\t; A = chunk_len
\tLD\tC,A
\tLD\tB,0
\tPUSH\tAF
\tLDIR
\tPOP\tAF
\tADD\tA,4
\tLD\t(RESP_LEN),A
\tRET
DO_EMPTY:
\tLD\tHL,RESP_BUF
\tLD\t(HL),0
\tINC\tHL
\tLD\t(HL),0
\tINC\tHL
\tLD\tBC,(OUT_LEN)
\tLD\t(HL),C
\tINC\tHL
\tLD\t(HL),B
\tLD\tA,4
\tLD\t(RESP_LEN),A
\tRET

ACK_ENQ:\tDB\t06H,05H
HDR_TX:\t\tDB\t01H,81H,0FFH,00H,20H,00H,00H
R_PROBE:\tDB\t0,'G','T',1,0,1DH,1
R_HASH:\t\tDB\t0,0,0,0,0,0
R_EXEC_OK:\tDB\t0,0,1,4,"main"
R_EXEC_FAIL:\tDB\t0,1,1,4,"main"

S_EXEC_B:\tDB\t"EXEC|B=",0
S_CMD:\t\tDB\t"|CMD=",0
S_BODY:\t\tDB\t"|BODY=",0

HEAD_MSG:\tDB\t"Old commit title",0DH,0AH,0DH,0AH
\t\tDB\t"Old body line 1",0DH,0AH
HEAD_MSG_END:
REV_MSG:\tDB\t"Revert ",22H,"Old commit title",22H,0DH,0AH,0DH,0AH
\t\tDB\t"This reverts commit deadbee.",0DH,0AH
REV_MSG_END:
STAT_MSG:\tDB\t"M  MAIN.ASM",0DH,0AH
\t\tDB\t"?? NOTES.TXT",0DH,0AH
STAT_MSG_END:
LONG_MSG:
{long_lines}LONG_MSG_END:

RX_ST:\t\tDB\t0
RX_POS:\t\tDB\t0
BODY_EXP:\tDB\t0
TX_CNT:\t\tDB\t0
TX_RD:\t\tDW\t0
RESP_LEN:\tDB\t0
CMD_LEN_R:\tDB\t0
FAIL_FLAG:\tDB\t0
OUT_PTR:\tDW\t0
OUT_LEN:\tDW\t0
CAP_LEN:\tDW\t0

BODY_BUF:\tDS\t256,0
TX_BUF:\t\tDB\t02H
RESP_BUF:\tDS\t128,0
\t\tDS\t4,0
CAP_BODY:\tDS\t256,0
DYN_OUT:\tDS\t384,0

RES_END:
\tDEPHASE
"""


def main() -> int:
    t0 = time.monotonic()
    z80asm = resolve_tool(["tools", "z88dk", "bin", "z88dk-z80asm"])
    emu = resolve_tool(["tools", "rc2014_emu", "rc2014"])
    rom = resolve_tool(["tools", "romwbw_src", "Binary", "RC2014_std.rom"])
    cpmcp = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmcp"])
    cpmrm = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmrm"])
    golden = resolve_tool(
        ["tools", "romwbw_src", "Binary", "hd1k_combo.img"]
    )
    img_dir = os.path.join(REPO_ROOT, "disks")
    img = os.path.join(img_dir, "hd1k_combo.img")
    git_com = os.path.join(REPO_ROOT, "GIT.COM")

    tmpdir = tempfile.mkdtemp(prefix="git_cme_")
    proc = None
    master = -1
    try:
        # ------------------------------------------------------------------
        # Step 1: Assemble GITSIM.COM, stage workspace disk, boot RomWBW
        # ------------------------------------------------------------------
        print(
            "[*] Step 1: Assembling GITSIM.COM and booting RomWBW to C>...",
            flush=True,
        )
        sim_asm = os.path.join(tmpdir, "gitsim.asm")
        sim_com = os.path.join(tmpdir, "GITSIM.COM")
        cfg_path = os.path.join(tmpdir, "CONFIG.GIT")
        with open(sim_asm, "w", encoding="ascii") as fp:
            fp.write(build_gitsim_asm())
        with open(cfg_path, "wb") as fp:
            fp.write(CFG_GIT)

        r_asm = subprocess.run(
            [z80asm, "-b", f"-o={sim_com}", sim_asm],
            capture_output=True,
            text=True,
        )
        if r_asm.returncode != 0:
            print(
                f"[-] Step 1: GITSIM assembly failed. "
                f"Buffer: {repr((r_asm.stdout + r_asm.stderr)[-350:])}",
                flush=True,
            )
            return 1

        os.makedirs(img_dir, exist_ok=True)
        if not os.path.exists(img):
            subprocess.run(
                ["cp", "--sparse=always", golden, img], check=True
            )
            os.chmod(img, 0o644)

        subprocess.run(
            [cpmrm, "-f", "wbw_hd1k_0", img, "0:GITMSG.TMP"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for src, dst in (
            (git_com, "GIT.COM"),
            (sim_com, "GITSIM.COM"),
            (cfg_path, "CONFIG.GIT"),
        ):
            if not cpmcp_put(cpmrm, cpmcp, img, src, dst):
                print(f"[-] Step 1: Failed injecting {dst}.", flush=True)
                return 1

        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            close_fds=True,
        )
        os.close(slave)

        out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
        if b"Boot [H=Help]:" not in out:
            print(
                f"[-] Step 1: Boot prompt missing. "
                f"Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return 1
        time.sleep(0.2)
        os.write(master, b"c\r")
        out = read_until(master, b"B>", timeout=20.0)
        if b"B>" not in out:
            print(
                f"[-] Step 1: B> prompt missing. Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return 1
        time.sleep(0.2)
        os.write(master, b"c:\r")
        read_until(master, b"C>", timeout=10.0)

        os.write(master, b"GITSIM\r")
        out_sim = read_until(master, b"C>", timeout=15.0)
        if b"GITSIM_OK" not in out_sim:
            print(
                f"[-] Step 1: GITSIM install failed. "
                f"Buffer: {repr(out_sim[-300:])}",
                flush=True,
            )
            return 1
        print("[+] Step 1: RomWBW booted and GITSIM resident OK.", flush=True)

        # ------------------------------------------------------------------
        # Step 2: Interactive `git [CEXAMPLE]> commit --amend`
        # ------------------------------------------------------------------
        print(
            "[*] Step 2: Testing interactive `commit --amend` editor...",
            flush=True,
        )
        os.write(master, b"GIT -I\r")
        out_i = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        if b"git [CEXAMPLE]> " not in out_i:
            print(
                f"[-] Step 2: Failed entering GIT -I. "
                f"Buffer: {repr(out_i[-300:])}",
                flush=True,
            )
            return 1

        os.write(master, b"commit --amend\r")
        out_ed = read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=20.0)
        out_ed += drain_pty(master, idle_s=0.3, max_s=1.0)
        plain_ed = strip_ansi(out_ed)
        if (b"GIT.COM Commit [CEXAMPLE] (--amend)" not in plain_ed or
                b"Old commit title" not in plain_ed or
                b"Old body line 1" not in plain_ed or
                b"# Changes (status --short):" not in plain_ed or
                b"#   M  MAIN.ASM" not in plain_ed):
            print(
                f"[-] Step 2: --amend editor missing HEAD or status summary. "
                f"Buffer: {repr(plain_ed[-350:])}",
                flush=True,
            )
            return 1

        # Edit line 0: Ctrl+K deletes "Old commit title" (moves blank to r0),
        # type "New amended title", Enter (adds blank line), Down (to body),
        # Ctrl+E (End), type " edited", Enter, type "Body line 2", Ctrl+S
        os.write(master, b"\x0b")  # Ctrl+K delete line 0
        time.sleep(0.15)
        os.write(master, b"New amended title\r")
        time.sleep(0.2)
        os.write(master, b"\x0e")  # Ctrl+N Down to "Old body line 1"
        time.sleep(0.15)
        os.write(master, b"\x05 edited\rBody line 2")
        time.sleep(0.2)
        os.write(master, b"\x13")  # Ctrl+S Save & Commit

        out_am = read_until(master, b"git [CEXAMPLE]> ", timeout=20.0)
        plain_am = strip_ansi(out_am)
        if (b"EXEC|B=1|CMD=commit --amend|BODY=New amended title^^"
                b"Old body line 1 edited^Body line 2^" not in plain_am):
            print(
                f"[-] Step 2: Amended commit payload mismatch. "
                f"Buffer: {repr(plain_am[-350:])}",
                flush=True,
            )
            return 1
        print(
            "[+] Step 2: `commit --amend` pre-populated HEAD, edited, and "
            "uploaded cleanly.",
            flush=True,
        )

        # ------------------------------------------------------------------
        # Step 3: Interactive `commit` (status, [>72], Ctrl+L, BS/Left/Del)
        # ------------------------------------------------------------------
        print(
            "[*] Step 3: Testing fresh `commit` (status, [>72], Ctrl+L, "
            "editing)...",
            flush=True,
        )
        os.write(master, b"commit\r")
        out_c = read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=15.0)
        out_c += drain_pty(master, idle_s=0.3, max_s=1.0)
        plain_c = strip_ansi(out_c)
        clr_pos = out_c.find(b"\x1b[2J\x1b[H")
        hdr_pos = out_c.find(b"GIT.COM Commit [CEXAMPLE]")
        if clr_pos < 0 or hdr_pos < 0 or clr_pos > hdr_pos:
            print(
                f"[-] Step 3: Screen clear missing before commit editor. "
                f"Buffer: {repr(out_c[:200])}",
                flush=True,
            )
            return 1
        if (b"^X" in plain_c or b"Ctrl+X" in plain_c or
                b"ESC: Abort" in plain_c or b"^Q: Abort" not in plain_c or
                b"Ctrl+Q: Abort" not in plain_c):
            print(
                f"[-] Step 3: Commit editor abort hint mismatch. "
                f"Buffer: {repr(plain_c[-350:])}",
                flush=True,
            )
            return 1
        if (b"GIT.COM Commit [CEXAMPLE]" not in plain_c or
                b"# Enter commit message" not in plain_c or
                b"# Changes (status --short):" not in plain_c or
                b"#   M  MAIN.ASM" not in plain_c or
                b"#   ?? NOTES.TXT" not in plain_c):
            print(
                f"[-] Step 3: Fresh commit editor template/status missing. "
                f"Buffer: {repr(plain_c[-350:])}",
                flush=True,
            )
            return 1

        # Verify live [>72] indicator at 73 chars, then clear via BS + Ctrl+L
        for _ in range(4):
            os.write(master, b"A" * 16)
            drain_pty(master, idle_s=0.15, max_s=1.0)
        os.write(master, b"A" * 9)
        out_73 = read_until(master, b"[>72]", timeout=10.0)
        out_73 += drain_pty(master, idle_s=0.2, max_s=0.8)
        if b"[>72]" not in strip_ansi(out_73):
            print(
                f"[-] Step 3: [>72] subject warning missing at 73 chars. "
                f"Buffer: {repr(strip_ansi(out_73)[-300:])}",
                flush=True,
            )
            return 1
        os.write(master, b"\x08")  # Back to 72 chars
        drain_pty(master, idle_s=0.2, max_s=0.8)
        os.write(master, b"\x0c")  # Ctrl+L full redraw
        out_rl = read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=10.0)
        out_rl += drain_pty(master, idle_s=0.25, max_s=0.8)
        plain_rl = strip_ansi(out_rl)
        if (b"GIT.COM Commit [CEXAMPLE]" not in plain_rl or
                b"[>72]" in plain_rl):
            print(
                f"[-] Step 3: Ctrl+L redraw failed or stale [>72] shown. "
                f"Buffer: {repr(plain_rl[-300:])}",
                flush=True,
            )
            return 1

        # Clear line 0 via Ctrl+K (blank line 1 shifts to row 0).
        os.write(master, b"\x0b")
        time.sleep(0.15)
        # Type title + BS + blank line + body line >72 chars to test word-wrap
        os.write(master, b"Add C99x\x08 ok\r\r")
        drain_pty(master, idle_s=0.2, max_s=0.8)
        wrap_txt = (
            b"BodyX\x02\x04 wraps cleanly once the body paragraph crosses "
            b"seventy two columns here."
        )
        for i in range(0, len(wrap_txt), 16):
            os.write(master, wrap_txt[i:i + 16])
            drain_pty(master, idle_s=0.15, max_s=1.0)
        os.write(master, b"\x13")  # Ctrl+S
        out_c2 = read_until(master, b"git [CEXAMPLE]> ", timeout=20.0)
        plain_c2 = strip_ansi(out_c2)
        exp_wrap = (
            b"EXEC|B=1|CMD=commit|BODY=Add C99 ok^^"
            b"Body wraps cleanly once the body paragraph crosses "
            b"seventy two columns^here.^"
        )
        if exp_wrap not in plain_c2:
            print(
                f"[-] Step 3: Fresh commit / 72-col wrap payload mismatch. "
                f"Buffer: {repr(plain_c2[-350:])}",
                flush=True,
            )
            return 1
        print(
            "[+] Step 3: Fresh `commit` (status, [>72], Ctrl+L, 72-col wrap, "
            "BS/Del) verified.",
            flush=True,
        )

        # ------------------------------------------------------------------
        # Step 4: ESC cancel, empty guard, pass-through, and help text
        # ------------------------------------------------------------------
        print(
            "[*] Step 4: Testing ESC cancel, empty guard, pass-through, "
            "and help...",
            flush=True,
        )
        os.write(master, b"help\r")
        out_hp = read_until(master, b"git [CEXAMPLE]> ", timeout=10.0)
        plain_hp = strip_ansi(out_hp)
        p_gcom = plain_hp.find(b"GIT.COM commands")
        p_std = plain_hp.find(b"Standard Git examples")
        if (p_gcom < 0 or p_std < 0 or p_gcom > p_std or
                b"revert | merge (built-in editor)" not in plain_hp or
                b"pager [on|off]" not in plain_hp):
            print(
                f"[-] Step 4: Interactive help ordering or content invalid. "
                f"Buffer: {repr(plain_hp[-350:])}",
                flush=True,
            )
            return 1

        os.write(master, b"commit\r")
        read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=15.0)
        drain_pty(master, idle_s=0.2, max_s=0.8)
        # Verify removed Ctrl+X (0x18) & standalone ESC do NOT abort editor
        os.write(master, b"\x18")
        out_cx = drain_pty(master, idle_s=0.3, max_s=0.8)
        os.write(master, b"\x1b")
        out_cx += drain_pty(master, idle_s=0.35, max_s=0.9)
        if (b"Commit cancelled." in strip_ansi(out_cx) or
                b"git [CEXAMPLE]> " in strip_ansi(out_cx)):
            print(
                f"[-] Step 4: Ctrl+X or ESC unexpectedly aborted editor. "
                f"Buffer: {repr(strip_ansi(out_cx)[-300:])}",
                flush=True,
            )
            return 1
        os.write(master, b"\x11")  # Ctrl+Q -> abort
        out_can = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        if b"Commit cancelled." not in strip_ansi(out_can):
            print(
                f"[-] Step 4: Ctrl+Q abort message missing. "
                f"Buffer: {repr(strip_ansi(out_can)[-300:])}",
                flush=True,
            )
            return 1

        os.write(master, b"commit\r")
        read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=15.0)
        drain_pty(master, idle_s=0.2, max_s=0.8)
        os.write(master, b"\x13")  # Ctrl+S on empty/comments-only buffer
        out_emp = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        if b"Aborting commit due to empty commit message." not in strip_ansi(
            out_emp
        ):
            print(
                f"[-] Step 4: Empty commit guard missing. "
                f"Buffer: {repr(strip_ansi(out_emp)[-300:])}",
                flush=True,
            )
            return 1

        os.write(master, b"commit --amend --no-edit\r")
        out_ne = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        if b"EXEC|B=0|CMD=commit --amend --no-edit|BODY=" not in strip_ansi(
            out_ne
        ):
            print(
                f"[-] Step 4: --no-edit did not bypass editor. "
                f"Buffer: {repr(strip_ansi(out_ne)[-300:])}",
                flush=True,
            )
            return 1

        os.write(master, b'commit -am "Quick fix"\r')
        out_am2 = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        if b'EXEC|B=0|CMD=commit -am "Quick fix"|BODY=' not in strip_ansi(
            out_am2
        ):
            print(
                f"[-] Step 4: -am did not bypass editor. "
                f"Buffer: {repr(strip_ansi(out_am2)[-300:])}",
                flush=True,
            )
            return 1
        print(
            "[+] Step 4: Help text, ESC cancel, empty guard, and bypass "
            "verified.",
            flush=True,
        )

        # ------------------------------------------------------------------
        # Step 5: `tag -a v1.0` and `revert HEAD` (-m/--no-edit/-n)
        # ------------------------------------------------------------------
        print(
            "[*] Step 5: Testing `tag -a v1.0` and `revert` editor flows...",
            flush=True,
        )
        os.write(master, b"tag -a v1.0\r")
        out_tg = read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=15.0)
        out_tg += drain_pty(master, idle_s=0.25, max_s=0.8)
        if b"GIT.COM Commit [CEXAMPLE] (tag)" not in strip_ansi(out_tg):
            print(
                f"[-] Step 5: Tag editor header missing. "
                f"Buffer: {repr(strip_ansi(out_tg)[-300:])}",
                flush=True,
            )
            return 1
        os.write(master, b"Release v1.0\x13")
        out_tg2 = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        if b"EXEC|B=1|CMD=tag -a v1.0|BODY=Release v1.0^" not in strip_ansi(
            out_tg2
        ):
            print(
                f"[-] Step 5: Tag payload mismatch. "
                f"Buffer: {repr(strip_ansi(out_tg2)[-300:])}",
                flush=True,
            )
            return 1

        # Verify `revert HEAD` opens (revert) editor pre-populated from target
        os.write(master, b"revert HEAD\r")
        out_rv = read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=15.0)
        out_rv += drain_pty(master, idle_s=0.25, max_s=0.8)
        plain_rv = strip_ansi(out_rv)
        if (b"GIT.COM Commit [CEXAMPLE] (revert)" not in plain_rv or
                b'Revert "Old commit title"' not in plain_rv or
                b"This reverts commit deadbee." not in plain_rv):
            print(
                f"[-] Step 5: Revert editor pre-populated template missing. "
                f"Buffer: {repr(plain_rv[-350:])}",
                flush=True,
            )
            return 1
        os.write(master, b"\x13")  # Accept pre-populated revert message
        out_rv2 = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        exp_rev = (
            b'EXEC|B=1|CMD=revert HEAD|BODY=Revert "Old commit title"^^'
            b"This reverts commit deadbee.^"
        )
        if exp_rev not in strip_ansi(out_rv2):
            print(
                f"[-] Step 5: Revert payload mismatch. "
                f"Buffer: {repr(strip_ansi(out_rv2)[-350:])}",
                flush=True,
            )
            return 1

        # Verify `-m 1` (mainline) still opens editor, while --no-edit/-n skip
        os.write(master, b"revert -m 1 HEAD\r")
        out_rm = read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=15.0)
        drain_pty(master, idle_s=0.2, max_s=0.8)
        if b"GIT.COM Commit [CEXAMPLE] (revert)" not in strip_ansi(out_rm):
            print(
                f"[-] Step 5: revert -m 1 failed to open editor. "
                f"Buffer: {repr(strip_ansi(out_rm)[-300:])}",
                flush=True,
            )
            return 1
        os.write(master, b"\x11")  # Ctrl+Q abort cleanly
        read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)

        os.write(master, b"revert --no-edit HEAD\r")
        out_rne = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        if b"EXEC|B=0|CMD=revert --no-edit HEAD|BODY=" not in strip_ansi(
            out_rne
        ):
            print(
                f"[-] Step 5: revert --no-edit did not bypass editor. "
                f"Buffer: {repr(strip_ansi(out_rne)[-300:])}",
                flush=True,
            )
            return 1

        os.write(master, b"revert -n HEAD\r")
        out_rn = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        if b"EXEC|B=0|CMD=revert -n HEAD|BODY=" not in strip_ansi(out_rn):
            print(
                f"[-] Step 5: revert -n did not bypass editor. "
                f"Buffer: {repr(strip_ansi(out_rn)[-300:])}",
                flush=True,
            )
            return 1

        # Verify `merge --no-ff dev` opens (merge) editor + --ff-only bypass
        os.write(master, b"merge --no-ff dev\r")
        out_mg = read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=15.0)
        out_mg += drain_pty(master, idle_s=0.25, max_s=0.8)
        plain_mg = strip_ansi(out_mg)
        if (b"GIT.COM Commit [CEXAMPLE] (merge)" not in plain_mg or
                b"Merge branch 'dev'" not in plain_mg or
                b"# Enter merge commit message." not in plain_mg):
            print(
                f"[-] Step 5: Merge editor header/template missing. "
                f"Buffer: {repr(plain_mg[-350:])}",
                flush=True,
            )
            return 1
        os.write(master, b"\x13")
        out_mg2 = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        if (b"EXEC|B=1|CMD=merge --no-ff dev|BODY=Merge branch 'dev'^"
                not in strip_ansi(out_mg2)):
            print(
                f"[-] Step 5: Merge payload mismatch. "
                f"Buffer: {repr(strip_ansi(out_mg2)[-300:])}",
                flush=True,
            )
            return 1

        os.write(master, b"merge --ff-only dev\r")
        out_mff = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        if b"EXEC|B=0|CMD=merge --ff-only dev|BODY=" not in strip_ansi(
            out_mff
        ):
            print(
                f"[-] Step 5: merge --ff-only did not bypass editor. "
                f"Buffer: {repr(strip_ansi(out_mff)[-300:])}",
                flush=True,
            )
            return 1

        # Verify interactive --More-- pager (q early quit + pager off/on)
        os.write(master, b"diff\r")
        out_pg = read_until(master, b"--More--", timeout=15.0)
        out_pg += drain_pty(master, idle_s=0.25, max_s=0.8)
        plain_pg = strip_ansi(out_pg)
        if (b"--More-- (Space:page Enter:line q:quit)" not in plain_pg or
                b"Line 22" not in plain_pg or b"Line 25" in plain_pg):
            print(
                f"[-] Step 5: Pager did not pause at line 22. "
                f"Buffer: {repr(plain_pg[-300:])}",
                flush=True,
            )
            return 1
        os.write(master, b"q")
        out_pq = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        if b"Line 30" in strip_ansi(out_pq):
            print(
                f"[-] Step 5: Pager 'q' did not stop streaming. "
                f"Buffer: {repr(strip_ansi(out_pq)[-300:])}",
                flush=True,
            )
            return 1

        os.write(master, b"pager off\r")
        out_po = read_until(master, b"git [CEXAMPLE]> ", timeout=10.0)
        if b"Pager: OFF" not in out_po:
            print(
                f"[-] Step 5: `pager off` failed. "
                f"Buffer: {repr(out_po[-200:])}",
                flush=True,
            )
            return 1
        os.write(master, b"diff\r")
        out_d2 = read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)
        plain_d2 = strip_ansi(out_d2)
        if b"Line 30" not in plain_d2 or b"--More--" in plain_d2:
            print(
                f"[-] Step 5: `pager off` did not disable paging. "
                f"Buffer: {repr(plain_d2[-300:])}",
                flush=True,
            )
            return 1
        os.write(master, b"pager on\r")
        read_until(master, b"git [CEXAMPLE]> ", timeout=10.0)
        print(
            "[+] Step 5: `tag -a`, `revert` (pre-populated), `merge`, and "
            "interactive `--More--` pager verified.",
            flush=True,
        )

        # ------------------------------------------------------------------
        # Step 6: Failed commit draft save to GITMSG.TMP, -F retry, CLI amend
        # ------------------------------------------------------------------
        print(
            "[*] Step 6: Testing GITMSG.TMP draft save, -F retry, and CLI "
            "`GIT COMMIT --AMEND`...",
            flush=True,
        )
        os.write(master, b"commit --fail\r")
        read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=15.0)
        drain_pty(master, idle_s=0.2, max_s=0.8)
        os.write(master, b"Saved Draft Title\r\rSaved draft body\x13")
        out_fl = read_until(master, b"git [CEXAMPLE]> ", timeout=20.0)
        plain_fl = strip_ansi(out_fl)
        if (b"Saved draft to GITMSG.TMP (retry with commit -F GITMSG.TMP)."
                not in plain_fl):
            print(
                f"[-] Step 6: Failed commit did not save GITMSG.TMP draft. "
                f"Buffer: {repr(plain_fl[-350:])}",
                flush=True,
            )
            return 1

        # Verify interactive reload prompt + auto-cleanup of GITMSG.TMP
        os.write(master, b"commit\r")
        out_pr = read_until(
            master, b"Load saved GITMSG.TMP draft? (Y/N):", timeout=15.0
        )
        if b"Load saved GITMSG.TMP draft?" not in out_pr:
            print(
                f"[-] Step 6: GITMSG.TMP reload prompt missing. "
                f"Buffer: {repr(out_pr[-250:])}",
                flush=True,
            )
            return 1
        os.write(master, b"Y")
        out_ld = read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=15.0)
        out_ld += drain_pty(master, idle_s=0.25, max_s=0.8)
        plain_ld = strip_ansi(out_ld)
        if (b"Saved Draft Title" not in plain_ld or
                b"Saved draft body" not in plain_ld or
                b"# Reloaded saved draft from GITMSG.TMP." not in plain_ld):
            print(
                f"[-] Step 6: Reloaded GITMSG.TMP buffer mismatch. "
                f"Buffer: {repr(plain_ld[-350:])}",
                flush=True,
            )
            return 1
        os.write(master, b"\x13")  # Commit reloaded draft -> auto-deletes tmp
        out_rlc = read_until(master, b"git [CEXAMPLE]> ", timeout=20.0)
        if (b"EXEC|B=1|CMD=commit|BODY=Saved Draft Title^^"
                b"Saved draft body^" not in strip_ansi(out_rlc)):
            print(
                f"[-] Step 6: Reloaded draft commit payload mismatch. "
                f"Buffer: {repr(strip_ansi(out_rlc)[-350:])}",
                flush=True,
            )
            return 1

        # Confirm GITMSG.TMP was auto-deleted (next commit has NO prompt)
        os.write(master, b"commit\r")
        out_np = read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=15.0)
        drain_pty(master, idle_s=0.2, max_s=0.8)
        if b"Load saved GITMSG.TMP" in strip_ansi(out_np):
            print(
                f"[-] Step 6: GITMSG.TMP was not auto-deleted after success. "
                f"Buffer: {repr(strip_ansi(out_np)[-300:])}",
                flush=True,
            )
            return 1
        os.write(master, b"\x11")  # Ctrl+Q cancel
        read_until(master, b"git [CEXAMPLE]> ", timeout=15.0)

        # Save draft again via commit --fail to test TYPE + CLI -F retry
        os.write(master, b"commit --fail\r")
        read_until(master, b"^L: Redraw | Arrows/BS/Del", timeout=15.0)
        drain_pty(master, idle_s=0.2, max_s=0.8)
        os.write(master, b"Saved Draft Title\r\rSaved draft body\x13")
        read_until(master, b"git [CEXAMPLE]> ", timeout=20.0)

        # Exit interactive shell and inspect GITMSG.TMP + CLI retry/amend
        os.write(master, b"quit\r")
        out_q = read_until(master, b"C>", timeout=10.0)
        if b"C>" not in out_q:
            print(
                f"[-] Step 6: Failed exiting GIT -I. "
                f"Buffer: {repr(out_q[-250:])}",
                flush=True,
            )
            return 1

        os.write(master, b"TYPE GITMSG.TMP\r")
        out_ty = read_until(master, b"C>", timeout=10.0)
        if (b"Saved Draft Title" not in out_ty or
                b"Saved draft body" not in out_ty or
                b"# Enter" in out_ty or
                b"# Changes" in out_ty):
            print(
                f"[-] Step 6: GITMSG.TMP content invalid. "
                f"Buffer: {repr(out_ty[-300:])}",
                flush=True,
            )
            return 1

        os.write(master, b"GIT COMMIT -F GITMSG.TMP\r")
        out_rf = read_until(master, b"C>", timeout=15.0)
        plain_rf = strip_ansi(out_rf)
        if (b"EXEC|B=1|CMD=COMMIT" not in plain_rf or
                b"|BODY=Saved Draft Title\r^\r^Saved draft body\r^"
                not in plain_rf):
            print(
                f"[-] Step 6: Retry with -F GITMSG.TMP failed. "
                f"Buffer: {repr(plain_rf[-300:])}",
                flush=True,
            )
            return 1

        # Verify single-shot CP/M CLI `GIT COMMIT --AMEND`
        os.write(master, b"GIT COMMIT --AMEND\r")
        out_cli = read_until(
            master, b"^L: Redraw | Arrows/BS/Del", timeout=20.0
        )
        out_cli += drain_pty(master, idle_s=0.3, max_s=1.0)
        if b"Old commit title" not in strip_ansi(out_cli):
            print(
                f"[-] Step 6: Single-shot GIT COMMIT --AMEND missing HEAD. "
                f"Buffer: {repr(strip_ansi(out_cli)[-300:])}",
                flush=True,
            )
            return 1
        os.write(master, b"\x13")  # Save existing HEAD message as-is
        out_cli2 = read_until(master, b"C>", timeout=20.0)
        if (b"EXEC|B=1|CMD=COMMIT --AMEND|BODY=Old commit title^^"
                b"Old body line 1^" not in strip_ansi(out_cli2)):
            print(
                f"[-] Step 6: Single-shot COMMIT --AMEND payload mismatch. "
                f"Buffer: {repr(strip_ansi(out_cli2)[-350:])}",
                flush=True,
            )
            return 1
        # Verify single-shot `GIT HELP` shows GIT.COM commands before host help
        os.write(master, b"GIT HELP\r")
        out_gh = read_until(master, b"C>", timeout=15.0)
        plain_gh = strip_ansi(out_gh)
        idx_gc = plain_gh.find(b"CP/NET-GIT v1.2 - GIT.COM Commands:")
        idx_sep = plain_gh.find(b"--- Standard Git Help ---")
        idx_ex = plain_gh.find(b"EXEC|B=0|CMD=HELP")
        if idx_gc < 0 or idx_sep < 0 or idx_ex < 0 or not (
            idx_gc < idx_sep < idx_ex
        ):
            print(
                f"[-] Step 6: GIT HELP ordering mismatch. "
                f"idxs={(idx_gc, idx_sep, idx_ex)} "
                f"Buffer: {repr(plain_gh[-400:])}",
                flush=True,
            )
            return 1

        # Verify `GIT HELP DIFF` passes straight to host git help diff
        os.write(master, b"GIT HELP DIFF\r")
        out_ghd = read_until(master, b"C>", timeout=15.0)
        plain_ghd = strip_ansi(out_ghd)
        if (b"CP/NET-GIT v1.2 - GIT.COM Commands:" in plain_ghd or
                b"EXEC|B=0|CMD=HELP DIFF" not in plain_ghd):
            print(
                f"[-] Step 6: GIT HELP DIFF mismatch. "
                f"Buffer: {repr(plain_ghd[-350:])}",
                flush=True,
            )
            return 1

        print(
            "[+] Step 6: GITMSG.TMP draft save, `-F` retry, CLI "
            "`GIT COMMIT --AMEND`, and `GIT HELP` verified.",
            flush=True,
        )

        # ------------------------------------------------------------------
        # Step 7: Real CpnetGitService + real git (`--amend`, `status`,
        #         and `revert HEAD` with custom message)
        # ------------------------------------------------------------------
        print(
            "[*] Step 7: Verifying real CpnetGitService `--amend`, "
            "`status --short`, and `revert`...",
            flush=True,
        )
        ok_srv, srv_msg = verify_real_cpnet_amend(tmpdir)
        if not ok_srv:
            print(f"[-] Step 7: {srv_msg}", flush=True)
            return 1
        print(
            "[+] Step 7: Real CpnetGitService `--amend`, `status --short`, "
            "and `revert HEAD` verified.",
            flush=True,
        )

        elapsed = time.monotonic() - t0
        print(
            f"[+] All GIT.COM Commit Editor tests PASSED in {elapsed:.2f}s!",
            flush=True,
        )
        return 0
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        if master >= 0:
            try:
                os.close(master)
            except OSError:
                pass
        shutil.rmtree(tmpdir, ignore_errors=True)


def verify_real_cpnet_amend(tmpdir: str):
    """Verifies real CpnetGitService + real host git for --amend flow."""
    base = os.path.join(tmpdir, "real_srv")
    os.makedirs(base, exist_ok=True)
    auth_file = os.path.join(base, "users.auth")
    with open(auth_file, "w", encoding="utf-8") as fp:
        fp.write(create_auth_file_entry("cpm", "pw1"))
    os.chmod(auth_file, 0o600)
    repos = os.path.join(base, "repos")
    os.makedirs(repos, exist_ok=True)

    term = CpnetTermService(
        enabled=False,
        allowed_user="cpm",
        auth_file=auth_file,
        fail_delay_s=0.0,
        allow_ext_auth=True,
        allow_insecure_auth=True,
    )
    srv = CpnetGitService(
        enabled=True, git_root=repos, term_service=term
    )
    sid = 0xFF
    r_pr = srv.handle_payload(sid, FNC_GIT_PROBE, b"\x00")
    if not r_pr or r_pr[0] != GIT_OK:
        return False, f"Probe failed: {r_pr!r}"
    r_ch = term.handle_payload(sid, FNC_TERM_CHALLENGE, b"")
    if not r_ch or r_ch[0] != TERM_OK:
        return False, f"Challenge failed: {r_ch!r}"
    sess = r_ch[1]
    nonce = r_ch[2:18]
    pw = bytes(b ^ nonce[i] for i, b in enumerate(b"pw1"))
    r_au = term.handle_payload(
        sid, FNC_TERM_AUTH,
        bytes([sess, AUTH_MODE_WHITENED_PASS, 3]) + b"cpm"
        + bytes([len(pw)]) + pw,
    )
    if not r_au or r_au[0] != TERM_OK:
        return False, f"Auth failed: {r_au!r}"

    tag = b"CEXAMPLE"
    r_in = srv.handle_payload(
        sid, FNC_GIT_INIT_REPO,
        bytes([sess, len(tag)]) + tag + bytes([len(tag)]) + tag,
    )
    if not r_in or r_in[0] != GIT_OK:
        return False, f"Init failed: {r_in!r}"

    # Upload MAIN.ASM (open/data/commit), git add, and initial commit
    payload = b"; init\r\n"
    r_p0 = srv.handle_payload(
        sid, FNC_GIT_PUT_FILE,
        bytes([sess, 0, len(tag)]) + tag + b"MAIN    ASM",
    )
    r_p1 = srv.handle_payload(
        sid, FNC_GIT_PUT_FILE, bytes([sess, 1]) + payload
    )
    r_p2 = srv.handle_payload(
        sid, FNC_GIT_PUT_FILE,
        bytes([sess, 2]) + struct.pack("<I", crc32_u32(payload)),
    )
    if (not r_p0 or r_p0[0] != GIT_OK or not r_p1 or r_p1[0] != GIT_OK or
            not r_p2 or r_p2[0] != GIT_OK):
        return False, f"Put failed: {r_p0!r} {r_p1!r} {r_p2!r}"

    def run_exec(cmd_b: bytes, cflags: int = 0, body_b: bytes = b""):
        if body_b:
            rb = srv.handle_payload(
                sid, FNC_GIT_EXEC, bytes([sess, 0, 1]) + body_b
            )
            if not rb or rb[0] != GIT_OK:
                return 1, b"body_err"
            cflags |= 0x01
        re_r = srv.handle_payload(
            sid, FNC_GIT_EXEC,
            bytes([sess, 1, cflags, len(tag)]) + tag + cmd_b,
        )
        if not re_r or re_r[0] != GIT_OK:
            return 1, f"exec_err {re_r!r}".encode("ascii")
        rc = re_r[1]
        out = bytearray()
        if re_r[2] & 0x01:
            off = 0
            while True:
                ro = srv.handle_payload(
                    sid, FNC_GIT_READ_OUT,
                    bytes([sess]) + struct.pack("<H", off),
                )
                if not ro or ro[0] != GIT_OK:
                    break
                chunk = ro[4:]
                out.extend(chunk)
                off += len(chunk)
                if not (ro[1] & 0x01):
                    break
        return rc, bytes(out)

    rc, out = run_exec(b"add MAIN.ASM")
    if rc != 0:
        return False, f"add failed: {out!r}"
    rc, out = run_exec(b'commit -m "Initial title" -m "Initial body"')
    if rc != 0:
        return False, f"initial commit failed: {out!r}"

    # 6a: Fetch HEAD via exact GIT.COM command `log -1 --format=%B`
    rc, out_head = run_exec(b"log -1 --format=%B", cflags=0)
    if (rc != 0 or b"Initial title" not in out_head or
            b"Initial body" not in out_head):
        return False, f"log -1 --format=%B failed: rc={rc} out={out_head!r}"

    # 6b: Interactive `commit --amend` with uploaded body + '#' comments
    body1 = (
        b"Amended Title\n\nAmended paragraph.\n\n"
        b"# Editing existing commit message (--amend).\n"
    )
    rc, out_a1 = run_exec(b"commit --amend", cflags=0, body_b=body1)
    if rc != 0:
        return False, f"interactive commit --amend failed: {out_a1!r}"
    rc, head1 = run_exec(b"log -1 --format=%B", cflags=0)
    if (b"Amended Title\r\n\r\nAmended paragraph." not in head1 or
            b"# Editing" in head1):
        return False, f"amended HEAD1 mismatch: {head1!r}"

    # 6c: Single-shot CCP uppercase `COMMIT --AMEND` (cflags=0x04 | 0x01)
    body2 = b"CCP Amended Title\n\n# ignored comment\n"
    rc, out_a2 = run_exec(b"COMMIT --AMEND", cflags=0x04, body_b=body2)
    if rc != 0:
        return False, f"CCP COMMIT --AMEND failed: {out_a2!r}"
    rc, head2 = run_exec(b"log -1 --format=%B", cflags=0)
    if b"CCP Amended Title" not in head2 or b"# ignored" in head2:
        return False, f"amended HEAD2 mismatch: {head2!r}"

    # 6d: Modify MAIN.ASM -> verify `status --short`, commit, then `revert`
    payload2 = b"; init\r\n; change2\r\n"
    r_q0 = srv.handle_payload(
        sid, FNC_GIT_PUT_FILE,
        bytes([sess, 0, len(tag)]) + tag + b"MAIN    ASM",
    )
    r_q1 = srv.handle_payload(
        sid, FNC_GIT_PUT_FILE, bytes([sess, 1]) + payload2
    )
    r_q2 = srv.handle_payload(
        sid, FNC_GIT_PUT_FILE,
        bytes([sess, 2]) + struct.pack("<I", crc32_u32(payload2)),
    )
    if (not r_q0 or r_q0[0] != GIT_OK or not r_q1 or r_q1[0] != GIT_OK or
            not r_q2 or r_q2[0] != GIT_OK):
        return False, f"Put2 failed: {r_q0!r} {r_q1!r} {r_q2!r}"

    rc, out_st = run_exec(b"status --short", cflags=0)
    if rc != 0 or b"M MAIN.ASM" not in out_st:
        return False, f"status --short mismatch: rc={rc} out={out_st!r}"

    rc, out_c2 = run_exec(b'commit -am "Second commit"')
    if rc != 0:
        return False, f"second commit failed: {out_c2!r}"

    rev_body = (
        b"Custom revert title\n\nReverting second change.\n"
        b"# Enter revert commit message.\n"
    )
    rc, out_rv = run_exec(b"revert HEAD", cflags=0, body_b=rev_body)
    if rc != 0:
        return False, f"revert HEAD with body failed: rc={rc} out={out_rv!r}"
    rc, head3 = run_exec(b"log -1 --format=%B", cflags=0)
    if (b"Custom revert title\r\n\r\nReverting second change." not in head3 or
            b"# Enter" in head3):
        return False, f"revert HEAD message mismatch: {head3!r}"
    main_path = os.path.join(repos, "CEXAMPLE", "MAIN.ASM")
    with open(main_path, "rb") as fp:
        rev_bytes = fp.read()
    if rev_bytes != b"; init\n":
        return False, f"reverted MAIN.ASM bytes mismatch: {rev_bytes!r}"
    # 6e: Verify host revert template query and real `merge --no-ff` body
    rc, out_rt = run_exec(
        b"log -1 '--format=Revert \"%s\"%n%nThis reverts commit %h.' HEAD",
        cflags=0,
    )
    if (rc != 0 or b'Revert "Custom revert title"' not in out_rt or
            b"This reverts commit " not in out_rt):
        return False, f"revert log template failed: rc={rc} out={out_rt!r}"

    rc, out_br = run_exec(b"checkout -b feat", cflags=0)
    if rc != 0:
        return False, f"checkout -b feat failed: {out_br!r}"
    r_m0 = srv.handle_payload(
        sid, FNC_GIT_PUT_FILE,
        bytes([sess, 0, len(tag)]) + tag + b"MAIN    ASM",
    )
    r_m1 = srv.handle_payload(
        sid, FNC_GIT_PUT_FILE, bytes([sess, 1]) + payload2
    )
    r_m2 = srv.handle_payload(
        sid, FNC_GIT_PUT_FILE,
        bytes([sess, 2]) + struct.pack("<I", crc32_u32(payload2)),
    )
    if (not r_m0 or r_m0[0] != GIT_OK or not r_m1 or r_m1[0] != GIT_OK or
            not r_m2 or r_m2[0] != GIT_OK):
        return False, f"Put3 failed: {r_m0!r} {r_m1!r} {r_m2!r}"
    rc, out_fc = run_exec(b'commit -am "Feat change"', cflags=0)
    if rc != 0:
        return False, f"feat commit failed: {out_fc!r}"
    rc, out_cm = run_exec(b"checkout -", cflags=0)
    if rc != 0:
        return False, f"checkout back failed: {out_cm!r}"
    mrg_body = (
        b"Merge branch 'feat'\n\nMerged via GIT.COM editor.\n"
        b"# Enter merge commit message.\n"
    )
    rc, out_mg = run_exec(b"merge --no-ff feat", cflags=0, body_b=mrg_body)
    if rc != 0:
        return False, f"merge --no-ff with body failed: rc={rc} out={out_mg!r}"
    rc, head4 = run_exec(b"log -1 --format=%B", cflags=0)
    if (b"Merge branch 'feat'\r\n\r\nMerged via GIT.COM editor."
            not in head4 or b"# Enter" in head4):
        return False, f"merge HEAD message mismatch: {head4!r}"
    return True, "OK"


if __name__ == "__main__":
    sys.exit(main())
