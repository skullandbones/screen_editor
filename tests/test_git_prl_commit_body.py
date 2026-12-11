#!/usr/bin/env python3
"""RomWBW Z80 Emulator Test for GIT.PRL Multi-Line Commit Title & Body.

Verifies end-to-end commit title + multi-line body handling on unmodified
SE.COM + DYNAMIC GIT.PRL using a resident virtual HBIOS Unit 1 CP/NET-GIT
responder (GITSIM.COM at 0xD000) and real host CpnetGitServer + git:
  Step 1: Assemble GITSIM.COM, inject binaries, boot RomWBW, launch SE.COM,
          and log into GIT.PRL.
  Step 2: Press Ctrl+E in GIT.PRL to open GITMSG.TMP in SE.COM via API +119,
          jump to bottom (Ctrl+G), enter a commit title, blank line, and
          multi-line body (> 200 bytes across 2 CP/M sectors), and save (^S).
  Step 3: Re-enter GIT.PRL, verify 'Body: GITMSG.TMP ready', run 'commit',
          verify multi-chunk BODY_APPEND streaming (chunks >= 3, reset_flag
          sequence valid, cflags=1), full body preservation in viewport, and
          auto-deletion ('Body: none (^E to edit)').
  Step 4: Run inline multi-'-m' commit ('commit -m "Title" -m "Body"') in
          GIT.PRL, verify cflags=0 and verbatim mixed-case command delivery,
          exit SE.COM, and confirm GITMSG.TMP is deleted from Drive C:.
  Step 5: Replay the exact GITMSG.TMP body (96-byte BODY_APPEND chunks) and
          inline multi-'-m' command through host CpnetGitServer against a
          real git repo and verify 'git log -1 --format=%B' matches exactly.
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

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_git import (
    CpnetGitService,
    FNC_GIT_EXEC,
    FNC_GIT_INIT_REPO,
    FNC_GIT_READ_OUT,
    GIT_OK,
)
from tests.hil.cpnet_term import (
    AUTH_MODE_WHITENED_PASS,
    CpnetTermService,
    FNC_TERM_AUTH,
    FNC_TERM_CHALLENGE,
    TERM_OK,
    create_auth_file_entry,
)

COMMIT_TITLE = "feat(z80): add multi-line commit body support"
COMMIT_BODY_LINES = [
    "Why:",
    "- Verify multi-sector GITMSG.TMP streaming via Ctrl+E.",
    "- Confirm title, blank line, and body survive commit.",
]
INLINE_MULTI_M_CMD = 'commit -m "Feat title" -m "Second paragraph body"'


def resolve_tool(rel_parts):
    """Locate assembler, cpmtools, emulator, or ROM binary."""
    candidates = [
        os.path.join(REPO_ROOT, *rel_parts),
        os.path.join(REPO_ROOT, "..", "..", *rel_parts),
        os.path.join(REPO_ROOT, "..", "..", "..", *rel_parts),
        os.path.join("/home/ai_user/projects/experiment/src", *rel_parts),
        os.path.join("/home/ai_user/projects/experiment", *rel_parts),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return candidates[0]


def cpm_put(cpmrm, cpmcp, img, src, dst):
    """Replace a file on CP/M Drive C: (wbw_hd1k_0)."""
    subprocess.run(
        [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    subprocess.run(
        [cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"],
        check=True,
    )


def ensure_workspace_image():
    """Return workspace-local sparse RomWBW disk image path."""
    img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    if not os.path.isfile(img):
        os.makedirs(os.path.dirname(img), exist_ok=True)
        golden = resolve_tool(
            ["tools", "romwbw_src", "Binary", "hd1k_combo.img"]
        )
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)
    return img


def build_gitsim_asm() -> str:
    """Build resident virtual HBIOS Unit 1 CP/NET-GIT responder at 0xD000."""
    return """; GITSIM.ASM - Virtual CP/NET-GIT Unit 1 responder at 0xD000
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
\tJP\tLAUNCH_SE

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
\tPUSH\tAF
\tLD\tA,B
\tCP\t0F8H
\tJR\tZ,HH_SYSGET
\tCP\t4
\tJR\tNC,HH_PASS
\tLD\tA,C
\tDEC\tA
\tJR\tNZ,HH_PASS
\tLD\tA,B
\tCP\t3
\tJR\tZ,HH_OST
\tCP\t2
\tJR\tZ,HH_IST
\tOR\tA
\tJR\tZ,HH_IN
\tPOP\tAF
\tJP\tHH_OUT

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

HH_OST:
\tPOP\tAF
\tLD\tA,1
\tRET

HH_IST:
\tPOP\tAF
\tLD\tA,(RX_LEN)
\tRET

HH_IN:
\tPOP\tAF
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
\tLD\tA,(TX_ST)
\tOR\tA
\tJR\tZ,HO_IDLE
\tDEC\tA
\tJR\tZ,HO_HDR
\tDEC\tA
\tJR\tZ,HO_HCK
\tDEC\tA
\tJR\tZ,HO_STX
\tDEC\tA
\tJR\tZ,HO_PAY
\tDEC\tA
\tJR\tZ,HO_ETX
\tDEC\tA
\tJR\tZ,HO_PCK
\tXOR\tA
\tLD\t(TX_ST),A
\tCALL\tDISPATCH_RPC
\tJR\tHO_RET

