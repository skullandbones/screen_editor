#!/usr/bin/env python3
"""RomWBW Z80 Emulator Regression Test for GIT.PRL 80x24 & 120x40 Geometry.

Verifies Bugs 2.1.113-2.1.117 on unmodified SE.COM + DYNAMIC GIT.PRL using a
resident virtual HBIOS Unit 1 CP/NET-GIT responder (GITSIM.COM at 0xD000):
  Step 1: Assemble GITSIM.COM, inject binaries, boot RomWBW, launch SE.COM.
  Step 2: 80x24 About modal vertical centering (Row 8, Col 16) & 50-col title.
  Step 3: 80x24 GIT.PRL Login status bar (Row 24), centered modals, status bar
          width/enclosure (1+78+1=80, no ESC[K]), and clamped PgDn (17 rows).
  Step 4: 120x40 About/Login/Help/Repo centering, centered Row 40 status bar
          (21+78+21=120, no ESC[K]), 104-char command box (84-char roundtrip),
          and clamped 33-row PgDn (16-line step).
"""

import os
import pty
import re
import select
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
\t; State 7: EOT -> build response packet
\tXOR\tA
\tLD\t(TX_ST),A
\tCALL\tDISPATCH_RPC
\tJR\tHO_RET

HO_IDLE:
\tLD\tA,E
\tCP\t05H\t\t\t; ENQ -> ACK
\tJR\tZ,HO_ACK
\tCP\t01H\t\t\t; SOH -> header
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
\tLD\tA,(HDR_BUF+4)\t\t; SIZ = len - 1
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

; Build complete DRI FMT=0x81 response packet in RX_BUF
; Input: HL = payload ptr, B = payload len (1..128)
BUILD_RESP:
\tPUSH\tHL
\tPUSH\tBC
\tLD\tDE,RX_BUF
\tLD\tA,06H\t\t\t; ACK for client EOT
\tLD\t(DE),A
\tINC\tDE
\tLD\tA,05H\t\t\t; ENQ for host response
\tLD\t(DE),A
\tINC\tDE
\tLD\tC,0
\tLD\tA,01H\t\t\t; SOH (included in HCS)
\tCALL\tBR_CK
\tLD\tA,81H\t\t\t; FMT_EXT_RESP
\tCALL\tBR_CK
\tLD\tA,(HDR_BUF+2)\t\t; DID = req SID
\tCALL\tBR_CK
\tLD\tA,(HDR_BUF+1)\t\t; SID = req DID
\tCALL\tBR_CK
\tLD\tA,(HDR_BUF+3)\t\t; FNC
\tCALL\tBR_CK
\tLD\tA,B
\tDEC\tA\t\t\t; SIZ = len - 1
\tCALL\tBR_CK
\tLD\tA,C
\tNEG
\tLD\t(DE),A\t\t\t; HCS
\tINC\tDE
\tPOP\tBC
\tPOP\tHL
\tLD\tC,0
\tLD\tA,02H\t\t\t; STX (included in CKS)
\tCALL\tBR_CK
BR_PLP:
\tLD\tA,(HL)
\tINC\tHL
\tCALL\tBR_CK
\tDJNZ\tBR_PLP
\tLD\tA,03H\t\t\t; ETX (included in CKS)
\tCALL\tBR_CK
\tLD\tA,C
\tNEG
\tLD\t(DE),A\t\t\t; CKS
\tINC\tDE
\tLD\tA,04H\t\t\t; EOT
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
\tLD\tA,(HDR_BUF+3)\t\t; FNC
\tCP\t20H\t\t\t; GIT_PROBE
\tJR\tZ,RPC_PROBE
\tCP\t11H\t\t\t; CHALLENGE
\tJR\tZ,RPC_CHAL
\tCP\t12H\t\t\t; AUTH
\tJR\tZ,RPC_AUTH
\tCP\t21H\t\t\t; GIT_META
\tJR\tZ,RPC_META
\tCP\t22H\t\t\t; GIT_HASH
\tJR\tZ,RPC_HASH
\tCP\t25H\t\t\t; GIT_EXEC
\tJR\tZ,RPC_EXEC
\tCP\t26H\t\t\t; GIT_OUT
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
\tLD\tA,(REQ_PAY+1)\t\t; 0=CONFIG.GIT, 1=FILES.GIT
\tOR\tA
\tJR\tNZ,RM_EMPTY
\tLD\tA,(REQ_PAY+2)\t\t; off_lo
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
\t; REQ_PAY: [0]=sess [1]=sub [2]=flags [3]=tlen [4..]=tag, cmd
\tLD\tA,(REQ_PAY+3)
\tADD\tA,4
\tLD\tE,A
\tLD\tD,0
\tLD\tHL,REQ_PAY
\tADD\tHL,DE\t\t\t; HL = command string
\tLD\tA,(HDR_BUF+4)
\tINC\tA
\tSUB\tE\t\t\t; A = cmd_len
\tLD\t(SAVED_CLEN),A
\tLD\tB,A
\tLD\tA,(HL)
\tCP\t'l'\t\t\t; "log" -> 45 lines L01..L45
\tJR\tZ,RE_LOG
\tCP\t'e'\t\t\t; "echo ..." -> echo cmd
\tJR\tZ,RE_ECHO
\tXOR\tA
\tLD\t(OUT_MODE),A
\tJR\tRE_SEND
RE_LOG:
\tLD\tA,1
\tLD\t(OUT_MODE),A
\tJR\tRE_SEND
RE_ECHO:
\tLD\tA,2
\tLD\t(OUT_MODE),A
\tLD\tDE,ECHO_BUF
\tLD\tA,B
\tOR\tA
\tJR\tZ,RE_EC_NL
\tLD\tC,B
\tLD\tB,0
\tLDIR
RE_EC_NL:
\tLD\tA,0AH
\tLD\t(DE),A
\tINC\tDE
\tLD\tHL,SAVED_CLEN
\tINC\t(HL)
RE_SEND:
\tLD\tHL,RSP_EXEC
\tLD\tB,8
\tJP\tBUILD_RESP

