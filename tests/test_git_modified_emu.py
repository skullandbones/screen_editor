#!/usr/bin/env python3
"""RomWBW Z80 Emulator & Host Protocol E2E Test for GIT MODIFIED [TAG].

Verifies both:
  Part A (Steps 1-6): Real CpnetGitService + real multi-repo Git host
    (CEXAMPLE + MYPROJ) exercising FNC_GIT_HASH_LIST sub=2/3 across:
      - clean tracked files
      - un-uploaded local CP/M edit -> flags=0x01 (MODIFIED (local))
      - uploaded edit after GIT DIFF -> flags=0x02 (MODIFIED)
      - staged edit after GIT ADD -> flags=0x04 (STAGED)
      - staged + further local CP/M edit -> flags=0x05 (STAGED+M)
      - clean again after GIT COMMIT
  Part B (Steps 7-11): Unmodified RomWBW CP/M 2.2 on tools/rc2014_emu/rc2014
    with resident virtual HBIOS Unit 1 responder (MODSIM.COM) verifying:
      - GIT MODIFIED across all repos in FILES.GIT while ACTIVE=CEXAMPLE
      - GIT MODIFIED CEXAMPLE (clean single-repo filter)
      - GIT @MYPROJ MODIFIED (@TAG single-repo filter)
      - GIT TRACKED unchanged offline behavior & no GIT DIRTY built-in
"""

import os
import pty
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
    FNC_GIT_HASH_LIST,
    FNC_GIT_INIT_REPO,
    FNC_GIT_PROBE,
    FNC_GIT_PUT_FILE,
    GIT_OK,
    crc32_u32,
    fcb11_to_name,
    name_to_fcb11,
)
from tests.hil.cpnet_term import (
    AUTH_MODE_WHITENED_PASS,
    CpnetTermService,
    FNC_TERM_AUTH,
    FNC_TERM_CHALLENGE,
    TERM_OK,
    create_auth_file_entry,
)

CFG_GIT = b"ACTIVE=CEXAMPLE\r\n[CEXAMPLE]\r\n[MYPROJ]\r\n"
FILES_GIT = b"[CEXAMPLE]\r\nSIEVE.C\r\n[MYPROJ]\r\nAPP.C\r\nNOTES.TXT\r\n"
SIEVE_BYTES = b"/* sieve */\r\nint main(void) { return 0; }\r\n"
APP_BYTES = b"/* app */\r\nint main(void) { return 1; }\r\n"
NOTES_BYTES = b"notes line 1\r\n"


def whiten(pw: str, nonce: bytes) -> bytes:
    raw = pw.encode("utf-8")
    return bytes(b ^ nonce[i % len(nonce)] for i, b in enumerate(raw))


def auth_service(term: CpnetTermService, sid: int) -> int:
    """Authenticates SID against CpnetTermService and returns session ID."""
    rc = term.handle_payload(sid, FNC_TERM_CHALLENGE, b"")
    assert rc[0] == TERM_OK, f"Challenge failed: {rc!r}"
    sess = rc[1]
    nonce = rc[2:18]
    user = b"cpm"
    wpass = whiten("pw1", nonce)
    pl = (
        bytes([sess, AUTH_MODE_WHITENED_PASS, len(user)])
        + user
        + bytes([len(wpass)])
        + wpass
    )
    ra = term.handle_payload(sid, FNC_TERM_AUTH, pl)
    assert ra[0] == TERM_OK, f"Auth failed: {ra!r}"
    return sess


def send_hashes(svc: CpnetGitService, sid: int, sess: int, tag: str,
                entries: list) -> bytes:
    """Sends FNC_GIT_HASH_LIST sub=0 finalize packet."""
    tb = tag.encode("ascii")
    payload = bytearray([sess, 0, 0x03, len(tb)])
    payload.extend(tb)
    payload.append(len(entries))
    for fname, raw in entries:
        payload.extend(name_to_fcb11(fname))
        payload.extend(struct.pack("<II", len(raw), crc32_u32(raw)))
    return svc.handle_payload(sid, FNC_GIT_HASH_LIST, bytes(payload))