HO_IDLE:
\tLD\tA,E
\tCP\t05H
\tJR\tZ,HO_ACK
\tCP\t01H
\tJR\tNZ,HO_RET
\tLD\tA,1
\tLD\t(TX_ST),A
\tXOR\tA
\tLD\t(HDR_IDX),A
\tJR\tHO_RET

HO_ACK:
\tLD\tA,06H
\tCALL\tQUEUE_ONE
\tJR\tHO_RET

HO_HDR:
\tLD\tA,(HDR_IDX)
\tLD\tC,A
\tLD\tB,0
\tLD\tHL,HDR_BUF
\tADD\tHL,BC
\tLD\t(HL),E
\tINC\tA
\tLD\t(HDR_IDX),A
\tCP\t5
\tJR\tC,HO_RET
\tLD\tA,2
\tLD\t(TX_ST),A
\tJR\tHO_RET

HO_HCK:
\tLD\tA,3
\tLD\t(TX_ST),A
\tLD\tA,06H
\tCALL\tQUEUE_ONE
\tJR\tHO_RET

HO_STX:
\tLD\tA,4
\tLD\t(TX_ST),A
\tLD\tHL,REQ_PAY
\tLD\t(PAY_PTR),HL
\tLD\tA,(HDR_BUF+4)
\tINC\tA
\tLD\t(PAY_REM),A
\tJR\tHO_RET

HO_PAY:
\tLD\tHL,(PAY_PTR)
\tLD\t(HL),E
\tINC\tHL
\tLD\t(PAY_PTR),HL
\tLD\tHL,PAY_REM
\tDEC\t(HL)
\tJR\tNZ,HO_RET
\tLD\tA,5
\tLD\t(TX_ST),A
\tJR\tHO_RET

HO_ETX:
\tLD\tA,6
\tLD\t(TX_ST),A
\tJR\tHO_RET

HO_PCK:
\tLD\tA,7
\tLD\t(TX_ST),A
\tJR\tHO_RET

HO_RET:
\tPOP\tHL
\tPOP\tDE
\tPOP\tBC
\tXOR\tA
\tRET

QUEUE_ONE:
\tLD\tHL,RX_BUF
\tLD\t(HL),A
\tLD\t(RX_PTR),HL
\tLD\tA,1
\tLD\t(RX_LEN),A
\tRET

BUILD_RESP:
\tPUSH\tHL
\tPUSH\tBC
\tLD\tDE,RX_BUF
\tLD\tA,06H
\tLD\t(DE),A
\tINC\tDE
\tLD\tA,05H
\tLD\t(DE),A
\tINC\tDE
\tLD\tC,0
\tLD\tA,01H
\tCALL\tBR_CK
\tLD\tA,81H
\tCALL\tBR_CK
\tLD\tA,(HDR_BUF+2)
\tCALL\tBR_CK
\tLD\tA,(HDR_BUF+1)
\tCALL\tBR_CK
\tLD\tA,(HDR_BUF+3)
\tCALL\tBR_CK
\tLD\tA,B
\tDEC\tA
\tCALL\tBR_CK
\tLD\tA,C
\tNEG
\tLD\t(DE),A
\tINC\tDE
\tPOP\tBC
\tPOP\tHL
\tLD\tC,0
\tLD\tA,02H
\tCALL\tBR_CK
BR_PLP:
\tLD\tA,(HL)
\tINC\tHL
\tCALL\tBR_CK
\tDJNZ\tBR_PLP
\tLD\tA,03H
\tCALL\tBR_CK
\tLD\tA,C
\tNEG
\tLD\t(DE),A
\tINC\tDE
\tLD\tA,04H
\tLD\t(DE),A
\tINC\tDE
\tEX\tDE,HL
\tLD\tDE,RX_BUF
\tOR\tA
\tSBC\tHL,DE
\tLD\tA,L
\tLD\t(RX_LEN),A
\tLD\tHL,RX_BUF
\tLD\t(RX_PTR),HL
\tRET

BR_CK:
\tLD\t(DE),A
\tINC\tDE
\tADD\tA,C
\tLD\tC,A
\tRET

DISPATCH_RPC:
\tLD\tA,(HDR_BUF+3)
\tCP\t20H
\tJR\tZ,RPC_PROBE
\tCP\t11H
\tJR\tZ,RPC_CHAL
\tCP\t12H
\tJR\tZ,RPC_AUTH
\tCP\t21H
\tJR\tZ,RPC_META
\tCP\t22H
\tJR\tZ,RPC_HASH
\tCP\t25H
\tJR\tZ,RPC_EXEC
\tCP\t26H
\tJP\tZ,RPC_OUT
\tLD\tHL,RSP_OK1
\tLD\tB,1
\tJP\tBUILD_RESP

RPC_PROBE:
\tLD\tHL,RSP_PROBE
\tLD\tB,7
\tJP\tBUILD_RESP

RPC_CHAL:
\tLD\tHL,RSP_CHAL
\tLD\tB,17
\tJP\tBUILD_RESP

RPC_AUTH:
\tLD\tHL,RSP_AUTH
\tLD\tB,2
\tJP\tBUILD_RESP