RPC_OUT:
\tLD\tA,(OUT_MODE)
\tCP\t1
\tJR\tZ,RO_LOG
\tCP\t2
\tJR\tZ,RO_ECHO
\t; Mode 0: short status
\tLD\tA,(REQ_PAY+1)
\tOR\tA
\tJP\tNZ,RO_DONE
\tLD\tHL,RSP_ST_OUT
\tLD\tB,RSP_ST_END - RSP_ST_OUT
\tJP\tBUILD_RESP

RO_ECHO:
\tLD\tA,(REQ_PAY+1)
\tOR\tA
\tJP\tNZ,RO_DONE
\tLD\tHL,REQ_PAY
\tLD\t(HL),0
\tINC\tHL
\tLD\t(HL),0
\tINC\tHL
\tLD\t(HL),0
\tINC\tHL
\tLD\t(HL),0
\tINC\tHL
\tEX\tDE,HL
\tLD\tHL,ECHO_BUF
\tLD\tA,(SAVED_CLEN)
\tLD\tC,A
\tLD\tB,0
\tLDIR
\tLD\tA,(SAVED_CLEN)
\tADD\tA,4
\tLD\tB,A
\tLD\tHL,REQ_PAY
\tJP\tBUILD_RESP

RO_LOG:
\t; Stream 45 lines "L01\\n".."L45\\n" (4 bytes each = 180 bytes total)
\t; Emit 15 lines (60 bytes) per chunk using off_lo = 0, 60, 120
\tLD\tA,(REQ_PAY+1)
\tCP\t180
\tJP\tNC,RO_DONE
\tLD\tC,1\t\t\t; start line = 1
\tOR\tA
\tJR\tZ,ROL_GO
\tLD\tC,16\t\t\t; off=60 -> line 16
\tCP\t60
\tJR\tZ,ROL_GO
\tLD\tC,31\t\t\t; off=120 -> line 31
ROL_GO:
\tLD\tHL,REQ_PAY
\tLD\t(HL),0\t\t\t; rc=0
\tINC\tHL
\tLD\tA,C
\tCP\t31
\tLD\tA,1\t\t\t; more=1 for chunks 1 & 2
\tJR\tC,ROL_M
\tXOR\tA\t\t\t; more=0 on last chunk
ROL_M:
\tLD\t(HL),A
\tINC\tHL
\tLD\t(HL),0
\tINC\tHL
\tLD\t(HL),0
\tINC\tHL
\tLD\tB,15\t\t\t; 15 lines * 4 bytes = 60 bytes
ROL_LP:
\tLD\t(HL),'L'
\tINC\tHL
\tLD\tA,C
\tLD\tD,'0'
ROL_T:
\tCP\t10
\tJR\tC,ROL_D
\tSUB\t10
\tINC\tD
\tJR\tROL_T
ROL_D:
\tLD\t(HL),D
\tINC\tHL
\tADD\tA,'0'
\tLD\t(HL),A
\tINC\tHL
\tLD\t(HL),0AH
\tINC\tHL
\tINC\tC
\tDJNZ\tROL_LP
\tLD\tHL,REQ_PAY
\tLD\tB,64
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
RSP_ST_OUT:\tDB\t0,0,0,0,"On branch main",0AH
RSP_ST_END:
RSP_CFG:
\tDB\t0,0,0,0
\tDB\t"ACTIVE=DEMO",0DH,0AH
\tDB\t"[DEMO]",0DH,0AH,"EOL=CRLF",0DH,0AH
\tDB\t"[ALT]",0DH,0AH,"EOL=CRLF",0DH,0AH
RSP_CFG_END:

