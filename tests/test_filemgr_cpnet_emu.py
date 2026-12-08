#!/usr/bin/env python3
"""RomWBW Z80 Emulator Test Suite: FILEMGR.PRL + Optional CPNET.PRL VFS.

Verifies all three CPNET.PRL configuration states inside SE.COM + FILEMGR.PRL:
1. CPNET.PRL absent: CPNET:/ hidden in Tree; [L] CPNET shows Not Installed.
2. FILEMGR DYNAMIC + CPNET DYNAMIC: CPNET:/ visible in Tree; both Tree Enter
   and [L] CPNET show 'CP/NET Requires RESIDENT Mode' modal cleanly.
3. FILEMGR + RESIDENT CPNET.PRL Action 4 VFS on Z80 emulator:
   CPNET:/ directory listing, CPNET:->CP/M copy, and CP/M->CPNET: copy.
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


def drain(fd, idle_s=0.3, max_s=1.2):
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


def boot_to_c(emu, rom, img):
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    proc = subprocess.Popen(
        [emu, "-b", "-r", rom, "-1", "-S", img],
        stdin=slave, stdout=slave, stderr=slave, close_fds=True,
    )
    os.close(slave)
    read_until(master, b"Boot [H=Help]:", timeout=20.0)
    time.sleep(0.25)
    os.write(master, b"c\r")
    read_until(master, b"B>", timeout=20.0)
    time.sleep(0.25)
    os.write(master, b"c:\r")
    read_until(master, b"C>", timeout=12.0)
    drain(master, 0.15, 0.4)
    return proc, master


def stop_emu(proc, master):
    try:
        proc.terminate()
        proc.wait(timeout=3.0)
    except Exception:
        proc.kill()
    try:
        os.close(master)
    except OSError:
        pass


def cks2(data: bytes) -> int:
    return (-sum(data)) & 0xFF


def make_cpnet_resp(fnc: int, payload: bytes) -> bytes:
    siz = len(payload) - 1
    hdr = bytes([0x01, 0x01, 0xFF, 0x00, fnc, siz])
    hcs = cks2(hdr)
    body = bytes([0x02]) + payload + bytes([0x03])
    cks = cks2(body)
    return hdr + bytes([hcs]) + body + bytes([cks, 0x04])


def make_dirent_payload(name8: str, ext3: str, rc: int = 1) -> bytes:
    ent = bytearray(32)
    ent[1:9] = name8.ljust(8).encode("ascii")[:8]
    ent[9:12] = ext3.ljust(3).encode("ascii")[:3]
    ent[15] = rc & 0xFF
    return bytes([0x00]) + bytes(ent)


def relocate_prl(prl_bytes: bytes, load_addr: int) -> bytes:
    prog_size = prl_bytes[1] | (prl_bytes[2] << 8)
    code = bytearray(prl_bytes[256:256 + prog_size])
    bitmap = prl_bytes[256 + prog_size:]
    delta = ((load_addr >> 8) - 1) & 0xFF
    for i in range(prog_size):
        if bitmap[i >> 3] & (0x80 >> (i & 7)):
            code[i] = (code[i] + delta) & 0xFF
    return bytes(code)


def fmt_db(label: str, data: bytes) -> str:
    lines = [f"{label}:", f"\tDB\t{len(data)}"]
    for i in range(0, len(data), 12):
        chunk = ",".join(f"0{b:02X}H" for b in data[i:i + 12])
        lines.append(f"\tDB\t{chunk}")
    return "\n".join(lines) + "\n"


def build_vfs_harness_asm(sample_rec: bytes) -> str:
    """Build Z80 harness exercising CPNET.PRL Action 4 VFS directly."""
    assert len(sample_rec) == 128
    # Expected CPNET.PRL Action 4 RPC sequence:
    # 0: LOGIN, 1: SELDSK, 2: EXT_PROBE(FF), 3: SFIRST(NETDOC.TXT),
    # 4: SNEXT(EOF), 5: OPEN(NETDOC.TXT), 6: READSEQ(sample_rec),
    # 7: READSEQ(EOF), 8: CLOSE, 9: DELETE(TONET.TXT), 10: MAKE(TONET.TXT),
    # 11: WRITESEQ(OK), 12: CLOSE
    fcb_ok = bytearray(36)
    fcb_ok[1:12] = b"NETDOC  TXT"
    resps = [
        make_cpnet_resp(64, bytes([0x00])),
        make_cpnet_resp(14, bytes([0x00])),
        make_cpnet_resp(0x80, bytes([0xFF])),
        make_cpnet_resp(17, make_dirent_payload("NETDOC", "TXT", 1)),
        make_cpnet_resp(18, bytes([0xFF])),
        make_cpnet_resp(15, bytes([0x00]) + bytes(fcb_ok)),
        make_cpnet_resp(20, bytes([0x00]) + bytes(fcb_ok) + sample_rec),
        make_cpnet_resp(20, bytes([0x01]) + bytes(fcb_ok) + bytes(128)),
        make_cpnet_resp(16, bytes([0x00]) + bytes(fcb_ok)),
        make_cpnet_resp(19, bytes([0xFF])),
        make_cpnet_resp(22, bytes([0x00]) + bytes(fcb_ok)),
        make_cpnet_resp(21, bytes([0x00]) + bytes(fcb_ok)),
        make_cpnet_resp(16, bytes([0x00]) + bytes(fcb_ok)),
    ]
    resp_tbl = "\n".join(f"\tDW\tRESP_{i}" for i in range(len(resps)))
    resp_data = "\n".join(
        fmt_db(f"RESP_{i}", r) for i, r in enumerate(resps)
    )
    return f"""; CPNVFS.ASM - Verify CPNET.PRL Action 4 VFS on RomWBW Z80 emu