RPC_META:
\tLD\tA,(REQ_PAY+1)
\tOR\tA
\tJR\tNZ,RM_EMPTY
\tLD\tA,(REQ_PAY+2)
\tOR\tA
\tJR\tNZ,RM_EMPTY
\tLD\tHL,RSP_CFG
\tLD\tB,RSP_CFG_END - RSP_CFG
\tJP\tBUILD_RESP
RM_EMPTY:
\tLD\tHL,RSP_META0
\tLD\tB,4
\tJP\tBUILD_RESP

RPC_HASH:
\tLD\tHL,RSP_HASH
\tLD\tB,4
\tJP\tBUILD_RESP

RPC_EXEC:
\tLD\tA,(REQ_PAY+1)
\tOR\tA
\tJR\tZ,RE_BODY
\tJP\tRE_CMD

; sub=0 BODY_APPEND: [sess, 0, reset_flag, data...]
RE_BODY:
\tLD\tA,(HDR_BUF+4)
\tINC\tA
\tSUB\t3
\tLD\tC,A
\tLD\tA,(REQ_PAY+2)
\tOR\tA
\tJR\tZ,REB_APP
\tLD\tHL,0
\tLD\t(BODY_LEN),HL
\tLD\tA,1
\tLD\t(BODY_CHUNKS),A
\tXOR\tA
\tLD\t(BODY_RST_BAD),A
\tJR\tREB_CP
REB_APP:
\tLD\tA,(BODY_CHUNKS)
\tOR\tA
\tJR\tNZ,REB_INC
\tLD\tA,1
\tLD\t(BODY_RST_BAD),A
REB_INC:
\tLD\tHL,BODY_CHUNKS
\tINC\t(HL)
REB_CP:
\tLD\tA,C
\tOR\tA
\tJR\tZ,REB_OK
\tLD\tB,A
\tLD\tDE,REQ_PAY+3
REB_LP:
\tLD\tHL,(BODY_LEN)
\tLD\tA,H
\tCP\t1
\tJR\tC,REB_ROOM
\tJR\tNZ,REB_OK
\tLD\tA,L
\tCP\t40H
\tJR\tNC,REB_OK
REB_ROOM:
\tPUSH\tHL
\tPUSH\tDE
\tLD\tDE,BODY_BUF
\tADD\tHL,DE
\tPOP\tDE
\tLD\tA,(DE)
\tLD\t(HL),A
\tINC\tDE
\tPOP\tHL
\tINC\tHL
\tLD\t(BODY_LEN),HL
\tDJNZ\tREB_LP
REB_OK:
\tLD\tHL,RSP_OK1
\tLD\tB,1
\tJP\tBUILD_RESP

; sub=1 RUN_CMD: [sess, 1, cflags, tlen, tag..., cmd...]
RE_CMD:
\tLD\tA,(REQ_PAY+2)
\tLD\t(LAST_CFLAGS),A
\tLD\tA,(REQ_PAY+3)
\tADD\tA,4
\tLD\tE,A
\tLD\tD,0
\tLD\tHL,REQ_PAY
\tADD\tHL,DE
\tLD\tA,(HDR_BUF+4)
\tINC\tA
\tSUB\tE
\tLD\tB,A
\tLD\tA,(LAST_CFLAGS)
\tAND\t01H
\tJR\tZ,REC_NOBODY
\t; Body commit: format RESP_HDR + BODY_BUF
\tLD\tA,1
\tLD\t(OUT_MODE),A
\tLD\tA,(BODY_CHUNKS)
\tCP\t10
\tJR\tC,REC_CHOK
\tLD\tA,9
REC_CHOK:
\tADD\tA,'0'
\tLD\t(RH_CHUNKS),A
\tLD\tA,(BODY_RST_BAD)
\tADD\tA,'0'
\tLD\t(RH_RST),A
\tLD\tA,(LAST_CFLAGS)
\tADD\tA,'0'
\tLD\t(RH_FLAGS),A
\tLD\tHL,(BODY_LEN)
\tLD\tDE,100
\tLD\tA,'0'
REC_100:
\tOR\tA
\tSBC\tHL,DE
\tJR\tC,REC_100D
\tINC\tA
\tJR\tREC_100
REC_100D:
\tADD\tHL,DE
\tLD\t(RH_LEN),A
\tLD\tA,L
\tLD\tD,'0'
REC_10:
\tCP\t10
\tJR\tC,REC_10D
\tSUB\t10
\tINC\tD
\tJR\tREC_10
REC_10D:
\tLD\tC,A
\tLD\tA,D
\tLD\t(RH_LEN+1),A
\tLD\tA,C
\tADD\tA,'0'
\tLD\t(RH_LEN+2),A
\tLD\tHL,(BODY_LEN)
\tLD\tDE,RESP_HDR_END - RESP_HDR
\tADD\tHL,DE
\tLD\t(RESP_TOTAL),HL
\tJR\tREC_SEND

REC_NOBODY:
\tLD\tA,(HL)
\tCP\t'c'
\tJR\tZ,REC_ECHO
\tCP\t'C'
\tJR\tZ,REC_ECHO
\tXOR\tA
\tLD\t(OUT_MODE),A
\tJR\tREC_SEND