def query_dirty(svc: CpnetGitService, sid: int, sess: int) -> tuple:
    """Calls FNC_GIT_HASH_LIST sub=2 and sub=3, returning (clean, items)."""
    r2 = svc.handle_payload(sid, FNC_GIT_HASH_LIST, bytes([sess, 2]))
    assert r2[0] == GIT_OK, f"sub=2 failed: {r2!r}"
    n_dirty = r2[1]
    n_clean = r2[2]
    items = []
    for idx in range(n_dirty):
        r3 = svc.handle_payload(sid, FNC_GIT_HASH_LIST, bytes([sess, 3, idx]))
        assert r3[0] == GIT_OK and r3[1] == 1, f"sub=3 failed: {r3!r}"
        flags = r3[2]
        fname = fcb11_to_name(r3[3:14])
        items.append((fname, flags))
    return n_clean, items


def put_file(svc: CpnetGitService, sid: int, sess: int, tag: str,
             fname: str, raw: bytes) -> None:
    """Uploads raw CP/M bytes to host via FNC_GIT_PUT_FILE."""
    tb = tag.encode("ascii")
    r0 = svc.handle_payload(
        sid, FNC_GIT_PUT_FILE,
        bytes([sess, 0, len(tb)]) + tb + name_to_fcb11(fname),
    )
    assert r0[0] == GIT_OK
    r1 = svc.handle_payload(sid, FNC_GIT_PUT_FILE, bytes([sess, 1]) + raw)
    assert r1[0] == GIT_OK
    crc = crc32_u32(raw)
    r2 = svc.handle_payload(
        sid, FNC_GIT_PUT_FILE, bytes([sess, 2]) + struct.pack("<I", crc)
    )
    assert r2[0] == GIT_OK


def git_exec(svc: CpnetGitService, sid: int, sess: int, tag: str,
             cmd: str) -> int:
    """Runs git command via FNC_GIT_EXEC sub=1 and returns exit code."""
    tb = tag.encode("ascii")
    r = svc.handle_payload(
        sid, FNC_GIT_EXEC,
        bytes([sess, 1, 0, len(tb)]) + tb + cmd.encode("ascii"),
    )
    assert r[0] == GIT_OK
    return r[1]