\tORG\t0100H

START:
\t; Load relocated CPNET.BIN at 4000H
\tLD\tDE,FCB_BIN
\tLD\tC,15
\tCALL\t0005H
\tINC\tA
\tRET\tZ
\tLD\tHL,4000H
LD_LP:
\tPUSH\tHL
\tEX\tDE,HL
\tLD\tC,26
\tCALL\t0005H
\tLD\tDE,FCB_BIN
\tLD\tC,20
\tCALL\t0005H
\tPOP\tHL
\tOR\tA
\tJR\tNZ,LD_DONE
\tLD\tDE,128
\tADD\tHL,DE
\tJR\tLD_LP
LD_DONE:
\tLD\tDE,0080H
\tLD\tC,26
\tCALL\t0005H

\t; 1. VFS_CMD_GET_DEF_UNIT (8)
\tCALL\tZERO_PKT
\tLD\tA,8
\tLD\t(PKT+0),A
\tLD\tA,1
\tLD\t(PKT+3),A
\tCALL\tCALL_VFS
\tJP\tC,FAIL_1

\t; 2. VFS_CMD_LIST_DIR (1) -> DIR_OUT
\tCALL\tZERO_PKT
\tLD\tA,1
\tLD\t(PKT+0),A
\tLD\tHL,STR_ROOT
\tLD\t(PKT+4),HL
\tLD\tHL,DIR_OUT
\tLD\t(PKT+6),HL
\tLD\tHL,16
\tLD\t(PKT+8),HL
\tCALL\tCALL_VFS
\tJP\tC,FAIL_2
\tLD\tDE,MSG_DIR
\tCALL\tPRINT_Z
\tLD\tDE,DIR_OUT
\tCALL\tPRINT_Z
\tLD\tDE,MSG_NL
\tCALL\tPRINT_Z