TX_ST:\t\tDB\t0
HDR_IDX:\tDB\t0
PAY_REM:\tDB\t0
RX_LEN:\t\tDB\t0
RX_PTR:\t\tDW\tRX_BUF
PAY_PTR:\tDW\tREQ_PAY
OUT_MODE:\tDB\t0
SAVED_CLEN:\tDB\t0
HDR_BUF:\tDS\t6,0
REQ_PAY:\tDS\t124,0
ECHO_BUF:\tDS\t100,0
RX_BUF:\t\tDS\t136,0

RES_END:
\tDEPHASE
"""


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


def drain(fd, duration=0.25):
    """Drain buffered PTY output without blocking."""
    out = b""
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        r, _, _ = select.select([fd], [], [], 0.04)
        if not r:
            continue
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
    return out


def parse_vt100_screen(raw: bytes, rows: int, cols: int):
    """Render ANSI CSI cursor positioning, clear, and SGR reverse into grid."""
    grid = [[" " for _ in range(cols)] for _ in range(rows)]
    rev_grid = [[False for _ in range(cols)] for _ in range(rows)]
    r = 0
    c = 0
    rev = False
    text = raw.decode("latin1", errors="replace")
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\x1b" and i + 1 < n and text[i + 1] == "[":
            m = re.match(r"\x1b\[([0-9;?]*)([A-Za-z])", text[i:])
            if m:
                params = m.group(1)
                cmd = m.group(2)
                i += len(m.group(0))
                if cmd in ("H", "f"):
                    parts = params.split(";") if params else []
                    row = int(parts[0]) if len(parts) >= 1 and parts[0] else 1
                    col = int(parts[1]) if len(parts) >= 2 and parts[1] else 1
                    r = max(0, min(rows - 1, row - 1))
                    c = max(0, min(cols - 1, col - 1))
                elif cmd == "J" and params in ("", "2"):
                    grid = [[" " for _ in range(cols)] for _ in range(rows)]
                    rev_grid = [[False for _ in range(cols)]
                                for _ in range(rows)]
                elif cmd == "K":
                    for x in range(c, cols):
                        grid[r][x] = " "
                        rev_grid[r][x] = False
                elif cmd == "m":
                    for p in (params.split(";") if params else ["0"]):
                        if p in ("", "0"):
                            rev = False
                        elif p == "7":
                            rev = True
                continue
        if ch == "\r":
            c = 0
        elif ch == "\n":
            r = min(rows - 1, r + 1)
        elif ch >= " ":
            if 0 <= r < rows and 0 <= c < cols:
                grid[r][c] = ch
                rev_grid[r][c] = rev
            c += 1
        i += 1
    return ["".join(row) for row in grid], rev_grid


def verify_status_row(raw: bytes, rows: int, cols: int, tag: str, label: str):
    """Assert canonical centered inverse-video status bar on Row HOST_ROWS."""
    geom = f"{cols:3d}x{rows}"
    if cols == 80:
        geom = " 80x24"
    else:
        geom = "120x40"
    pad = (cols - 78) // 2
    expected = (
        (" " * pad)
        + f"| GIT.PRL        | {geom} | CP/M  | ^K: Help        | "
        + f"Repo:{tag:<17s} |"
        + (" " * pad)
    )
    assert len(expected) == cols, f"Expected len {len(expected)} != {cols}"
    grid, rev = parse_vt100_screen(raw, rows, cols)
    got_line = grid[rows - 1]
    if got_line != expected:
        return (
            f"{label}: Row {rows} mismatch.\n"
            f"  want: {expected!r}\n  got : {got_line!r}"
        )
    if not all(rev[rows - 1]):
        first_off = next(idx for idx, v in enumerate(rev[rows - 1]) if not v)
        return (
            f"{label}: Row {rows} not 100% reverse video "
            f"(col {first_off + 1} non-reverse; ESC[K] leak?)."
        )
    return None


def main():
    t0 = time.monotonic()
    z80asm = resolve_tool(["tools", "z88dk", "bin", "z88dk-z80asm"])
    cpmrm = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmrm"])
    cpmcp = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmcp"])
    emu = resolve_tool(["tools", "rc2014_emu", "rc2014"])
    rom = resolve_tool(["tools", "romwbw_src", "Binary", "RC2014_std.rom"])

    print("[*] Step 1: Assembling GITSIM.COM, injecting binaries, and booting "
          "SE.COM...", flush=True)
    img = ensure_workspace_image()
    with tempfile.TemporaryDirectory() as tmpdir:
        sim_asm = os.path.join(tmpdir, "gitsim.asm")
        sim_com = os.path.join(tmpdir, "GITSIM.COM")
        cfg_file = os.path.join(tmpdir, "PLUGIN.CFG")
        git_cfg = os.path.join(tmpdir, "CONFIG.GIT")
        with open(sim_asm, "w", encoding="utf-8") as fh:
            fh.write(build_gitsim_asm())
        subprocess.run(
            [z80asm, "-b", f"-o={sim_com}", sim_asm],
            check=True,
        )
        # Ensure resident GITSIM fits cleanly inside CCP area (0xD000..0xD7FF)
        sim_sz = os.path.getsize(sim_com)
        if sim_sz > 2048:
            print(f"[-] Step 1: GITSIM.COM too large ({sim_sz}B > 2048B).",
                  flush=True)
            return 1
        with open(cfg_file, "wb") as fh:
            fh.write(b"SLOT0=GIT.PRL,DYNAMIC\r\n")
        with open(git_cfg, "wb") as fh:
            fh.write(
                b"ACTIVE=DEMO\r\n[DEMO]\r\nEOL=CRLF\r\n"
                b"[ALT]\r\nEOL=CRLF\r\n"
            )

        cpm_put(cpmrm, cpmcp, img, sim_com, "GITSIM.COM")
        cpm_put(cpmrm, cpmcp, img, os.path.join(REPO_ROOT, "SE.COM"), "SE.COM")
        cpm_put(
            cpmrm, cpmcp, img,
            os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL",
        )
        cpm_put(
            cpmrm, cpmcp, img,
            os.path.join(REPO_ROOT, "plugins", "GIT.PRL"), "GIT.PRL",
        )
        cpm_put(cpmrm, cpmcp, img, cfg_file, "PLUGIN.CFG")
        cpm_put(cpmrm, cpmcp, img, git_cfg, "CONFIG.GIT")

    master, slave = pty.openpty()
    proc = subprocess.Popen(
        [emu, "-b", "-r", rom, "-1", "-S", img],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)

    try:
        out = read_until(master, b"Boot [H=Help]:", timeout=10.0)
        if b"Boot [H=Help]:" not in out:
            print(f"[-] Step 1: Boot prompt not reached. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        os.write(master, b"c\r")
        read_until(master, b"B>", timeout=10.0)
        os.write(master, b"c:\r")
        read_until(master, b"C>", timeout=8.0)
        os.write(master, b"GITSIM\r")
        out = read_until(master, b"Col 0", timeout=20.0)
        if b"Col 0" not in out:
            print(f"[-] Step 1: SE.COM splash failed via GITSIM. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 1: GITSIM installed at 0xD000 and launched SE.COM.",
              flush=True)

        # Step 2: 80x24 About modal width & vertical centering (Bug 2.1.116)
        print("[*] Step 2: Checking 80x24 GIT.PRL About modal centering & "
              "50-col title...", flush=True)
        os.write(master, b"p")
        read_until(master, b"[ESC]=Exit", timeout=10.0)
        # Toggle Slot 0 (GIT.PRL) DYNAMIC -> RESIDENT so CAP_HAS_ABOUT loads
        os.write(master, b"m")
        out_res = read_until(master, b"[RESIDENT]", timeout=15.0)
        if b"[RESIDENT]" not in out_res:
            print(f"[-] Step 2: Failed toggling GIT.PRL to RESIDENT. "
                  f"Buffer: {repr(out_res[-400:])}", flush=True)
            return 1
        os.write(master, b"a")
        out_abt = read_until(master, b"Press any key to continue",
                             timeout=10.0)
        want_title = b"|              About GIT.PRL v1.1.0              |"
        if b"\x1b[8;16H" not in out_abt or want_title not in out_abt:
            print(f"[-] Step 2: 80x24 About modal mismatch. "
                  f"Buffer: {repr(out_abt[-400:])}", flush=True)
            return 1
        os.write(master, b" ")
        read_until(master, b"[ESC]=Exit", timeout=8.0)
        os.write(master, b"q")
        read_until(master, b"for about", timeout=8.0)
        print("[+] Step 2: 80x24 About modal verified at Row 8 Col 16 with "
              "50-char title.", flush=True)

        # Step 3: 80x24 GIT.PRL Login status bar, modals, main bar, PgDn clamp
        print("[*] Step 3: Testing 80x24 GIT.PRL Login, modals, status bar, "
              "and clamped PgDn...", flush=True)
        os.write(master, b"\x10")
        read_until(master, b"GIT", timeout=8.0)
        os.write(master, b"\r")
        out_lg80 = read_until(master, b"CP/NET-GIT Login", timeout=12.0)
        out_lg80 += drain(master, 0.3)
        if b"CP/NET-GIT Login" not in out_lg80:
            print(f"[-] Step 3: 80x24 Login screen not reached. "
                  f"Buffer: {repr(out_lg80[-400:])}", flush=True)
            return 1
        if b"\x1b[9;16H" not in out_lg80:
            print(f"[-] Step 3: 80x24 Login modal not centered at Row 9 Col 16."
                  f" Buffer: {repr(out_lg80[-400:])}", flush=True)
            return 1
        err = verify_status_row(out_lg80, 24, 80, "DEMO", "80x24 Login")
        if err:
            print(f"[-] Step 3: {err}\n  Buffer: {repr(out_lg80[-600:])}",
                  flush=True)
            return 1

        os.write(master, b"alice\tpass\r")
        out_ui80 = read_until(master, b"On branch main", timeout=15.0)
        sb_mark = b"^K: Help        | Repo:DEMO"
        if sb_mark not in out_ui80:
            out_ui80 += read_until(master, sb_mark, timeout=10.0)
        out_ui80 += drain(master, 0.35)
        err = verify_status_row(out_ui80, 24, 80, "DEMO", "80x24 Main")
        if err:
            print(f"[-] Step 3: {err}", flush=True)
            return 1

        # Ctrl+K Help modal (10 lines -> Row 7, Col 16)
        os.write(master, b"\x0b")
        out_h80 = read_until(master, b"CP/NET-GIT Key Help", timeout=8.0)
        if b"\x1b[7;16H" not in out_h80:
            print(f"[-] Step 3: 80x24 Help modal not at Row 7 Col 16. "
                  f"Buffer: {repr(out_h80[-300:])}", flush=True)
            return 1
        os.write(master, b" ")
        read_until(master, b"On branch main", timeout=8.0)

        # Ctrl+R Repo switcher (2 repos -> 7 lines -> Row 9, Col 16)
        os.write(master, b"\x12")
        out_r80 = read_until(master, b"Select Active Git Repository",
                             timeout=8.0)
        if b"\x1b[9;16H" not in out_r80:
            print(f"[-] Step 3: 80x24 Repo modal not at Row 9 Col 16. "
                  f"Buffer: {repr(out_r80[-300:])}", flush=True)
            return 1
        os.write(master, b"\x1b")
        read_until(master, b"On branch main", timeout=8.0)

        # Run 'log' (45 lines) and test 80x24 clamped PgDn (17-row viewport)
        os.write(master, b"log\r")
        out_log80 = read_until(master, b"L17", timeout=15.0)
        out_log80 += drain(master, 0.3)
        if b"L01" not in out_log80 or b"L17" not in out_log80:
            print(f"[-] Step 3: 80x24 log output missing L01..L17. "
                  f"Buffer: {repr(out_log80[-400:])}", flush=True)
            return 1
        # Press Ctrl+V once (step 6 -> L07..L23)
        os.write(master, b"\x16")
        out_p1 = read_until(master, b"L23", timeout=8.0)
        if b"L07" not in out_p1 or b"L23" not in out_p1:
            print(f"[-] Step 3: 80x24 PgDn step 6 failed. "
                  f"Buffer: {repr(out_p1[-300:])}", flush=True)
            return 1
        # Press Ctrl+V 8 more times -> must clamp at L29..L45 (never blank)
        out_clamp80 = b""
        for _ in range(8):
            os.write(master, b"\x16")
            out_clamp80 += drain(master, 0.25)
        if b"L29" not in out_clamp80 or b"L45" not in out_clamp80:
            print(f"[-] Step 3: 80x24 PgDn did not clamp at L29..L45. "
                  f"Buffer: {repr(out_clamp80[-400:])}", flush=True)
            return 1
        # One more Ctrl+V at EOF should be a no-op (empty redraw)
        out_noop80 = b""
        os.write(master, b"\x16")
        out_noop80 = drain(master, 0.35)
        if b"L45" in out_noop80:
            print(f"[-] Step 3: 80x24 PgDn redrew past EOF clamp. "
                  f"Buffer: {repr(out_noop80[-200:])}", flush=True)
            return 1

        os.write(master, b"\x1b")
        out_ex = read_until(master, b"for about", timeout=10.0)
        if b"Installed Plugins" in out_ex or b"[ESC]=Exit" in out_ex:
            os.write(master, b"\x1b")
            read_until(master, b"for about", timeout=8.0)
        print("[+] Step 3: 80x24 Login status bar, modals, main bar, and "
              "clamped PgDn verified.", flush=True)

        # Step 4: Switch to 120x40 and verify all 5 bugs
        print("[*] Step 4: Testing 120x40 About, Login, status bar, 104-char "
              "input box, and 33-row PgDn...", flush=True)
        os.write(master, b"2")
        out_120 = read_until(master, b"120x40", timeout=8.0)
        if b"120x40" not in out_120:
            print(f"[-] Step 4: Failed switching SE.COM to 120x40. "
                  f"Buffer: {repr(out_120[-300:])}", flush=True)
            return 1

        # 120x40 About modal (8 lines -> Row 16, Col 36)
        os.write(master, b"p")
        read_until(master, b"[ESC]=Exit", timeout=10.0)
        os.write(master, b"a")
        out_abt40 = read_until(master, b"Press any key to continue",
                               timeout=10.0)
        if b"\x1b[16;36H" not in out_abt40 or want_title not in out_abt40:
            print(f"[-] Step 4: 120x40 About modal mismatch. "
                  f"Buffer: {repr(out_abt40[-400:])}", flush=True)
            return 1
        os.write(master, b" ")
        read_until(master, b"[ESC]=Exit", timeout=8.0)
        os.write(master, b"q")
        read_until(master, b"for about", timeout=8.0)

        # Open GIT.PRL in 120x40
        os.write(master, b"\x10")
        read_until(master, b"GIT", timeout=8.0)
        os.write(master, b"\r")
        out_lg40 = read_until(master, b"CP/NET-GIT Login", timeout=12.0)
        out_lg40 += drain(master, 0.3)
        if b"\x1b[17;36H" not in out_lg40:
            print(f"[-] Step 4: 120x40 Login not centered at Row 17 Col 36. "
                  f"Buffer: {repr(out_lg40[-400:])}", flush=True)
            return 1
        err = verify_status_row(out_lg40, 40, 120, "DEMO", "120x40 Login")
        if err:
            print(f"[-] Step 4: {err}", flush=True)
            return 1

        os.write(master, b"alice\tpass\r")
        out_ui40 = read_until(master, b"On branch main", timeout=15.0)
        if sb_mark not in out_ui40:
            out_ui40 += read_until(master, sb_mark, timeout=10.0)
        out_ui40 += drain(master, 0.35)
        err = verify_status_row(out_ui40, 40, 120, "DEMO", "120x40 Main")
        if err:
            print(f"[-] Step 4: {err}", flush=True)
            return 1

        # Verify 120x40 command input box spans 104 inner chars (']' col 114)
        grid40, _ = parse_vt100_screen(out_ui40, 40, 120)
        cmd_row = grid40[36]  # Row 37 (0-based 36)
        if not cmd_row.startswith(" git > [ ") or cmd_row[113] != "]":
            print(f"[-] Step 4: 120x40 command box width wrong. "
                  f"Row 37: {cmd_row!r}", flush=True)
            return 1

        # 120x40 Help (Row 15, Col 36) & Repo switcher (Row 17, Col 36)
        os.write(master, b"\x0b")
        out_h40 = read_until(master, b"CP/NET-GIT Key Help", timeout=8.0)
        if b"\x1b[15;36H" not in out_h40:
            print(f"[-] Step 4: 120x40 Help modal not at Row 15 Col 36. "
                  f"Buffer: {repr(out_h40[-300:])}", flush=True)
            return 1
        os.write(master, b" ")
        read_until(master, b"On branch main", timeout=8.0)

        os.write(master, b"\x12")
        out_r40 = read_until(master, b"Select Active Git Repository",
                             timeout=8.0)
        if b"\x1b[17;36H" not in out_r40:
            print(f"[-] Step 4: 120x40 Repo modal not at Row 17 Col 36. "
                  f"Buffer: {repr(out_r40[-300:])}", flush=True)
            return 1
        os.write(master, b"\x1b")
        read_until(master, b"On branch main", timeout=8.0)

        # Bug 2.1.115: Send 84-char command (exceeds old 64-char limit!)
        long_cmd = (
            b"echo "
            b"0123456789abcdefghijklmnopqrstuvwxyz"
            b"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_END84!"
        )
        assert len(long_cmd) == 84
        for ch_b in long_cmd:
            os.write(master, bytes([ch_b]))
            time.sleep(0.005)
        os.write(master, b"\r")
        out_ec = read_until(master, b"_END84!", timeout=15.0)
        if long_cmd not in out_ec:
            print(f"[-] Step 4: 84-char command truncated in 120x40. "
                  f"Buffer: {repr(out_ec[-400:])}", flush=True)
            return 1

        # Bug 2.1.117: 120x40 33-row viewport & clamped PgDn (16-line step)
        os.write(master, b"log\r")
        out_log40 = read_until(master, b"L33", timeout=15.0)
        out_log40 += drain(master, 0.3)
        if b"L01" not in out_log40 or b"L33" not in out_log40:
            print(f"[-] Step 4: 120x40 log output missing L01..L33. "
                  f"Buffer: {repr(out_log40[-400:])}", flush=True)
            return 1
        # Single Ctrl+V (+16) clamps cleanly to 45 - 33 = 12 (L13..L45)
        os.write(master, b"\x16")
        out_pg40 = read_until(master, b"L45", timeout=8.0)
        if b"L13" not in out_pg40 or b"L45" not in out_pg40:
            print(f"[-] Step 4: 120x40 PgDn clamp failed (want L13..L45). "
                  f"Buffer: {repr(out_pg40[-400:])}", flush=True)
            return 1
        # Another Ctrl+V at EOF must be a no-op
        os.write(master, b"\x16")
        out_noop40 = drain(master, 0.35)
        if b"L45" in out_noop40:
            print(f"[-] Step 4: 120x40 PgDn redrew past EOF clamp. "
                  f"Buffer: {repr(out_noop40[-200:])}", flush=True)
            return 1
        # Ctrl+U returns cleanly to L01..L33
        os.write(master, b"\x15")
        out_up40 = read_until(master, b"L01", timeout=8.0)
        if b"L01" not in out_up40 or b"L33" not in out_up40:
            print(f"[-] Step 4: 120x40 PgUp failed to return to L01..L33. "
                  f"Buffer: {repr(out_up40[-400:])}", flush=True)
            return 1

        os.write(master, b"\x1b")
        time.sleep(0.2)
        os.write(master, b"q")
        time.sleep(0.2)
        print("[+] Step 4: 120x40 modals, centered Row 40 status bar, "
              "84-char command box, and 33-row clamped PgDn/PgUp verified.",
              flush=True)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        os.close(master)

    elapsed = time.monotonic() - t0
    print(f"[+] All GIT.PRL Geometry tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