REC_ECHO:
\tLD\tA,2
\tLD\t(OUT_MODE),A
\tLD\tA,(LAST_CFLAGS)
\tADD\tA,'0'
\tLD\t(CH_FLAGS),A
\tLD\tA,B
\tCP\t100
\tJR\tC,REC_CLOK
\tLD\tA,100
REC_CLOK:
\tLD\tC,A
\tLD\tB,0
\tLD\tDE,CMD_SAVE
\tOR\tA
\tJR\tZ,REC_CNL
\tPUSH\tBC
\tLDIR
\tPOP\tBC
REC_CNL:
\tLD\tA,0AH
\tLD\t(DE),A
\tLD\tHL,CMD_HDR_END - CMD_HDR + 1
\tADD\tHL,BC
\tLD\t(CMD_TOTAL),HL

REC_SEND:
\tLD\tHL,RSP_EXEC
\tLD\tB,8
\tJP\tBUILD_RESP

RPC_OUT:
\tLD\tA,(OUT_MODE)
\tCP\t1
\tJR\tZ,RO_BODY
\tCP\t2
\tJR\tZ,RO_CMD
\tLD\tHL,STR_ST_OUT
\tLD\t(STRM_BASE),HL
\tLD\tHL,STR_ST_END - STR_ST_OUT
\tLD\t(STRM_TOT),HL
\tJR\tSTREAM_OUT

RO_BODY:
\tLD\tHL,RESP_HDR
\tLD\t(STRM_BASE),HL
\tLD\tHL,(RESP_TOTAL)
\tLD\t(STRM_TOT),HL
\tJR\tSTREAM_OUT

RO_CMD:
\tLD\tHL,CMD_HDR
\tLD\t(STRM_BASE),HL
\tLD\tHL,(CMD_TOTAL)
\tLD\t(STRM_TOT),HL

STREAM_OUT:
\tLD\tA,(REQ_PAY+1)
\tLD\tE,A
\tLD\tA,(REQ_PAY+2)
\tLD\tD,A
\tLD\tHL,(STRM_TOT)
\tOR\tA
\tSBC\tHL,DE
\tJR\tC,RO_DONE
\tLD\tA,H
\tOR\tL
\tJR\tZ,RO_DONE
\tLD\tA,H
\tOR\tA
\tJR\tNZ,SO_CAP
\tLD\tA,L
\tCP\t65
\tJR\tC,SO_LAST
SO_CAP:
\tLD\tC,64
\tLD\tA,1
\tJR\tSO_GO
SO_LAST:
\tLD\tC,L
\tXOR\tA
SO_GO:
\tLD\tHL,REQ_PAY
\tLD\t(HL),0
\tINC\tHL
\tLD\t(HL),A
\tINC\tHL
\tLD\t(HL),0
\tINC\tHL
\tLD\t(HL),0
\tINC\tHL
\tPUSH\tBC
\tPUSH\tHL
\tLD\tHL,(STRM_BASE)
\tADD\tHL,DE
\tPOP\tDE
\tLD\tB,0
\tLDIR
\tPOP\tBC
\tLD\tA,C
\tADD\tA,4
\tLD\tB,A
\tLD\tHL,REQ_PAY
\tJP\tBUILD_RESP

RO_DONE:
\tLD\tHL,RSP_META0
\tLD\tB,4
\tJP\tBUILD_RESP

RSP_OK1:\tDB\t0
RSP_PROBE:\tDB\t0,'G','T',1,1,1,2
RSP_CHAL:\tDB\t0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16
RSP_AUTH:\tDB\t0,1
RSP_META0:\tDB\t0,0,0,0
RSP_HASH:\tDB\t0,0,0,0
RSP_EXEC:\tDB\t0,0,1,4,'m','a','i','n'
STR_ST_OUT:\tDB\t"On branch main",0AH
STR_ST_END:
RSP_CFG:
\tDB\t0,0,0,0
\tDB\t"ACTIVE=DEMO",0DH,0AH
\tDB\t"[DEMO]",0DH,0AH,"EOL=CRLF",0DH,0AH
RSP_CFG_END:

TX_ST:\t\tDB\t0
HDR_IDX:\tDB\t0
PAY_REM:\tDB\t0
RX_LEN:\t\tDB\t0
RX_PTR:\t\tDW\tRX_BUF
PAY_PTR:\tDW\tREQ_PAY
OUT_MODE:\tDB\t0
LAST_CFLAGS:\tDB\t0
BODY_CHUNKS:\tDB\t0
BODY_RST_BAD:\tDB\t0
BODY_LEN:\tDW\t0
RESP_TOTAL:\tDW\t0
CMD_TOTAL:\tDW\t0
STRM_BASE:\tDW\t0
STRM_TOT:\tDW\t0
HDR_BUF:\tDS\t6,0
REQ_PAY:\tDS\t124,0
RX_BUF:\t\tDS\t136,0

CMD_HDR:\tDB\t"CMD F="
CH_FLAGS:\tDB\t"0 "
CMD_HDR_END:
CMD_SAVE:\tDS\t104,0

RESP_HDR:\tDB\t"META C="
RH_CHUNKS:\tDB\t"0 R="
RH_RST:\t\tDB\t"0 F="
RH_FLAGS:\tDB\t"0 L="
RH_LEN:\t\tDB\t"000",0AH
RESP_HDR_END:
BODY_BUF:\tDS\t320,0