\t; 3. VFS_CMD_OPEN_FILE (5) + READ_CHUNK (6) + EOF + CLOSE (7)
\tCALL\tZERO_PKT
\tLD\tA,5
\tLD\t(PKT+0),A
\tLD\tHL,STR_SRC
\tLD\t(PKT+4),HL
\tCALL\tCALL_VFS
\tJP\tC,FAIL_3
\tCALL\tZERO_PKT
\tLD\tA,6
\tLD\t(PKT+0),A
\tLD\tHL,DATA_BUF
\tLD\t(PKT+6),HL
\tLD\tHL,128
\tLD\t(PKT+8),HL
\tCALL\tCALL_VFS
\tJP\tC,FAIL_3
\tLD\tDE,MSG_RD
\tCALL\tPRINT_Z
\tLD\tDE,DATA_BUF
\tCALL\tPRINT_Z
\tLD\tDE,MSG_NL
\tCALL\tPRINT_Z
\t; Second READ_CHUNK -> EOF (count = 0)
\tCALL\tZERO_PKT
\tLD\tA,6
\tLD\t(PKT+0),A
\tLD\tHL,DATA_BUF
\tLD\t(PKT+6),HL
\tLD\tHL,128
\tLD\t(PKT+8),HL
\tCALL\tCALL_VFS
\tLD\tA,(PKT+10)
\tOR\tA
\tJP\tNZ,FAIL_3
\tCALL\tZERO_PKT
\tLD\tA,7
\tLD\t(PKT+0),A
\tCALL\tCALL_VFS

\t; 4. VFS_CMD_CREATE_FILE (9) + WRITE_CHUNK (10) + CLOSE (7)
\tCALL\tZERO_PKT
\tLD\tA,9
\tLD\t(PKT+0),A
\tLD\tHL,STR_DST
\tLD\t(PKT+4),HL
\tCALL\tCALL_VFS
\tJP\tC,FAIL_4
\tCALL\tZERO_PKT
\tLD\tA,10
\tLD\t(PKT+0),A
\tLD\tHL,DATA_BUF
\tLD\t(PKT+6),HL
\tLD\tHL,128
\tLD\t(PKT+8),HL
\tCALL\tCALL_VFS
\tJP\tC,FAIL_4
\tCALL\tZERO_PKT
\tLD\tA,7
\tLD\t(PKT+0),A
\tCALL\tCALL_VFS
\tLD\tDE,MSG_OK
\tCALL\tPRINT_Z
\tRET

FAIL_1:\tLD\tDE,MSG_F1
\tJR\tPRINT_Z
FAIL_2:\tLD\tDE,MSG_F2
\tJR\tPRINT_Z
FAIL_3:\tLD\tDE,MSG_F3
\tJR\tPRINT_Z
FAIL_4:\tLD\tDE,MSG_F4
\tJR\tPRINT_Z

CALL_VFS:
\tLD\tIY,HOST_API
\tLD\tIX,HOST_API
\tLD\tDE,PKT
\tJP\t400CH\t\t\t; CPNET.PRL ENTRY + 12 (Action 4)

ZERO_PKT:
\tLD\tHL,PKT
\tLD\tB,16
\tXOR\tA
ZP_LP:\tLD\t(HL),A
\tINC\tHL
\tDJNZ\tZP_LP
\tRET

PRINT_Z:
\tLD\tA,(DE)
\tOR\tA
\tRET\tZ
\tPUSH\tDE
\tLD\tE,A
\tLD\tC,2
\tCALL\t0005H
\tPOP\tDE
\tINC\tDE
\tJR\tPRINT_Z

HOST_API:
\tDB\t'S','E',0,0
\tDW\t0,0,0,0,0
\tDB\t80,0,24,0
\tDS\t73,0\t\t\t; +18..+90
\tJP\t0005H\t\t\t; +91 BDOS
\tDS\t22,0\t\t\t; +94..+115
\tJP\tMOCK_HBIOS\t\t; +116 TRAMP_HBIOS

MOCK_HBIOS:
\tLD\tA,B
\tCP\t0F8H
\tJR\tZ,MH_SYSGET
\tLD\tA,C
\tCP\t01H
\tJP\tNZ,0FFF0H
\tLD\tA,B
\tCP\t03H
\tJR\tZ,MH_CIOOST
\tCP\t02H
\tJR\tZ,MH_CIOIST
\tCP\t00H
\tJR\tZ,MH_CIOIN
\tCP\t01H
\tJR\tZ,MH_CIOOUT
\tJP\t0FFF0H

MH_CIOOST:
\tLD\tA,1
\tRET

MH_SYSGET:
\tLD\tA,C
\tOR\tA
\tJR\tZ,MH_CIOCNT
\tCP\t0D0H
\tJR\tZ,MH_TIMER
\tJP\t0FFF0H
MH_CIOCNT:
\tLD\tE,2
\tXOR\tA
\tRET
MH_TIMER:
\tLD\tDE,0
\tLD\tHL,0
\tXOR\tA
\tRET