def run_host_protocol_tests() -> bool:
    """Runs Steps 1-6 against real CpnetGitService and real git repos."""
    td = tempfile.mkdtemp(prefix="git_mod_host_")
    try:
        print("[*] Step 1: Creating two real Git repos (CEXAMPLE, MYPROJ)...",
              flush=True)
        auth_file = os.path.join(td, "auth.txt")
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
        root = os.path.join(td, "gitroot")
        os.makedirs(root, exist_ok=True)
        svc = CpnetGitService(
            enabled=True, git_root=root, term_service=term,
        )
        sid = 0x10
        sess = auth_service(term, sid)

        for tag, rname in (("CEXAMPLE", "cexample"), ("MYPROJ", "myproj")):
            tb = tag.encode("ascii")
            rb = rname.encode("ascii")
            ri = svc.handle_payload(
                sid, FNC_GIT_INIT_REPO,
                bytes([sess, len(tb)]) + tb + bytes([len(rb)]) + rb,
            )
            if ri[0] != GIT_OK:
                print(f"[-] Step 1: INIT {tag} failed. Buffer: {repr(ri)}",
                      flush=True)
                return False
            rdir = os.path.join(root, rname)
            subprocess.run(
                ["git", "config", "user.email", "test@rc2014.local"],
                cwd=rdir, check=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "RC2014 Test"],
                cwd=rdir, check=True,
            )

        put_file(svc, sid, sess, "CEXAMPLE", "SIEVE.C", SIEVE_BYTES)
        git_exec(svc, sid, sess, "CEXAMPLE", "add SIEVE.C")
        git_exec(svc, sid, sess, "CEXAMPLE", 'commit -m "init cexample"')

        put_file(svc, sid, sess, "MYPROJ", "APP.C", APP_BYTES)
        put_file(svc, sid, sess, "MYPROJ", "NOTES.TXT", NOTES_BYTES)
        git_exec(svc, sid, sess, "MYPROJ", "add APP.C NOTES.TXT")
        git_exec(svc, sid, sess, "MYPROJ", 'commit -m "init myproj"')
        print("[+] Step 1: Real CEXAMPLE and MYPROJ repos committed.",
              flush=True)

        print("[*] Step 2: Verifying clean baseline across both repos...",
              flush=True)
        send_hashes(svc, sid, sess, "CEXAMPLE", [("SIEVE.C", SIEVE_BYTES)])
        cln_c, drt_c = query_dirty(svc, sid, sess)
        send_hashes(svc, sid, sess, "MYPROJ",
                    [("APP.C", APP_BYTES), ("NOTES.TXT", NOTES_BYTES)])
        cln_m, drt_m = query_dirty(svc, sid, sess)
        if cln_c != 1 or drt_c or cln_m != 2 or drt_m:
            print(f"[-] Step 2: Expected clean baseline. "
                  f"Buffer: {(cln_c, drt_c, cln_m, drt_m)!r}", flush=True)
            return False
        print("[+] Step 2: Clean baseline verified (CEXAMPLE=1, MYPROJ=2).",
              flush=True)

        print("[*] Step 3: Detecting un-uploaded local edit in MYPROJ...",
              flush=True)
        app_v2 = APP_BYTES + b"/* local edit */\r\n"
        send_hashes(svc, sid, sess, "MYPROJ",
                    [("APP.C", app_v2), ("NOTES.TXT", NOTES_BYTES)])
        cln, drt = query_dirty(svc, sid, sess)
        if cln != 1 or drt != [("APP.C", 0x01)]:
            print(f"[-] Step 3: Local edit mismatch. "
                  f"Buffer: {(cln, drt)!r}", flush=True)
            return False
        print("[+] Step 3: Local un-uploaded edit flagged 0x01.", flush=True)

        print("[*] Step 4: Detecting edit after GIT DIFF upload to host...",
              flush=True)
        put_file(svc, sid, sess, "MYPROJ", "APP.C", app_v2)
        send_hashes(svc, sid, sess, "MYPROJ",
                    [("APP.C", app_v2), ("NOTES.TXT", NOTES_BYTES)])
        cln, drt = query_dirty(svc, sid, sess)
        if cln != 1 or drt != [("APP.C", 0x02)]:
            print(f"[-] Step 4: Post-upload edit mismatch. "
                  f"Buffer: {(cln, drt)!r}", flush=True)
            return False
        print("[+] Step 4: Uploaded uncommitted edit still flagged 0x02.",
              flush=True)

        print("[*] Step 5: Detecting STAGED (0x04) & STAGED+M (0x05)...",
              flush=True)
        git_exec(svc, sid, sess, "MYPROJ", "add APP.C")
        send_hashes(svc, sid, sess, "MYPROJ",
                    [("APP.C", app_v2), ("NOTES.TXT", NOTES_BYTES)])
        cln, drt = query_dirty(svc, sid, sess)
        if cln != 1 or drt != [("APP.C", 0x04)]:
            print(f"[-] Step 5: Staged status mismatch. "
                  f"Buffer: {(cln, drt)!r}", flush=True)
            return False
        app_v3 = app_v2 + b"/* second local edit */\r\n"
        send_hashes(svc, sid, sess, "MYPROJ",
                    [("APP.C", app_v3), ("NOTES.TXT", NOTES_BYTES)])
        cln, drt = query_dirty(svc, sid, sess)
        if cln != 1 or drt != [("APP.C", 0x05)]:
            print(f"[-] Step 5: STAGED+M status mismatch. "
                  f"Buffer: {(cln, drt)!r}", flush=True)
            return False
        print("[+] Step 5: STAGED (0x04) and STAGED+M (0x05) verified.",
              flush=True)

        print("[*] Step 6: Verifying clean state after commit...", flush=True)
        put_file(svc, sid, sess, "MYPROJ", "APP.C", app_v3)
        git_exec(svc, sid, sess, "MYPROJ", "add APP.C")
        git_exec(svc, sid, sess, "MYPROJ", 'commit -m "update app"')
        send_hashes(svc, sid, sess, "MYPROJ",
                    [("APP.C", app_v3), ("NOTES.TXT", NOTES_BYTES)])
        cln, drt = query_dirty(svc, sid, sess)
        if cln != 2 or drt:
            print(f"[-] Step 6: Expected clean after commit. "
                  f"Buffer: {(cln, drt)!r}", flush=True)
            return False
        print("[+] Step 6: Clean state verified after commit.", flush=True)
        return True
    finally:
        shutil.rmtree(td, ignore_errors=True)