RES_END:
\tDEPHASE
"""


def drain(fd, duration=0.25):
    """Read any pending PTY bytes for up to duration seconds."""
    out = b""
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        rem = max(0.01, deadline - time.monotonic())
        r, _, _ = select.select([fd], [], [], rem)
        if not r:
            break
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
    return out


def read_until(fd, marker, timeout=15.0):
    """Read from PTY until marker bytes appear or timeout expires."""
    out = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rem = max(0.02, min(0.2, deadline - time.monotonic()))
        r, _, _ = select.select([fd], [], [], rem)
        if not r:
            if marker in out:
                break
            continue
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
        if marker in out:
            time.sleep(0.15)
            out += drain(fd, 0.2)
            break
    return out


def type_slow(fd, data, delay=0.04):
    """Send bytes with inter-character pacing for CP/M polled console."""
    for byte in data:
        os.write(fd, bytes([byte]))
        time.sleep(delay)


class AnsiScreen:
    """Minimal VT100/ANSI screen state tracker for 80x24 verification."""

    def __init__(self, rows=24, cols=80):
        self.rows = rows
        self.cols = cols
        self.grid = [[" "] * cols for _ in range(rows)]
        self.r = 0
        self.c = 0
        self.buf = ""

    def feed(self, raw_bytes):
        """Parse ANSI stream bytes into the 2D character grid."""
        self.buf += raw_bytes.decode("latin-1", errors="replace")
        i = 0
        n = len(self.buf)
        while i < n:
            ch = self.buf[i]
            if ch == "\x1b":
                if i + 1 >= n:
                    break
                if self.buf[i + 1] == "[":
                    m = re.match(r"\x1b\[([0-9;?]*)([A-Za-z])", self.buf[i:])
                    if not m:
                        if n - i < 16:
                            break
                        i += 2
                        continue
                    self._csi(m.group(1), m.group(2))
                    i += len(m.group(0))
                    continue
                i += 2
                continue
            if ch == "\r":
                self.c = 0
            elif ch == "\n":
                self.r = min(self.rows - 1, self.r + 1)
            elif ch == "\b":
                self.c = max(0, self.c - 1)
            elif " " <= ch <= "~":
                if 0 <= self.r < self.rows and 0 <= self.c < self.cols:
                    self.grid[self.r][self.c] = ch
                if self.c < self.cols - 1:
                    self.c += 1
            i += 1
        self.buf = self.buf[i:]

    def _csi(self, params, cmd):
        if cmd in ("H", "f"):
            parts = params.split(";") if params else []
            r = int(parts[0]) - 1 if len(parts) >= 1 and parts[0] else 0
            c = int(parts[1]) - 1 if len(parts) >= 2 and parts[1] else 0
            self.r = max(0, min(self.rows - 1, r))
            self.c = max(0, min(self.cols - 1, c))
        elif cmd == "J":
            if params in ("", "2"):
                self.grid = [
                    [" "] * self.cols for _ in range(self.rows)
                ]
        elif cmd == "K":
            if 0 <= self.r < self.rows:
                for x in range(self.c, self.cols):
                    self.grid[self.r][x] = " "

    def row(self, row_1based):
        """Return 1-based row text."""
        return "".join(self.grid[row_1based - 1])

    def dump(self):
        """Return numbered lines for diagnostic output."""
        return "\n".join(
            f"{idx:02d}|{self.row(idx).rstrip()}"
            for idx in range(1, self.rows + 1)
        )


def open_and_login_git_prl(master, scr):
    """Open GIT.PRL via Ctrl+P and complete login modal."""
    os.write(master, b"\x10")
    out = read_until(master, b"GIT", timeout=12.0)
    scr.feed(out)
    if b"GIT" not in out:
        return out, False
    os.write(master, b"\r")
    out_lg = read_until(master, b"CP/NET-GIT Login", timeout=15.0)
    scr.feed(out_lg)
    if b"CP/NET-GIT Login" not in out_lg:
        return out + out_lg, False
    type_slow(master, b"cpm\tpw1\r")
    out_ui = read_until(master, b"GIT.PRL", timeout=25.0)
    out_ui += drain(master, 0.4)
    scr.feed(out_ui)
    ok = (b"[GIT] Repo:DEMO" in out_ui and b"git > [" in out_ui)
    return out + out_lg + out_ui, ok


def run_host_git_replay(captured_body_cpm: bytes) -> bool:
    """Replay GIT.PRL body chunks & multi-'-m' cmd against real git."""
    with tempfile.TemporaryDirectory(prefix="git_prl_body_srv_") as tmp:
        root = os.path.join(tmp, "repos")
        os.makedirs(root, exist_ok=True)
        auth_file = os.path.join(tmp, "auth.txt")
        with open(auth_file, "w", encoding="ascii") as fp:
            fp.write(create_auth_file_entry("cpm", "pw1") + "\n")
        os.chmod(auth_file, 0o600)
        term = CpnetTermService(
            enabled=False,
            allowed_user="cpm",
            auth_file=auth_file,
            fail_delay_s=0.0,
            allow_ext_auth=True,
            allow_insecure_auth=True,
        )
        srv = CpnetGitService(
            enabled=True, git_root=root, term_service=term
        )
        sid = 0xFF
        r_ch = term.handle_payload(sid, FNC_TERM_CHALLENGE, b"")
        if r_ch[0] != TERM_OK:
            print(f"[-] Step 5: Challenge failed: {r_ch!r}", flush=True)
            return False
        sess = r_ch[1]
        nonce = r_ch[2:18]
        cred = bytes(
            b ^ nonce[i % len(nonce)] for i, b in enumerate(b"pw1")
        )
        r_au = term.handle_payload(
            sid, FNC_TERM_AUTH,
            bytes([sess, AUTH_MODE_WHITENED_PASS, 3]) + b"cpm"
            + bytes([len(cred)]) + cred,
        )
        if r_au[0] != TERM_OK:
            print(f"[-] Step 5: Auth failed: {r_au!r}", flush=True)
            return False

        # Initialize repo via FNC_GIT_INIT_REPO so DEMO tag is registered
        rsp_init = srv.handle_payload(
            sid, FNC_GIT_INIT_REPO,
            bytes([sess, 4]) + b"DEMO" + bytes([4]) + b"DEMO",
        )
        if not rsp_init or rsp_init[0] != GIT_OK:
            print(f"[-] Step 5: init DEMO failed: {rsp_init!r}", flush=True)
            return False
        repo = os.path.join(root, "DEMO")
        for cfg_cmd in (
            ["git", "config", "user.name", "RC2014 Test"],
            ["git", "config", "user.email", "rc2014@local"],
        ):
            subprocess.run(cfg_cmd, cwd=repo, check=True,
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)

        f1 = os.path.join(repo, "APP.ASM")
        with open(f1, "wb") as fp:
            fp.write(b"\tORG 0100H\n\tRET\n")
        subprocess.run(["git", "add", "APP.ASM"], cwd=repo, check=True)

        # Stream captured GITMSG.TMP in 96-byte BODY_APPEND chunks (as GIT.PRL)
        rst = 1
        for pos in range(0, len(captured_body_cpm), 96):
            chunk = captured_body_cpm[pos:pos + 96]
            rsp = srv.handle_payload(
                sid, FNC_GIT_EXEC, bytes([sess, 0, rst]) + chunk
            )
            rst = 0
            if rsp[0] != GIT_OK:
                print(f"[-] Step 5: BODY_APPEND failed: {rsp!r}", flush=True)
                return False

        tb = b"DEMO"
        rsp = srv.handle_payload(
            sid, FNC_GIT_EXEC,
            bytes([sess, 1, 0x01, len(tb)]) + tb + b"commit",
        )
        if len(rsp) < 2 or rsp[0] != GIT_OK or rsp[1] != 0:
            out = srv.handle_payload(
                sid, FNC_GIT_READ_OUT, bytes([sess, 0, 0])
            )
            print(f"[-] Step 5: GITMSG.TMP commit failed: rsp={rsp!r} "
                  f"out={out!r}", flush=True)
            return False

        got_msg1 = subprocess.run(
            ["git", "log", "-1", "--format=%B"],
            cwd=repo, check=True, capture_output=True, text=True,
        ).stdout.strip()
        exp_msg1 = (
            COMMIT_TITLE + "\n\n" + "\n".join(COMMIT_BODY_LINES)
        )
        if got_msg1 != exp_msg1:
            print(f"[-] Step 5: GITMSG.TMP commit mismatch! "
                  f"exp={exp_msg1!r} got={got_msg1!r}", flush=True)
            return False

        # Second commit: inline multi-'-m' command from GIT.PRL
        with open(f1, "wb") as fp:
            fp.write(b"\tORG 0100H\n\tNOP\n\tRET\n")
        subprocess.run(["git", "add", "APP.ASM"], cwd=repo, check=True)
        rsp2 = srv.handle_payload(
            sid, FNC_GIT_EXEC,
            bytes([sess, 1, 0x00, len(tb)]) + tb
            + INLINE_MULTI_M_CMD.encode("ascii"),
        )
        if len(rsp2) < 2 or rsp2[0] != GIT_OK or rsp2[1] != 0:
            out2 = srv.handle_payload(
                sid, FNC_GIT_READ_OUT, bytes([sess, 0, 0])
            )
            print(f"[-] Step 5: Inline -m commit failed: rsp={rsp2!r} "
                  f"out={out2!r}", flush=True)
            return False

        got_msg2 = subprocess.run(
            ["git", "log", "-1", "--format=%B"],
            cwd=repo, check=True, capture_output=True, text=True,
        ).stdout.strip()
        exp_msg2 = "Feat title\n\nSecond paragraph body"
        if got_msg2 != exp_msg2:
            print(f"[-] Step 5: Inline -m commit mismatch! "
                  f"exp={exp_msg2!r} got={got_msg2!r}", flush=True)
            return False
    return True


def main() -> bool:
    t0 = time.monotonic()
    emu = resolve_tool(["tools", "rc2014_emu", "rc2014"])
    rom = resolve_tool(["tools", "romwbw_src", "Binary", "RC2014_std.rom"])
    cpmcp = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmcp"])
    cpmrm = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmrm"])
    cpmls = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmls"])
    z80asm = resolve_tool(["tools", "z88dk", "bin", "z88dk-z80asm"])
    img = ensure_workspace_image()

    print("[*] Step 1: Assembling GITSIM.COM, injecting binaries, and "
          "launching GIT.PRL...", flush=True)
    with tempfile.TemporaryDirectory(prefix="git_prl_body_") as tmp:
        sim_asm = os.path.join(tmp, "gitsim.asm")
        sim_com = os.path.join(tmp, "GITSIM.COM")
        with open(sim_asm, "w", encoding="ascii") as fp:
            fp.write(build_gitsim_asm())
        res = subprocess.run(
            [z80asm, "-b", f"-o={sim_com}", sim_asm],
            capture_output=True, text=True,
        )
        if res.returncode != 0:
            print(f"[-] Step 1: GITSIM assembly failed: {res.stderr}",
                  flush=True)
            return False
        sim_sz = os.path.getsize(sim_com)
        if sim_sz > 2048:
            print(f"[-] Step 1: GITSIM.COM too large ({sim_sz}B > 2048B).",
                  flush=True)
            return False

        cfg_path = os.path.join(tmp, "PLUGIN.CFG")
        cfg_raw = (
            b"SLOT0=GIT.PRL,DYNAMIC\r\n"
            b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
            b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
        )
        cfg_raw += b"\x1a" * (256 - len(cfg_raw))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_raw)

        for stale in ("CONFIG.GIT", "FILES.GIT", "GITMSG.TMP"):
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=False,
            )
        for src, dst in [
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "GIT.PRL"), "GIT.PRL"),
            (cfg_path, "PLUGIN.CFG"),
            (sim_com, "GITSIM.COM"),
        ]:
            cpm_put(cpmrm, cpmcp, img, src, dst)

        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        scr = AnsiScreen(24, 80)
        captured_body_lines = []
        try:
            read_until(master, b"Boot [H=Help]:", timeout=20.0)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=20.0)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain(master, 0.25)

            type_slow(master, b"GITSIM\r")
            out_sp = read_until(master, b"for about", timeout=20.0)
            if b"for about" not in out_sp:
                print(f"[-] Step 1: SE.COM splash missing. "
                      f"Buffer: {repr(out_sp[-250:])}", flush=True)
                return False
            drain(master, 0.3)

            out_lg, ok_lg = open_and_login_git_prl(master, scr)
            if not ok_lg:
                print(f"[-] Step 1: GIT.PRL launch/login failed. "
                      f"Buffer: {repr(out_lg[-300:])}", flush=True)
                return False
            print(f"[+] Step 1: GITSIM ({sim_sz}B), SE.COM, and GIT.PRL "
                  "login ready.", flush=True)

            # ---- Step 2: Ctrl+E -> Edit multi-line GITMSG.TMP in SE.COM ----
            print("[*] Step 2: Pressing Ctrl+E to edit title & multi-line "
                  "body in GITMSG.TMP...", flush=True)
            os.write(master, b"\x05")
            out_ed = read_until(master, b"^K: Editor keys", timeout=25.0)
            out_ed += read_until(master, b"Line    1/3", timeout=8.0)
            out_ed += drain(master, 0.3)
            if (b"GITMSG.TMP" not in out_ed
                    or b"Enter Git commit message" not in out_ed):
                print(f"[-] Step 2: Ctrl+E failed to open GITMSG.TMP. "
                      f"Buffer: {repr(out_ed[-300:])}", flush=True)
                return False

            # Jump to bottom (Ctrl+G) below '#' template header and wait
            os.write(master, b"\x07")
            out_jmp = read_until(master, b"Line    3/3", timeout=6.0)
            out_jmp += drain(master, 0.25)
            if b"Line    3/3" not in out_jmp:
                print(f"[-] Step 2: Ctrl+G failed to jump to Line 3/3 "
                      f"(SE.COM not in Editor Mode). "
                      f"Buffer: {repr(out_jmp)}", flush=True)
                return False

            typed_msg = (
                COMMIT_TITLE + "\r\r"
                + "\r".join(COMMIT_BODY_LINES) + "\r"
            )
            type_slow(master, typed_msg.encode("ascii"), delay=0.05)
            time.sleep(0.4)

            # Save GITMSG.TMP (^S -> Enter -> 'y' on overwrite prompt)
            os.write(master, b"\x13")
            out_sv = read_until(master, b"Enter filename to save",
                                timeout=12.0)
            drain(master, 0.2)
            os.write(master, b"\r")
            out_sv += read_until(master, b"Overwrite", timeout=4.0)
            if b"Overwrite" in out_sv or b"(Y/N)" in out_sv:
                os.write(master, b"y")
            out_sv += read_until(master, b"^K:", timeout=12.0)
            out_sv += drain(master, 0.3)
            if b"^K:" not in out_sv:
                print(f"[-] Step 2: Failed saving GITMSG.TMP. "
                      f"Buffer: {repr(out_sv[-300:])}", flush=True)
                return False
            print("[+] Step 2: Saved title, blank line, and 3-line body "
                  "to GITMSG.TMP.", flush=True)

            # ---- Step 3: Re-enter GIT.PRL & execute multi-chunk commit ----
            print("[*] Step 3: Re-entering GIT.PRL and committing "
                  "GITMSG.TMP body...", flush=True)
            scr = AnsiScreen(24, 80)
            out_re, ok_re = open_and_login_git_prl(master, scr)
            if not ok_re or b"GITMSG.TMP ready" not in out_re:
                print(f"[-] Step 3: GITMSG.TMP not detected on re-entry. "
                      f"Buffer: {repr(out_re[-350:])}", flush=True)
                return False

            type_slow(master, b"commit\r")
            out_cm = read_until(master, b"Body: none", timeout=25.0)
            out_cm += drain(master, 0.5)
            scr.feed(out_cm)

            vp_rows = [scr.row(r).strip() for r in range(3, 20)]
            meta_line = vp_rows[0] if vp_rows else ""
            m_meta = re.match(
                r"^META C=(\d+) R=(\d+) F=(\d+) L=(\d+)$", meta_line
            )
            if not m_meta:
                print(f"[-] Step 3: Missing META header in viewport. "
                      f"Screen:\n{scr.dump()}", flush=True)
                return False
            chunks = int(m_meta.group(1))
            rst_bad = int(m_meta.group(2))
            cflags = int(m_meta.group(3))
            body_len = int(m_meta.group(4))
            if chunks < 3 or rst_bad != 0 or cflags != 1 or body_len < 200:
                print(f"[-] Step 3: Unexpected BODY_APPEND metadata "
                      f"(C={chunks} R={rst_bad} F={cflags} L={body_len}). "
                      f"Screen:\n{scr.dump()}", flush=True)
                return False

            # Verify every expected line rendered cleanly in viewport order
            non_empty = [ln for ln in vp_rows[1:] if ln]
            expected_seq = [
                "# Enter Git commit message below.",
                "# Save (^S) then return to GIT.PRL (^P).",
                COMMIT_TITLE,
            ] + COMMIT_BODY_LINES
            for exp_ln in expected_seq:
                if exp_ln not in non_empty:
                    print(f"[-] Step 3: Missing line {exp_ln!r} in viewport. "
                          f"Screen:\n{scr.dump()}", flush=True)
                    return False
            title_idx = vp_rows.index(COMMIT_TITLE)
            why_idx = vp_rows.index("Why:")
            if why_idx != title_idx + 2 or vp_rows[title_idx + 1] != "":
                print(f"[-] Step 3: Blank separator line between title and "
                      f"body missing! Screen:\n{scr.dump()}", flush=True)
                return False
            if "Body: none (^E to edit)" not in scr.row(23):
                print(f"[-] Step 3: Info bar did not clear GITMSG.TMP state. "
                      f"Row 23: {scr.row(23)!r}", flush=True)
                return False

            # Capture exact rendered GITMSG.TMP lines (up to last non-empty)
            last_idx = max(
                i for i, ln in enumerate(vp_rows) if i >= 1 and ln
            )
            captured_body_lines = vp_rows[1:last_idx + 1]
            print(f"[+] Step 3: Multi-sector GITMSG.TMP commit verified "
                  f"(chunks={chunks}, len={body_len}B, cflags=1, auto-del).",
                  flush=True)

            # ---- Step 4: Inline multi-'-m' commit & Drive C: cleanup ----
            print("[*] Step 4: Testing inline multi-'-m' commit and "
                  "verifying GITMSG.TMP deletion...", flush=True)
            type_slow(master, (INLINE_MULTI_M_CMD + "\r").encode("ascii"))
            out_im = read_until(master, b"CMD F=0", timeout=20.0)
            out_im += drain(master, 0.5)
            scr.feed(out_im)

            want_cmd = f"CMD F=0 {INLINE_MULTI_M_CMD}"
            if want_cmd not in scr.row(3):
                print(f"[-] Step 4: Inline multi-'-m' command mismatch. "
                      f"Expected {want_cmd!r}, got Row 3: {scr.row(3)!r}\n"
                      f"Screen:\n{scr.dump()}", flush=True)
                return False

            # Exit GIT.PRL (ESC) and SE.COM (^Q)
            os.write(master, b"\x1b")
            read_until(master, b"^K:", timeout=12.0)
            os.write(master, b"\x11")
            out_q = read_until(master, b"C>", timeout=10.0)
            if b"C>" not in out_q:
                os.write(master, b"n")
                read_until(master, b"C>", timeout=8.0)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
            os.close(master)

        ls_res = subprocess.run(
            [cpmls, "-f", "wbw_hd1k_0", img],
            check=True, capture_output=True, text=True,
        )
        if "gitmsg.tmp" in ls_res.stdout.lower():
            print(f"[-] Step 4: GITMSG.TMP still exists on Drive C:! "
                  f"Buffer: {ls_res.stdout!r}", flush=True)
            return False
        print("[+] Step 4: Inline multi-'-m' command preserved verbatim and "
              "GITMSG.TMP deleted from Drive C:.", flush=True)

    # ---- Step 5: Replay exact payload through host CpnetGitServer + git ----
    print("[*] Step 5: Replaying captured GITMSG.TMP & multi-'-m' commits "
          "through host CpnetGitServer...", flush=True)
    captured_cpm = ("\r\n".join(captured_body_lines) + "\r\n").encode("ascii")
    if not run_host_git_replay(captured_cpm):
        return False
    print("[+] Step 5: Real git repo commits verified exact title, blank "
          "line, body, and '#' stripping.", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All GIT.PRL Commit Body tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