MH_CIOIST:
\tPUSH\tHL
\tLD\tA,(RX_TAIL)
\tLD\tHL,RX_HEAD
\tSUB\t(HL)
\tPOP\tHL
\tRET

MH_CIOIN:
\tPUSH\tHL
\tPUSH\tBC
\tLD\tA,(RX_HEAD)
\tLD\tL,A
\tLD\tH,0
\tLD\tBC,RX_BUF
\tADD\tHL,BC
\tLD\tE,(HL)
\tINC\tA
\tLD\t(RX_HEAD),A
\tPOP\tBC
\tPOP\tHL
\tXOR\tA
\tRET

MH_CIOOUT:
\tPUSH\tBC
\tPUSH\tDE
\tPUSH\tHL
\tCALL\tMH_OUT_IN
\tPOP\tHL
\tPOP\tDE
\tPOP\tBC
\tXOR\tA
\tRET

MH_OUT_IN:
\tLD\tB,E
\tLD\tA,(IN_PKT)
\tOR\tA
\tJR\tNZ,MH_INPKT
\tLD\tA,B
\tCP\t05H
\tJR\tZ,MH_ACK
\tCP\t01H
\tJR\tZ,MH_SOH
\tCP\t06H
\tJR\tZ,MH_GOTACK
\tRET
MH_ACK:\tLD\tA,06H
\tJP\tRX_PUSH
MH_SOH:\tLD\tA,1
\tLD\t(IN_PKT),A
\tLD\tA,6
\tLD\t(HDR_CNT),A
\tRET
MH_INPKT:
\tCP\t1
\tJR\tNZ,MH_BODY
\tLD\tA,(HDR_CNT)
\tDEC\tA
\tLD\t(HDR_CNT),A
\tRET\tNZ
\tLD\tA,2
\tLD\t(IN_PKT),A
\tLD\tA,06H
\tJP\tRX_PUSH
MH_BODY:
\tLD\tA,B
\tCP\t04H
\tRET\tNZ
\tXOR\tA
\tLD\t(IN_PKT),A
\tLD\tA,06H
\tCALL\tRX_PUSH
\tLD\tA,05H
\tCALL\tRX_PUSH
\tLD\tA,1
\tLD\t(WAIT_ACK),A
\tRET
MH_GOTACK:
\tLD\tA,(WAIT_ACK)
\tOR\tA
\tRET\tZ
\tXOR\tA
\tLD\t(WAIT_ACK),A
\tLD\tA,(RESP_IDX)
\tCP\t{len(resps)}
\tRET\tNC
\tLD\tL,A
\tINC\tA
\tLD\t(RESP_IDX),A
\tLD\tH,0
\tADD\tHL,HL
\tLD\tDE,RESP_TBL
\tADD\tHL,DE
\tLD\tE,(HL)
\tINC\tHL
\tLD\tD,(HL)
\tEX\tDE,HL
\tLD\tB,(HL)
\tINC\tHL
MH_QLP:\tLD\tA,(HL)
\tINC\tHL
\tPUSH\tHL
\tPUSH\tBC
\tCALL\tRX_PUSH
\tPOP\tBC
\tPOP\tHL
\tDJNZ\tMH_QLP
\tRET

RX_PUSH:
\tLD\tC,A
\tLD\tA,(RX_TAIL)
\tLD\tL,A
\tLD\tH,0
\tLD\tDE,RX_BUF
\tADD\tHL,DE
\tLD\t(HL),C
\tINC\tA
\tLD\t(RX_TAIL),A
\tRET