def build_modsim_asm(base_addr: int = 0xC400) -> str:
    """Resident virtual HBIOS Unit 1 responder for GIT MODIFIED E2E."""
    base_hex = f"0{base_addr:04X}H"
    return f"""; MODSIM.ASM - Virtual CP/NET-GIT responder for GIT MODIFIED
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

MSG_OK:\tDB\t"MODSIM_OK$"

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
\tCP\t11H
\tJR\tZ,D_CHAL
\tCP\t12H
\tJP\tZ,D_AUTH
\tCP\t22H
\tJP\tZ,D_HASH
\tCP\t25H
\tJP\tZ,D_EXEC
\tCP\t26H
\tJP\tZ,D_OUT
\tLD\tA,0FFH
D_1B:
\tLD\t(RESP_BUF),A
\tLD\tA,1
\tLD\t(RESP_LEN),A
\tRET
D_OK1:
\tXOR\tA
\tJR\tD_1B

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
\tLD\tA,1
\tLD\t(SES_ACT),A
\tLD\tHL,R_AUTH_OK
\tLD\tA,10
\tJP\tCOPY_RESP

D_HASH:
\tLD\tA,(BODY_BUF+2)
\tOR\tA
\tJR\tZ,DH_SUB0
\tCP\t2
\tJR\tZ,DH_SUB2
\tCP\t3
\tJR\tZ,DH_SUB3
\tLD\tA,0FFH
\tJP\tD_1B

DH_SUB0:
\tLD\tA,(BODY_BUF+5)
\tLD\t(LAST_TAG_CH),A
\tLD\tHL,R_HASH0
\tLD\tA,6
\tJP\tCOPY_RESP

DH_SUB2:
\tLD\tA,(LAST_TAG_CH)
\tCP\t'M'
\tJR\tZ,DH2_MYP
\tLD\tHL,R_DRT_CLN
\tLD\tA,3
\tJP\tCOPY_RESP
DH2_MYP:
\tLD\tHL,R_DRT_MYP
\tLD\tA,3
\tJP\tCOPY_RESP

DH_SUB3:
\tLD\tA,(BODY_BUF+3)
\tOR\tA
\tJR\tZ,DH3_I0
\tLD\tHL,R_DRT_I1
\tLD\tA,14
\tJP\tCOPY_RESP
DH3_I0:
\tLD\tHL,R_DRT_I0
\tLD\tA,14
\tJP\tCOPY_RESP

D_EXEC:
\tLD\tHL,R_EXEC_BAD
\tLD\tA,8
\tJP\tCOPY_RESP

D_OUT:
\tLD\tHL,R_OUT_BAD
\tLD\tA,24
\tJP\tCOPY_RESP

ACK_ENQ:\tDB\t06H,05H
HDR_TX:\t\tDB\t01H,81H,0FFH,00H,0,0,0
R_PROBE:\tDB\t0,'G','T',1,0,0DH,1
R_AUTH_OK:\tDB\t0,0,0A1H,0A2H,0A3H,0A4H,0A5H,0A6H,0A7H,0A8H
R_HASH0:\tDB\t0,0,0,0,0,0
R_DRT_CLN:\tDB\t0,0,1
R_DRT_MYP:\tDB\t0,2,0
R_DRT_I0:\tDB\t0,1,01H,"APP     C  "
R_DRT_I1:\tDB\t0,1,04H,"NOTES   TXT"
R_EXEC_BAD:\tDB\t0,1,1,4,"main"
R_OUT_BAD:\tDB\t0,0,20,0,"not a git command!",0DH,0AH

LAST_TAG_CH:\tDB\t0
SES_ACT:\tDB\t0
RX_ST:\t\tDB\t0
RX_POS:\t\tDB\t0
BODY_EXP:\tDB\t0
RESP_LEN:\tDB\t0
TX_CNT:\t\tDB\t0
TX_RD:\t\tDW\tTX_BUF
RES_END:
TX_BUF\t\tEQU\tRES_END
BODY_BUF\tEQU\tTX_BUF
RESP_BUF\tEQU\tTX_BUF + 1
\tDEPHASE
"""


def read_until(fd: int, marker: bytes, timeout: float = 20.0) -> bytes:
    buf = bytearray()
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        r, _, _ = select.select([fd], [], [], 0.15)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf.extend(chunk)
            if marker in buf:
                break
    return bytes(buf)


def type_slow(fd: int, data: bytes, delay: float = 0.015) -> None:
    for b in data:
        os.write(fd, bytes([b]))
        time.sleep(delay)


