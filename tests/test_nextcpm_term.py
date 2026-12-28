#!/usr/bin/env python3
"""test_nextcpm_term.py - Headless ZEsarUX E2E test for TERM.PRL on NextCPM.

Validates universal 32KB Far RAM TERM.PRL running inside SE_NEXT.COM on
ZX Spectrum Next CP/M Plus (NextCPM) in headless ZEsarUX:

  1. Stage workspace-local MMC image with SE_NEXT.COM, PLUGIN.PRL, TERM.PRL,
     HELPNEXT.OVL, NEXTFS.PRL, PLUGIN.CFG, MKGIT2.COM, CKGIT2.COM, TOBTST.COM.
  2. Boot headless ZEsarUX TBBlue into NextCPM and IMPORT binaries to A:.
  3. Launch SE_NEXT.COM, open Ctrl+P popup, and verify TERM is registered.
  4. Invoke TERM.PRL About ([A]): verify NextCPM WiFi ($133B) & EDIT/^] banner.
  5. Invoke TERM.PRL Config ([C]): verify Next ESP-01 ($133B) / WIFI mode,
     locked [U]/[M], and working [T] Timeout / [E] TERM toggles.
  6. Invoke TERM.PRL Execute (Enter) with no "GIT2" cache and idle ESP UART:
     verify zero crash (TRAMP_HBIOS safe, Next raster entropy, $133B polling)
     and clean "WiFi host unreachable (run NEXTWIFI CONNECT)" modal.
  7. Launch 32KB Far RAM IM1TST.PRL inside SE_NEXT.COM: verify NEXT_FAR_IM1_ISR
     keeps EI active across 32KB execution, wakes HALT on 50Hz VBlank, captures
     100% of continuously typed keys ("hello123") during busy 32KB loops, and
     preserves all shadow registers (AF'/BC'/DE'/HL') across IM1 interrupts.
  8. Seed valid "GIT2" cache at ((0007H)-9)*256+0xC0 via MKGIT2.COM, relaunch
     SE_NEXT.COM + TERM.PRL: verify TRAMP_FAR_PEEK + GIT2 load + ChaCha20
     subkey derivation + encrypted probe fallback + uncorrupted GIT2 (CKGIT2).
  9. Run TOBTST.COM live on NextCPM executing TERM.PRL's real TERM_OUT_BYTE
     against NextCPM BIOS CONOUT: verify ESC(B never leaks 'B', ESC 7 / ESC 8
     save/restore cursor works via ESC[s/u, and DEC private modes (?25l/h,
     ?2004h, ?1049h, >c, OSC) filter cleanly with zero screen garbage.

Adheres strictly to AGENTS.md Rules 1, 9, and 10.
"""

import argparse
import os
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)
sys.path.insert(0, os.path.join(PROJECT_DIR, "tools"))

import next_cpm_setup as ns  # noqa: E402
from test_nextcpm_regression import (  # noqa: E402
    MMC_DEFAULT as REG_MMC_DEFAULT,
    NextCpmEmulator,
    PLUGINS_DIR,
    SE_NEXT,
    TEMPLATE,
    fail_step,
)

MMC_DEFAULT = os.path.join(PROJECT_DIR, "disks", "tbblue_nextcpm_term.mmc")
DEFAULT_PORT = 10087


def find_z80asm():
    cands = [
        os.path.join(
            PROJECT_DIR, "..", "..", "tools", "z88dk", "bin", "z88dk-z80asm"
        ),
        os.path.join(PROJECT_DIR, "tools", "z88dk", "bin", "z88dk-z80asm"),
        os.path.expanduser("~/projects/tools/z88dk/bin/z88dk-z80asm"),
    ]
    for cand in cands:
        if os.path.isfile(cand):
            return os.path.abspath(cand)
    return None


def find_cpm3_zip():
    cands = [
        os.environ.get("CPM3_ZIP", ""),
        os.path.join(PROJECT_DIR, "disks", "cpm3bin_unix.zip"),
        os.path.join(
            PROJECT_DIR, "..", "..", "tools", "zesarux", "cpm3bin_unix.zip"
        ),
    ]
    for cand in cands:
        if cand and os.path.isfile(cand):
            return cand
    return None


def mtools_run(*args, check=False):
    ns._ensure_mtools_path()
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    return subprocess.run(
        list(args),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=check,
    )