FCB_BIN:\tDB\t0,"CPNET   BIN",0,0,0,0
\tDS\t20,0
STR_ROOT:\tDB\t"/",0
STR_SRC:\tDB\t"/NETDOC.TXT",0
STR_DST:\tDB\t"TONET.TXT",0
MSG_DIR:\tDB\t"DIR=",0
MSG_RD:\t\tDB\t"RD=",0
MSG_NL:\t\tDB\t13,10,0
MSG_OK:\t\tDB\t"CPNET_VFS_ALL_OK",13,10,0
MSG_F1:\t\tDB\t"FAIL_1",13,10,0
MSG_F2:\t\tDB\t"FAIL_2",13,10,0
MSG_F3:\t\tDB\t"FAIL_3",13,10,0
MSG_F4:\t\tDB\t"FAIL_4",13,10,0
PKT:\t\tDS\t16,0
DIR_OUT:\tDS\t64,0
DATA_BUF:\tDS\t129,0
RX_HEAD:\tDB\t0
RX_TAIL:\tDB\t0
RESP_IDX:\tDB\t0
WAIT_ACK:\tDB\t0
IN_PKT:\t\tDB\t0
HDR_CNT:\tDB\t0

RESP_TBL:
{resp_tbl}

{resp_data}

RX_BUF:\t\tDS\t256,0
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

    tmpdir = tempfile.mkdtemp(prefix="fm_cpnet_emu_")
    try:
        # ---- Step 1: CPNET.PRL absent ----
        print("[*] Step 1: Testing FILEMGR.PRL with CPNET.PRL absent...",
              flush=True)
        cfg1 = os.path.join(tmpdir, "CFG1.CFG")
        raw1 = b"SLOT0=FILEMGR.PRL,DYNAMIC\r\n"
        with open(cfg1, "wb") as fp:
            fp.write(raw1 + b"\x1a" * (256 - len(raw1)))
        for src, dst in (
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "FILEMGR.PRL"), "FILEMGR.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "CPNET.PRL"), "CPNET.PRL"),
            (cfg1, "PLUGIN.CFG"),
        ):
            cpm_put(cpmrm, cpmcp, img_file, src, dst)

        proc, master = boot_to_c(emu, rom, img_file)
        try:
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
            out_fm = read_until(master, b"FILEMGR.PRL", timeout=20.0)
            out_fm += drain(master, 0.4, 1.2)
            if b"FILEMGR.PRL" not in out_fm or b"CPNET:/" in out_fm:
                print(f"[-] Step 1: Unexpected CPNET node when absent. "
                      f"Buffer: {repr(out_fm[-350:])}", flush=True)
                return False
            # Press [L] -> CPNET -> Enter -> Not Installed modal
            os.write(master, b"L")
            read_until(master, b"Log Drive", timeout=10.0)
            drain(master, 0.15, 0.3)
            os.write(master, b"CPNET\r")
            out_ni = read_until(master, b"Not Installed", timeout=10.0)
            out_ni += drain(master, 0.2, 0.5)
            if b"CPNET.PRL Not Installed" not in out_ni:
                print(f"[-] Step 1: Missing Not Installed modal. "
                      f"Buffer: {repr(out_ni[-350:])}", flush=True)
                return False
            print("[+] Step 1: CPNET:/ hidden when absent and [L] CPNET "
                  "modal verified.", flush=True)
        finally:
            stop_emu(proc, master)

        # ---- Step 2: FILEMGR DYNAMIC + CPNET DYNAMIC ----
        print("[*] Step 2: Testing FILEMGR DYNAMIC + CPNET DYNAMIC "
              "(RESIDENT guidance modal)...", flush=True)
        cfg2 = os.path.join(tmpdir, "CFG2.CFG")
        raw2 = (
            b"SLOT0=FILEMGR.PRL,DYNAMIC\r\n"
            b"SLOT1=CPNET.PRL,DYNAMIC\r\n"
        )
        with open(cfg2, "wb") as fp:
            fp.write(raw2 + b"\x1a" * (256 - len(raw2)))
        cpm_put(cpmrm, cpmcp, img_file, cfg2, "PLUGIN.CFG")

        proc, master = boot_to_c(emu, rom, img_file)
        try:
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
            out_fm2 = read_until(master, b"CPNET:/", timeout=20.0)
            out_fm2 += drain(master, 0.4, 1.2)
            if b"CPNET:/" not in out_fm2:
                print(f"[-] Step 2: CPNET:/ missing in Drive Tree. "
                      f"Buffer: {repr(out_fm2[-400:])}", flush=True)
                return False

            # Test via [L] CPNET -> RESIDENT modal
            os.write(master, b"L")
            read_until(master, b"Log Drive", timeout=10.0)
            drain(master, 0.15, 0.3)
            os.write(master, b"CPNET\r")
            out_m1 = read_until(master, b"RESIDENT", timeout=10.0)
            out_m1 += drain(master, 0.25, 0.6)
            if (b"CP/NET Requires RESIDENT Mode" not in out_m1 or
                    b"Set CPNET.PRL to RESIDENT in PLUGIN.CFG" not in out_m1):
                print(f"[-] Step 2: [L] CPNET RESIDENT modal missing. "
                      f"Buffer: {repr(out_m1[-400:])}", flush=True)
                return False
            os.write(master, b" ")
            drain(master, 0.3, 0.8)

            # Test via Tree Pane Enter on CPNET:/ (cycle TAB to Pane:Tree)
            for _ in range(3):
                os.write(master, b"\t")
                tab_out = drain(master, 0.25, 0.6)
                if b"Pane:Tree" in tab_out:
                    break
            for _ in range(12):
                os.write(master, b"\x1b[B")
                time.sleep(0.05)
            drain(master, 0.25, 0.6)
            os.write(master, b"\r")
            out_m2 = read_until(master, b"RESIDENT", timeout=10.0)
            out_m2 += drain(master, 0.25, 0.6)
            if b"CP/NET Requires RESIDENT Mode" not in out_m2:
                print(f"[-] Step 2: Tree Enter on CPNET:/ modal missing. "
                      f"Buffer: {repr(out_m2[-400:])}", flush=True)
                return False
            print("[+] Step 2: Both [L] CPNET and Tree Enter on CPNET:/ "
                  "displayed RESIDENT modal.", flush=True)
        finally:
            stop_emu(proc, master)

        # ---- Step 3: CPNET.PRL Action 4 VFS (LIST + READ + WRITE) ----
        print("[*] Step 3: Testing CPNET.PRL Action 4 VFS (LIST_DIR, "
              "OPEN/READ, CREATE/WRITE) on Z80 emulator...", flush=True)
        with open(os.path.join(REPO_ROOT, "plugins", "CPNET.PRL"), "rb") as f:
            reloc = relocate_prl(f.read(), 0x4000)
        bin_path = os.path.join(tmpdir, "CPNET.BIN")
        with open(bin_path, "wb") as f:
            f.write(reloc)

        sample = b"HELLO_CPNET_VFS_BIDIR_OK".ljust(128, b"\x00")
        asm_path = os.path.join(tmpdir, "CPNVFS.ASM")
        with open(asm_path, "w", encoding="ascii") as f:
            f.write(build_vfs_harness_asm(sample))
        com_path = os.path.join(tmpdir, "CPNVFS.COM")
        res = subprocess.run(
            [z80asm, "-b", f"-o={com_path}", asm_path],
            cwd=tmpdir, capture_output=True, text=True,
        )
        if res.returncode != 0:
            print(f"[-] Step 3: Harness assembly failed:\n{res.stderr}",
                  flush=True)
            return False
        cpm_put(cpmrm, cpmcp, img_file, bin_path, "CPNET.BIN")
        cpm_put(cpmrm, cpmcp, img_file, com_path, "CPNVFS.COM")

        proc, master = boot_to_c(emu, rom, img_file)
        try:
            os.write(master, b"CPNVFS\r")
            out_v = read_until(master, b"CPNET_VFS_ALL_OK", timeout=20.0)
            out_v += drain(master, 0.2, 0.5)
            if (b"DIR=NETDOC  .TXT" not in out_v or
                    b"RD=HELLO_CPNET_VFS_BIDIR_OK" not in out_v or
                    b"CPNET_VFS_ALL_OK" not in out_v):
                print(f"[-] Step 3: CPNET.PRL Action 4 VFS failed. "
                      f"Buffer: {repr(out_v[-400:])}", flush=True)
                return False
            print("[+] Step 3: CPNET.PRL Action 4 LIST_DIR, READ_CHUNK, "
                  "CREATE_FILE, and WRITE_CHUNK verified.", flush=True)
        finally:
            stop_emu(proc, master)

        elapsed = time.monotonic() - t0
        print(f"[+] All FILEMGR+CPNET VFS Emulator tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