def find_tools_root() -> str:
    cands = [
        os.path.abspath(os.path.join(REPO_ROOT, "..", "..", "tools")),
        os.path.abspath(os.path.join(REPO_ROOT, "..", "..", "..", "tools")),
        os.path.abspath(
            os.path.join(REPO_ROOT, "..", "screen_editor", "tools")
        ),
        os.path.join(REPO_ROOT, "tools"),
    ]
    for cand in cands:
        if os.path.isdir(os.path.join(cand, "z88dk")):
            return cand
    return cands[0]


def run_emulator_tests() -> bool:
    """Runs Steps 7-11 on unmodified RomWBW CP/M 2.2 emulator."""
    tools_root = find_tools_root()
    z80asm = os.path.join(tools_root, "z88dk", "bin", "z88dk-z80asm")
    emu_bin = os.path.join(tools_root, "rc2014_emu", "rc2014")
    rom_bin = os.path.join(
        tools_root, "romwbw_src", "Binary", "RC2014_std.rom"
    )
    golden_img = os.path.join(
        tools_root, "romwbw_src", "Binary", "hd1k_combo.img"
    )
    cpmcp = os.path.join(tools_root, "romwbw_src", "Tools", "Linux", "cpmcp")
    cpmrm = os.path.join(tools_root, "romwbw_src", "Tools", "Linux", "cpmrm")

    img_dir = os.path.join(REPO_ROOT, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.isfile(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)
    if os.path.getsize(img_file) < 64 * 1024 * 1024:
        os.truncate(img_file, 64 * 1024 * 1024)

    td = tempfile.mkdtemp(prefix="git_mod_emu_")
    proc = None
    master = -1
    try:
        print("[*] Step 7: Assembling MODSIM.COM and preparing disk image...",
              flush=True)
        sim_asm = os.path.join(td, "MODSIM.ASM")
        sim_com = os.path.join(td, "MODSIM.COM")
        with open(sim_asm, "w", encoding="ascii") as fp:
            fp.write(build_modsim_asm())
        r_asm = subprocess.run(
            [z80asm, "-b", f"-o={sim_com}", sim_asm],
            capture_output=True, text=True, check=False,
        )
        if r_asm.returncode != 0:
            print(f"[-] Step 7: MODSIM assemble failed. "
                  f"Buffer: {repr(r_asm.stderr)}", flush=True)
            return False

        fixtures = [
            (os.path.join(REPO_ROOT, "GIT.COM"), "GIT.COM"),
            (sim_com, "MODSIM.COM"),
        ]
        for name, blob in (
            ("CONFIG.GIT", CFG_GIT),
            ("FILES.GIT", FILES_GIT),
            ("SIEVE.C", SIEVE_BYTES),
            ("APP.C", APP_BYTES),
            ("NOTES.TXT", NOTES_BYTES),
        ):
            p = os.path.join(td, name)
            with open(p, "wb") as fp:
                fp.write(blob)
            fixtures.append((p, name))

        for src, dst in fixtures:
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img_file, f"0:{dst}"],
                capture_output=True, check=False,
            )
            rc = subprocess.run(
                [cpmcp, "-f", "wbw_hd1k_0", img_file, src, f"0:{dst}"],
                capture_output=True, text=True, check=False,
            )
            if rc.returncode != 0:
                print(f"[-] Step 7: cpmcp {dst} failed. "
                      f"Buffer: {repr(rc.stderr)}", flush=True)
                return False
        print("[+] Step 7: Injected GIT.COM, MODSIM.COM, and fixtures.",
              flush=True)

        print("[*] Step 8: Booting RomWBW CP/M 2.2 and installing MODSIM...",
              flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu_bin, "-b", "-r", rom_bin, "-1", "-S", img_file],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)

        out = read_until(master, b"Boot [H=Help]:", timeout=25.0)
        if b"Boot [H=Help]:" not in out:
            print(f"[-] Step 8: RomWBW boot timeout. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False
        time.sleep(0.2)
        type_slow(master, b"c\r")
        out = read_until(master, b"B>", timeout=20.0)
        if b"B>" not in out:
            print(f"[-] Step 8: CP/M prompt timeout. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False
        time.sleep(0.2)
        type_slow(master, b"c:\r")
        read_until(master, b"C>", timeout=12.0)
        type_slow(master, b"MODSIM\r")
        out_sim = read_until(master, b"C>", timeout=12.0)
        if b"MODSIM_OK" not in out_sim:
            print(f"[-] Step 8: MODSIM install failed. "
                  f"Buffer: {repr(out_sim[-300:])}", flush=True)
            return False
        print("[+] Step 8: RomWBW booted and MODSIM installed on C:.",
              flush=True)

        print("[*] Step 9: Running GIT MODIFIED across all repos "
              "(ACTIVE=CEXAMPLE, edits in MYPROJ)...", flush=True)
        type_slow(master, b"GIT MODIFIED\r")
        out_u = read_until(master, b"Git user:", timeout=15.0)
        if b"Git user:" not in out_u:
            print(f"[-] Step 9: Missing Git user prompt. "
                  f"Buffer: {repr(out_u[-300:])}", flush=True)
            return False
        type_slow(master, b"cpm\r")
        out_p = read_until(master, b"Password:", timeout=10.0)
        if b"Password:" not in out_p:
            print(f"[-] Step 9: Missing Password prompt. "
                  f"Buffer: {repr(out_p[-300:])}", flush=True)
            return False
        type_slow(master, b"pw1\r")
        out_m = read_until(master, b"C>", timeout=25.0)
        if (b"Modified tracked files on drive:" not in out_m
                or b"APP.C" not in out_m
                or b"[MYPROJ]" not in out_m
                or b"MODIFIED (local)" not in out_m
                or b"NOTES.TXT" not in out_m
                or b"STAGED" not in out_m
                or b"Total: 1 modified, 1 staged across 2 repo(s) (1 clean)"
                not in out_m):
            print(f"[-] Step 9: GIT MODIFIED output mismatch. "
                  f"Buffer: {repr(out_m[-500:])}", flush=True)
            return False
        print("[+] Step 9: GIT MODIFIED reported MYPROJ edits across 2 repos.",
              flush=True)

        print("[*] Step 10: Testing GIT MODIFIED CEXAMPLE and "
              "GIT @MYPROJ MODIFIED...", flush=True)
        type_slow(master, b"GIT MODIFIED CEXAMPLE\r")
        out_c = read_until(master, b"C>", timeout=20.0)
        if (b"No modified tracked files across 1 repo(s) (1 clean)."
                not in out_c):
            print(f"[-] Step 10: GIT MODIFIED CEXAMPLE mismatch. "
                  f"Buffer: {repr(out_c[-400:])}", flush=True)
            return False

        type_slow(master, b"GIT @MYPROJ MODIFIED\r")
        out_at = read_until(master, b"C>", timeout=20.0)
        if (b"APP.C" not in out_at
                or b"Total: 1 modified, 1 staged across 1 repo(s) (0 clean)"
                not in out_at):
            print(f"[-] Step 10: GIT @MYPROJ MODIFIED mismatch. "
                  f"Buffer: {repr(out_at[-400:])}", flush=True)
            return False
        print("[+] Step 10: Single-repo tag & @TAG filters verified.",
              flush=True)

        print("[*] Step 11: Verifying GIT TRACKED unchanged & no GIT DIRTY...",
              flush=True)
        type_slow(master, b"GIT TRACKED\r")
        out_t = read_until(master, b"C>", timeout=15.0)
        if b"Total: 3 tracked (3 on drive, 0 missing)" not in out_t:
            print(f"[-] Step 11: GIT TRACKED regression. "
                  f"Buffer: {repr(out_t[-400:])}", flush=True)
            return False

        type_slow(master, b"GIT DIRTY\r")
        out_d = read_until(master, b"C>", timeout=15.0)
        if (b"Modified tracked files on drive:" in out_d
                or b"not a git command!" not in out_d):
            print(f"[-] Step 11: GIT DIRTY unexpectedly acted as built-in. "
                  f"Buffer: {repr(out_d[-400:])}", flush=True)
            return False
        print("[+] Step 11: GIT TRACKED unchanged and no GIT DIRTY alias.",
              flush=True)
        return True
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
        if master >= 0:
            try:
                os.close(master)
            except OSError:
                pass
        shutil.rmtree(td, ignore_errors=True)


def main() -> int:
    t0 = time.monotonic()
    if not run_host_protocol_tests():
        return 1
    if not run_emulator_tests():
        return 1
    elapsed = time.monotonic() - t0
    print(f"[+] All GIT MODIFIED tests PASSED in {elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