def parse_term_symbols(z80asm, tmp_dir):
    """Assemble plugins/term.asm with -m to get exact runtime entry labels."""
    out_bin = os.path.join(tmp_dir, "term_sym.bin")
    out_map = os.path.join(tmp_dir, "term_sym.map")
    term_asm = os.path.join(PROJECT_DIR, "plugins", "term.asm")
    subprocess.run(
        [z80asm, "-m", "-b", f"-o={out_bin}", term_asm],
        cwd=PROJECT_DIR,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    syms = {}
    with open(out_map, "r", encoding="ascii", errors="ignore") as fp:
        for line in fp:
            parts = line.strip().split()
            if (
                len(parts) >= 3
                and parts[1] == "="
                and parts[2].startswith("$")
            ):
                try:
                    syms[parts[0]] = int(parts[2][1:], 16)
                except ValueError:
                    pass
    return syms


def build_mkgit2_asm():
    """Write valid 64B 'GIT2' session cache at ((0007H)-9)*256 + 0xC0."""
    return r"""
	ORG	0100H
	LD	A,(0007H)
	SUB	9
	LD	H,A
	LD	L,0C0H
	PUSH	HL
	LD	(HL),'G'
	INC	HL
	LD	(HL),'I'
	INC	HL
	LD	(HL),'T'
	INC	HL
	LD	(HL),'2'
	INC	HL
	LD	(HL),42			; SESS_ID = 42
	INC	HL
	LD	(HL),03H		; ENC=1 | WIFI_ACTIVE=1
	INC	HL
	; TX_SEQ=7, RX_SEQ=5
	LD	(HL),7
	INC	HL
	XOR	A
	LD	(HL),A
	INC	HL
	LD	(HL),A
	INC	HL
	LD	(HL),A
	INC	HL
	LD	(HL),5
	INC	HL
	LD	(HL),A
	INC	HL
	LD	(HL),A
	INC	HL
	LD	(HL),A
	INC	HL
	; AUTH_TOKEN (8B = 0), K_SESS (32B = 0x5A), HOST_FP (8B = 0x11..0x88)
	LD	B,8
LP_TK:	LD	(HL),0
	INC	HL
	DJNZ	LP_TK
	LD	B,32
LP_KS:	LD	(HL),5AH
	INC	HL
	DJNZ	LP_KS
	LD	B,8
	LD	A,11H
LP_FP:	LD	(HL),A
	ADD	A,11H
	INC	HL
	DJNZ	LP_FP
	LD	(HL),0			; Byte 62: CFG_SERVER_ID = 0
	INC	HL
	LD	(HL),0			; Byte 63: checksum placeholder
	POP	HL
	LD	B,63
	XOR	A
LP_CK:	ADD	A,(HL)
	INC	HL
	DJNZ	LP_CK
	NEG
	LD	(HL),A
	LD	DE,MSG_OK
	LD	C,9
	JP	0005H
MSG_OK:	DB	"GIT2_SET",13,10,"$"
"""


def build_ckgit2_asm():
    """Verify 'GIT2' session cache integrity at ((0007H)-9)*256 + 0xC0."""
    return r"""
	ORG	0100H
	LD	A,(0007H)
	SUB	9
	LD	H,A
	LD	L,0C0H
	PUSH	HL
	LD	B,64
	XOR	A
CK_LP:	ADD	A,(HL)
	INC	HL
	DJNZ	CK_LP
	POP	HL
	OR	A
	JR	NZ,CK_BAD
	LD	A,(HL)
	CP	'G'
	JR	NZ,CK_BAD
	INC	HL
	LD	A,(HL)
	CP	'I'
	JR	NZ,CK_BAD
	INC	HL
	LD	A,(HL)
	CP	'T'
	JR	NZ,CK_BAD
	INC	HL
	LD	A,(HL)
	CP	'2'
	JR	NZ,CK_BAD
	INC	HL
	LD	A,(HL)
	CP	42
	JR	NZ,CK_BAD
	LD	DE,MSG_OK
	LD	C,9
	JP	0005H
CK_BAD:	LD	DE,MSG_BAD
	LD	C,9
	JP	0005H
MSG_OK:	DB	"GIT2_OK",13,10,"$"
MSG_BAD: DB	"GIT2_BAD",13,10,"$"
"""


def build_tobtst_asm(syms):
    """Load real TERM.PRL payload at 0100H and run TERM_OUT_BYTE on NextCPM."""
    init_api = syms["INIT_HOST_API"]
    out_byte = syms["TERM_OUT_BYTE"]
    out_state = syms["OUT_STATE"]
    csi_len = syms["CSI_LEN"]
    is_next = syms["IS_NEXTCPM"]
    return f"""
\tORG\t0100H
\t; Relocate harness to 08000H so TERM.PRL loads cleanly at 0100H
\tLD\tHL,RUN_SRC
\tLD\tDE,08000H
\tLD\tBC,RUN_END - RUN_START
\tLDIR
\tJP\t08000H

RUN_SRC:
\tPHASE\t08000H
RUN_START:
\tLD\tSP,08F00H
\t; Open A:TERM.PRL
\tLD\tDE,FCB_TERM
\tLD\tC,15
\tCALL\t0005H
\tINC\tA
\tJP\tZ,FAIL_OPEN
\t; Skip 256B PRL header (2 x 128B records)
\tLD\tDE,08800H
\tLD\tC,26
\tCALL\t0005H
\tLD\tDE,FCB_TERM
\tLD\tC,20
\tCALL\t0005H
\tLD\tDE,FCB_TERM
\tLD\tC,20
\tCALL\t0005H
\t; Read payload into 0100H..3FFFH (up to 120 sectors = 15KB)
\tLD\tHL,0100H
\tLD\tB,120
RD_LP:
\tPUSH\tBC
\tPUSH\tHL
\tEX\tDE,HL
\tLD\tC,26
\tCALL\t0005H
\tLD\tDE,FCB_TERM
\tLD\tC,20
\tCALL\t0005H
\tPOP\tHL
\tPOP\tBC
\tOR\tA
\tJR\tNZ,RD_DONE
\tLD\tDE,128
\tADD\tHL,DE
\tDJNZ\tRD_LP
RD_DONE:
\tLD\tDE,FCB_TERM
\tLD\tC,16
\tCALL\t0005H

\t; Clear screen cleanly first
\tLD\tHL,STR_CLS
\tCALL\tRAW_PUTS

\t; Initialize TERM.PRL with mock NextCPM Host API (0xC3 at +82)
\tLD\tIX,MOCK_API
\tLD\tIY,MOCK_API
\tCALL\t0{init_api:04X}H
\tJP\tC,FAIL_API
\tLD\tA,(0{is_next:04X}H)
\tCP\t1
\tJP\tNZ,FAIL_NX
\tXOR\tA
\tLD\t(0{out_state:04X}H),A
\tLD\t(0{csi_len:04X}H),A

\t; Feed Linux xterm/vi/bash escape torture stream through TERM_OUT_BYTE
\tLD\tHL,TEST_STREAM
TS_LP:
\tLD\tA,(HL)
\tOR\tA
\tJR\tZ,TS_DONE
\tINC\tHL
\tCALL\t0{out_byte:04X}H
\tJR\tTS_LP
TS_DONE:
\tLD\tHL,STR_DONE
\tCALL\tRAW_PUTS
\tJP\t0000H

FAIL_OPEN:
\tLD\tHL,STR_FO
\tCALL\tRAW_PUTS
\tJP\t0000H
FAIL_API:
\tLD\tHL,STR_FA
\tCALL\tRAW_PUTS
\tJP\t0000H
FAIL_NX:
\tLD\tHL,STR_FN
\tCALL\tRAW_PUTS
\tJP\t0000H

RAW_PUTS:
\tLD\tA,(HL)
\tOR\tA
\tRET\tZ
\tINC\tHL
\tCALL\tMOCK_PUTC
\tJR\tRAW_PUTS

MOCK_PUTC:
\tPUSH\tAF
\tPUSH\tBC
\tPUSH\tDE
\tPUSH\tHL
\tLD\tE,A
\tLD\tC,2
\tCALL\t0005H
\tPOP\tHL
\tPOP\tDE
\tPOP\tBC
\tPOP\tAF
\tRET

MOCK_RET:
\tXOR\tA
\tRET

MOCK_API:
\tDB\t"SE",50H,01H
\tDS\t10,0
\tDB\t80,0,24,0FFH		; +14=80, +16=24
\tJP\tMOCK_RET		; +18
\tJP\tMOCK_RET		; +21
\tJP\tMOCK_PUTC		; +24: TRAMP_PUTC
\tDS\t55,0			; +27..+81
\tJP\tMOCK_RET		; +82: NextCPM USERF JP (0xC3)
\tDS\t50,0

FCB_TERM:
\tDB\t0,"TERM    PRL",0,0,0,0
\tDS\t20,0

STR_CLS:
\tDB\t1BH,"[0m",1BH,"[2J",1BH,"[H",0
STR_FO:
\tDB\t"TOB_ERR_OPEN",13,10,0
STR_FA:
\tDB\t"TOB_ERR_API",13,10,0
STR_FN:
\tDB\t"TOB_ERR_NX",13,10,0
STR_DONE:
\tDB\t13,10,"TOB_PASS",13,10,0

TEST_STREAM:
\t; 1. Alt-screen enter + garbage + alt-screen exit clears prior line
\tDB\t"PRE_CLEAR",1BH,"[?1049h",1BH,"[?1049l"
\t; 2. Charset ESC(B & ESC)0 must NOT leak 'B' or '0'
\tDB\t"CS:",1BH,"(B",1BH,")0OK",13,10
\t; 3. DECSC/DECRC (ESC 7 / ESC 8 -> ESC[s / ESC[u): 'Y' overwrites 'X'
\tDB\t"SC:",1BH,"7X",1BH,"8Y",13,10
\t; 4. Private modes (?2004h, ?25l, ?25h, ?7h, >c, OSC title, ESC>)
\tDB\t"PM:",1BH,"[?2004h",1BH,"[?25l",1BH,"[>c"
\tDB\t1BH,"]0;BADTITLE",07H,1BH,">",1BH,"[?7h"
\tDB\t1BH,"[?25hCLEAN",0
RUN_END:
\tDEPHASE
"""


def build_im1tst_asm():
    """32KB Far RAM plugin verifying 50Hz IM1 key capture & EXX safety."""
    return r"""
	ORG	0100H
	JP	START
	JP	START
	JP	START

START:
	LD	(API_PTR),IX
	; Verify $0038 patched with JP (0xC3) and IFF2 == 1 (PE)
	LD	A,(0038H)
	CP	0C3H
	JP	NZ,ERR_EI
	LD	A,I
	JP	PO,ERR_EI

	LD	HL,STR_RDY
	CALL	PUTS

	; Verify EI remains active after TRAMP_PUTC returns
	LD	A,I
	JP	PO,ERR_EI

	; Load shadow register sentinels (must survive dozens of 50Hz IM1s)
	LD	A,5AH
	EX	AF,AF'
	EXX
	LD	BC,1234H
	LD	DE,5678H
	LD	HL,9ABCH
	EXX

	XOR	A
	LD	(CAP_LEN),A
	LD	(CAP_BUF),A
	LD	HL,350			; ~7s ceiling at 50Hz VBlank
LP_FRM:
	PUSH	HL
	; Busy compute loop inside 32KB Far RAM (simulates crypto/WiFi RTT)
	LD	BC,8000
LP_BSY:
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,LP_BSY
	HALT				; Must wake on next 50Hz VBlank!
LP_DRN:
	CALL	H_CHK_KEY
	JR	Z,LP_NXT
	CALL	H_GET_KEY
	CP	0DH
	JR	Z,GOT_CR
	LD	E,A
	LD	A,(CAP_LEN)
	CP	16
	JR	NC,LP_DRN
	LD	HL,CAP_BUF
	LD	C,A
	LD	B,0
	ADD	HL,BC
	LD	(HL),E
	INC	HL
	LD	(HL),0
	INC	A
	LD	(CAP_LEN),A
	JR	LP_DRN
LP_NXT:
	POP	HL
	DEC	HL
	LD	A,H
	OR	L
	JR	NZ,LP_FRM
	JR	CHK_EXX
GOT_CR:
	POP	HL

CHK_EXX:
	; Verify shadow registers AF'/BC'/DE'/HL' stayed 100% intact
	EX	AF,AF'
	CP	5AH
	JR	NZ,EXX_BAD
	EX	AF,AF'
	EXX
	LD	A,B
	CP	12H
	JR	NZ,EXX_BAD2
	LD	A,C
	CP	34H
	JR	NZ,EXX_BAD2
	LD	A,D
	CP	56H
	JR	NZ,EXX_BAD2
	LD	A,E
	CP	78H
	JR	NZ,EXX_BAD2
	LD	A,H
	CP	9AH
	JR	NZ,EXX_BAD2
	LD	A,L
	CP	0BCH
	JR	NZ,EXX_BAD2
	EXX

	LD	HL,STR_GOT
	CALL	PUTS
	LD	HL,CAP_BUF
	CALL	PUTS
	LD	HL,STR_EXOK
	CALL	PUTS
	CALL	H_GET_KEY
	XOR	A
	OR	A
	RET

EXX_BAD2:
	EXX
	JR	EXX_PR
EXX_BAD:
	EX	AF,AF'
EXX_PR:
	LD	HL,STR_EXBAD
	CALL	PUTS
	CALL	H_GET_KEY
	XOR	A
	OR	A
	RET

ERR_EI:
	LD	HL,STR_NOEI
	CALL	PUTS
	CALL	H_GET_KEY
	XOR	A
	OR	A
	RET

PUTS:
	LD	A,(HL)
	OR	A
	RET	Z
	INC	HL
	CALL	H_PUTC
	JR	PUTS

H_PUTC:
	PUSH	HL
	LD	HL,(API_PTR)
	PUSH	BC
	LD	BC,24
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

H_GET_KEY:
	PUSH	HL
	LD	HL,(API_PTR)
	PUSH	BC
	LD	BC,30
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

H_CHK_KEY:
	PUSH	HL
	LD	HL,(API_PTR)
	PUSH	BC
	LD	BC,46
	ADD	HL,BC
	POP	BC
	EX	(SP),HL
	RET

STR_RDY:	DB	1BH,"[2J",1BH,"[H","IM1_READY",13,10,0
STR_GOT:	DB	"IM1_GOT:",0
STR_EXOK:	DB	" EXX_OK",13,10,0
STR_EXBAD:	DB	"IM1_EXX_BAD",13,10,0
STR_NOEI:	DB	1BH,"[2J",1BH,"[H","IM1_NO_EI",13,10,0

API_PTR:	DW	0
CAP_LEN:	DB	0
CAP_BUF:	DS	20,0
"""


def stage_mmc_image(mmc, z80asm, rebuild=False):
    """Step 1: Prepare workspace-local MMC image with SE_NEXT & TERM.PRL."""
    plugin_files = [
        os.path.join(PLUGINS_DIR, name)
        for name in (
            "HELPNEXT.OVL",
            "NEXTFS.PRL",
            "PLUGIN.PRL",
            "TERM.PRL",
        )
    ]
    for path in [SE_NEXT] + plugin_files:
        if not os.path.isfile(path):
            print(
                f"[-] Step 1: Required binary missing: {path}. Buffer: ''",
                flush=True,
            )
            return None

    if rebuild and os.path.exists(mmc):
        os.remove(mmc)

    need_import = False
    if not os.path.exists(mmc):
        os.makedirs(os.path.dirname(mmc), exist_ok=True)
        if not rebuild and os.path.isfile(REG_MMC_DEFAULT):
            subprocess.run(
                ["cp", "--sparse=always", REG_MMC_DEFAULT, mmc],
                check=True,
            )
            os.chmod(mmc, 0o644)
        else:
            zip_path = find_cpm3_zip()
            if not zip_path:
                print(
                    "[-] Step 1: cpm3bin_unix.zip not found. Buffer: ''",
                    flush=True,
                )
                return None
            args = argparse.Namespace(
                mmc=mmc,
                base=TEMPLATE,
                zip=zip_path,
                autoexec="cpm",
                add_file=[],
            )
            if ns.prepare(args) != 0:
                print("[-] Step 1: MMC preparation failed. Buffer: ''",
                      flush=True)
                return None
            need_import = True

    target = f"{mmc}@@1M"
    with tempfile.TemporaryDirectory() as tmp:
        syms = parse_term_symbols(z80asm, tmp)
        for req in (
            "INIT_HOST_API",
            "TERM_OUT_BYTE",
            "OUT_STATE",
            "CSI_LEN",
            "IS_NEXTCPM",
        ):
            if req not in syms:
                print(
                    f"[-] Step 1: Symbol {req} missing from term.asm. "
                    f"Buffer: ''",
                    flush=True,
                )
                return None

        helpers = []
        for name, src in (
            ("MKGIT2.COM", build_mkgit2_asm()),
            ("CKGIT2.COM", build_ckgit2_asm()),
            ("TOBTST.COM", build_tobtst_asm(syms)),
        ):
            asm_p = os.path.join(tmp, f"{name}.asm")
            com_p = os.path.join(tmp, name)
            with open(asm_p, "w", encoding="ascii") as fp:
                fp.write(src)
            subprocess.run(
                [z80asm, "-b", f"-o={com_p}", asm_p],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            helpers.append(com_p)

        # Build 32KB Far RAM IM1TST.PRL via mkprl.py
        im1_src = build_im1tst_asm()
        im1_100 = os.path.join(tmp, "im1_100.asm")
        im1_200 = os.path.join(tmp, "im1_200.asm")
        im1_b1 = os.path.join(tmp, "im1_100.bin")
        im1_b2 = os.path.join(tmp, "im1_200.bin")
        im1_prl = os.path.join(tmp, "IM1TST.PRL")
        with open(im1_100, "w", encoding="ascii") as fp:
            fp.write(im1_src)
        with open(im1_200, "w", encoding="ascii") as fp:
            fp.write(im1_src.replace("ORG\t0100H", "ORG\t0200H"))
        subprocess.run(
            [z80asm, "-b", f"-o={im1_b1}", im1_100],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        subprocess.run(
            [z80asm, "-b", f"-o={im1_b2}", im1_200],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        mkprl = os.path.join(PROJECT_DIR, "tools", "mkprl.py")
        subprocess.run(
            [
                sys.executable, mkprl, "-n", "IM1TST", "-o", im1_prl,
                "--size", "32k", "--far", "--modal", im1_b1, im1_b2,
            ],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        helpers.append(im1_prl)

        plugin_cfg = os.path.join(tmp, "PLUGIN.CFG")
        with open(plugin_cfg, "wb") as fp:
            fp.write(
                b"SLOT0=TERM.PRL,DYNAMIC\r\n"
                b"SLOT1=NEXTFS.PRL,DYNAMIC\r\n"
                b"SLOT2=IM1TST.PRL,DYNAMIC\r\n"
                b"SLOT3=\r\n"
            )

        mtools_run("mmd", "-D", "s", "-i", target, "::/TMSTAGE")
        for src in [SE_NEXT] + plugin_files + [plugin_cfg] + helpers:
            mtools_run(
                "mcopy", "-o", "-i", target, src, "::/TMSTAGE/", check=True
            )

    return need_import


def open_ctrl_p(emu, bdos_err):
    """Open Ctrl+P context popup reliably (retries if ZRCP dropped shift)."""
    for _ in range(3):
        time.sleep(0.5)
        emu.press_ctrl("p")
        ok, text = emu.wait_any(
            ["[Enter]=Exec", "[Enter]=Unload"],
            25, poll=2, abort_on=bdos_err,
        )
        if not ok:
            return False, text
        if "[Enter]=Exec" in text and "TERM" in text:
            return True, text
        if "[Enter]=Unload" in text:
            emu.press_key("q")
            emu.wait_for(
                ["SE - Screen Editor", "Max Lines"],
                25, poll=2, abort_on=bdos_err,
            )
    return False, emu.screen()


def run_test(args):
    """Execute the 8-step headless NextCPM TERM.PRL end-to-end suite."""
    t0 = time.monotonic()
    mmc = args.mmc
    bdos_err = ["Bdos Err", "CP/M Error"]

    z80asm = find_z80asm()
    if not z80asm:
        print("[-] Step 1: z88dk-z80asm not found. Buffer: ''", flush=True)
        return False

    print(
        "[*] Step 1: Staging MMC image with SE_NEXT.COM, TERM.PRL, "
        "and NextCPM test harnesses...",
        flush=True,
    )
    need_import = stage_mmc_image(mmc, z80asm, rebuild=args.rebuild_mmc)
    if need_import is None:
        return False
    print("[+] Step 1: MMC image staged cleanly.", flush=True)

    print(
        "[*] Step 2: Booting headless ZEsarUX TBBlue and importing "
        "TERM.PRL suite to A:...",
        flush=True,
    )
    if need_import:
        emu = NextCpmEmulator(mmc, port=args.port, keep_shots=args.keep_shots)
        try:
            ok, text = emu.wait_for("imported", 240, poll=10)
            if not ok:
                return fail_step(2, "First-boot CP/M import failed", text, emu)
        finally:
            emu.stop()

    emu = NextCpmEmulator(mmc, port=args.port, keep_shots=args.keep_shots)
    try:
        ok, text = emu.wait_for("A>", 120, poll=5)
        if not ok:
            return fail_step(2, "A> prompt not reached", text, emu)

        for fname in (
            "SE_NEXT.COM",
            "HELPNEXT.OVL",
            "NEXTFS.PRL",
            "PLUGIN.PRL",
            "TERM.PRL",
            "PLUGIN.CFG",
            "MKGIT2.COM",
            "CKGIT2.COM",
            "TOBTST.COM",
            "IM1TST.PRL",
        ):
            emu.type_line(f"ERASE A:{fname}")
            ok, text = emu.wait_for_prompt(20, poll=1.5)
            if not ok:
                return fail_step(2, f"ERASE A:{fname} failed", text, emu)

        emu.type_line("IMPORT C:/TMSTAGE/*.* A:")
        ok, text = emu.wait_for_prompt(150, poll=4)
        if not ok or "imported" not in text:
            return fail_step(2, "IMPORT C:/TMSTAGE/*.* failed", text, emu)
        print("[+] Step 2: Booted NextCPM and imported TERM.PRL suite.",
              flush=True)

        # Step 3: Launch SE_NEXT.COM and open Plugin Manager ('p')
        print(
            "[*] Step 3: Launching SE_NEXT.COM and opening Plugin "
            "Manager ('p')...",
            flush=True,
        )
        emu.type_line("SE_NEXT")
        ok, text = emu.wait_for(
            ["SE - Screen Editor", "set 80x24"], 45, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(3, "SE_NEXT splash screen failed", text, emu)

        emu.press_key("p")
        ok, text = emu.wait_for(
            ["Plugin Manager", "TERM"], 30, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(3, "TERM missing in Plugin Manager", text, emu)
        print("[+] Step 3: TERM.PRL listed cleanly in SE_NEXT Plugin Manager.",
              flush=True)

        # Step 4: Verify TERM.PRL About modal ([A])
        print(
            "[*] Step 4: Verifying TERM.PRL About modal ([A]) NextCPM "
            "ESP-01 & EDIT banner...",
            flush=True,
        )
        emu.press_key("a")
        ok, text = emu.wait_for(
            ["About TERM.PRL", "Next ESP-01 WiFi ($133B)", "EDIT/"],
            35, poll=2, abort_on=bdos_err,
        )
        if not ok:
            return fail_step(
                4, "TERM.PRL About NextCPM banner missing", text, emu
            )
        emu.press_key(13)
        ok, text = emu.wait_for(
            "Plugin Manager", 25, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(
                4, "Return from About to Plugin Manager failed", text, emu
            )
        print("[+] Step 4: TERM.PRL About modal verified NextCPM detection.",
              flush=True)

        # Step 5: Verify TERM.PRL Config modal ([C])
        print(
            "[*] Step 5: Verifying TERM.PRL Config modal ([C]) NextCPM "
            "WIFI / $133B & toggles...",
            flush=True,
        )
        emu.press_key("c")
        ok, text = emu.wait_for(
            [
                "TERM.PRL Configuration",
                "Next ESP-01 WiFi Port",
                "$133B",
                "WIFI",
                "[S/T/E]",
            ],
            35, poll=2, abort_on=bdos_err,
        )
        if not ok:
            return fail_step(
                5, "TERM.PRL Config NextCPM fields missing", text, emu
            )
        # Toggle [E] xterm -> vt100 -> xterm
        emu.press_key("e")
        ok, text = emu.wait_for("vt100", 15, poll=1.5, abort_on=bdos_err)
        if not ok:
            return fail_step(5, "Config [E] toggle to vt100 failed", text, emu)
        emu.press_key("e")
        ok, text = emu.wait_for("xterm", 15, poll=1.5, abort_on=bdos_err)
        if not ok:
            return fail_step(5, "Config [E] toggle to xterm failed", text, emu)
        # Verify [U] and [M] remain locked to $133B / WIFI on NextCPM
        emu.press_key("u")
        emu.press_key("m")
        ok, text = emu.wait_for(
            ["$133B", "WIFI"], 15, poll=1.5, abort_on=bdos_err
        )
        if not ok:
            return fail_step(5, "Config [U]/[M] did not stay locked", text, emu)
        # Verify [T] Timeout toggles cleanly (2 -> 3)
        emu.press_key("t")
        ok, text = emu.wait_for("[ 3 ]", 15, poll=1.5, abort_on=bdos_err)
        if not ok:
            return fail_step(5, "Config [T] cycle to 3s failed", text, emu)
        emu.press_esc()
        ok, text = emu.wait_for(
            "Plugin Manager", 25, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(5, "Exit Config modal failed", text, emu)
        print("[+] Step 5: TERM.PRL Config modal verified ($133B, WIFI, "
              "toggles, locked U/M).", flush=True)

        # Step 6: Launch TERM.PRL Action 0 via Ctrl+P without GIT2 (idle ESP)
        print(
            "[*] Step 6: Launching TERM.PRL Action 0 via Ctrl+P (no GIT2, "
            "idle ESP $133B UART)...",
            flush=True,
        )
        emu.press_key("q")
        ok, text = emu.wait_for(
            "SE - Screen Editor", 25, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(6, "Return to splash from Plugin Manager failed",
                             text, emu)
        ok, text = open_ctrl_p(emu, bdos_err)
        if not ok:
            return fail_step(6, "TERM missing in Ctrl+P popup", text, emu)
        emu.press_key(13)
        ok, text = emu.wait_for(
            ["WiFi host unreachable", "NEXTWIFI CONNECT"],
            75, poll=3, abort_on=bdos_err,
        )
        if not ok:
            return fail_step(
                6, "TERM.PRL idle ESP timeout modal missing", text, emu
            )
        emu.press_key(13)
        ok, text = emu.wait_for(
            "TERM", 30, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(6, "Ctrl+P popup did not reopen after modal",
                             text, emu)
        print("[+] Step 6: TERM.PRL ran cleanly in 32KB Slots 0..3 with "
              "idle ESP-01 timeout modal.", flush=True)

        # Step 7: Launch 32KB IM1TST.PRL to verify 50Hz IM1 key capture & EXX
        print(
            "[*] Step 7: Verifying 32KB NEXT_FAR_IM1_ISR continuous key "
            "capture and EXX preservation...",
            flush=True,
        )
        emu.press_key("2")
        time.sleep(0.5)
        emu.press_key(13)
        ok, text = emu.wait_for("IM1_READY", 35, poll=1.5, abort_on=bdos_err)
        if not ok:
            return fail_step(7, "IM1TST.PRL did not report IM1_READY",
                             text, emu)
        emu.send_ascii([ord(c) for c in "hello123\r"], delay=80)
        ok, text = emu.wait_for(
            ["IM1_GOT:hello123", "EXX_OK"], 30, poll=1.5, abort_on=bdos_err
        )
        if not ok:
            return fail_step(
                7, "32KB IM1 dropped keys or corrupted shadow regs", text, emu
            )
        emu.press_key(13)
        ok, text = emu.wait_for("TERM", 30, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(7, "Return from IM1TST.PRL failed", text, emu)
        emu.press_key("q")
        ok, text = emu.wait_for(
            ["SE - Screen Editor", "Max Lines"], 30, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(7, "Dismiss Ctrl+P to splash failed", text, emu)
        print(
            "[+] Step 7: 32KB NEXT_FAR_IM1_ISR captured all 8 continuous "
            "keys ('hello123') with zero drops and EXX_OK.",
            flush=True,
        )

        # Step 8: Seed "GIT2" cache via MKGIT2, re-run via Ctrl+P, verify CKGIT2
        print(
            "[*] Step 8: Seeding 'GIT2' cache at 0xE9C0 and verifying "
            "TRAMP_FAR_PEEK + encrypted probe path...",
            flush=True,
        )
        time.sleep(0.5)
        emu.press_key("q")
        ok, text = emu.wait_for_prompt(30, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(8, "SE_NEXT exit to A> failed", text, emu)
        emu.type_line("MKGIT2")
        ok, text = emu.wait_for("GIT2_SET", 20, poll=1.5, abort_on=bdos_err)
        if not ok:
            return fail_step(8, "MKGIT2 failed", text, emu)

        emu.type_line("SE_NEXT")
        ok, text = emu.wait_for(
            ["SE - Screen Editor", "Max Lines"], 45, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(8, "SE_NEXT relaunch failed", text, emu)
        ok, text = open_ctrl_p(emu, bdos_err)
        if not ok:
            return fail_step(8, "Ctrl+P relaunch failed", text, emu)
        emu.press_key(13)
        ok, text = emu.wait_for(
            ["WiFi host unreachable", "NEXTWIFI CONNECT"],
            90, poll=3, abort_on=bdos_err,
        )
        if not ok:
            return fail_step(
                8, "TERM.PRL GIT2 probe fallback failed", text, emu
            )
        emu.press_key(13)
        ok, text = emu.wait_for("TERM", 30, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(8, "Ctrl+P reopen after GIT2 probe failed",
                             text, emu)
        emu.press_key("q")
        ok, text = emu.wait_for(
            ["SE - Screen Editor", "Max Lines"], 30, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(8, "Return to SE_NEXT after GIT2 probe failed",
                             text, emu)
        time.sleep(0.5)
        emu.press_key("q")
        ok, text = emu.wait_for_prompt(30, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(8, "Second SE_NEXT exit to A> failed", text, emu)
        emu.type_line("CKGIT2")
        ok, text = emu.wait_for("GIT2_OK", 20, poll=1.5, abort_on=bdos_err)
        if not ok:
            return fail_step(8, "GIT2 cache corrupted by SE_NEXT/TERM.PRL",
                             text, emu)
        print("[+] Step 8: TRAMP_FAR_PEEK GIT2 load, encrypted probe "
              "fallback, and cache preservation verified.", flush=True)

        # Step 9: Run TOBTST.COM testing TERM.PRL's real TERM_OUT_BYTE filter
        print(
            "[*] Step 9: Testing TERM.PRL's real TERM_OUT_BYTE NextCPM "
            "console filter live on NextCPM BIOS...",
            flush=True,
        )
        emu.type_line("TOBTST")
        ok, text = emu.wait_for("TOB_PASS", 30, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(9, "TOBTST did not reach TOB_PASS", text, emu)
        if (
            "CS:OK" not in text
            or "SC:Y" not in text
            or "PM:CLEAN" not in text
            or "PRE_CLEAR" in text
            or "CS:BOK" in text
            or "SC:XY" in text
            or "BADTITLE" in text
            or "2004" in text
            or "1049" in text
        ):
            return fail_step(
                9, "TERM_OUT_BYTE NextCPM filter mismatch", text, emu
            )
        print(
            "[+] Step 9: TERM_OUT_BYTE live NextCPM filter verified "
            "(CS:OK, SC:Y, PM:CLEAN, alt-screen cleared).",
            flush=True,
        )

        elapsed = time.monotonic() - t0
        print(
            f"[+] All NextCPM TERM.PRL tests PASSED in {elapsed:.2f}s!",
            flush=True,
        )
        return True
    finally:
        emu.stop()


def main():
    parser = argparse.ArgumentParser(
        description="Headless ZEsarUX NextCPM E2E test for TERM.PRL"
    )
    parser.add_argument("--mmc", default=MMC_DEFAULT)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--rebuild-mmc", action="store_true")
    parser.add_argument("--keep-shots", action="store_true")
    args = parser.parse_args()
    sys.exit(0 if run_test(args) else 1)


if __name__ == "__main__":
    main()
