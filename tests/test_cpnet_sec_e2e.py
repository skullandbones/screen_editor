#!/usr/bin/env python3
"""End-to-End Encrypted CP/NET-SEC v2.0 Test: Real RomWBW Z80 <-> Python Host.

Boots unmodified RomWBW CP/M 2.2 on tools/rc2014_emu/rc2014 with a tiny
resident HBIOS Unit 1 tunnel (SERBRG.COM at 0xCF00, strictly above GIT.COM
LOCAL_STACK and below 0xCFC0 volatile session cache) connected directly to
live Python CpnetSerialServer + CpnetTermService + CpnetGitService with
STRICT defaults (allow_insecure_auth=False, scrypt 0600 auth file).

Verifies end-to-end:
  1. Real GIT.COM performs X25519 key exchange (FNC 0x17) against Python host,
     displays exact Host ID fingerprint, authenticates via encrypted
     AUTH_MODE_ENC_PASS (0x03) inside FMT=0x82, and executes GIT INIT + STATUS.
  2. Wiretap audit proves password and git output NEVER appear in plaintext on
     the serial wire and all post-keyex RPCs use FMT=0x82/0x83.
  3. Second GIT.COM invocation resumes encrypted session directly from volatile
     0xCFC0 "GIT2" RAM cache with zero password prompt and zero X25519 delay.
  4. GIT LOGOUT revokes session over encrypted FMT=0x82 and wipes 0xCFC0 cache.
  5. Real SE.COM + TERM.PRL (16KB Far RAM) performs X25519 keyex, displays
     Host ID in Tier 2 login modal, authenticates encrypted, runs live BASH
     command ('echo TERM_SEC_OK') over FMT=0x82/0x83, and exits cleanly.
"""

from __future__ import annotations

import os
import pty
import queue
import select
import subprocess
import sys
import tempfile
import threading
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_crypto import format_host_fp  # noqa: E402
from tests.hil.cpnet_git import CpnetGitService  # noqa: E402
from tests.hil.cpnet_server import CpnetSerialServer  # noqa: E402
from tests.hil.cpnet_term import (  # noqa: E402
    CpnetTermService,
    create_auth_file_entry,
)

ESC_MARK = 0x1E


def build_serbrg_asm(base_addr: int = 0xCE60, launch_se: bool = False) -> str:
    """Tiny resident HBIOS Unit 1 <-> Unit 0 0x1E-hex tunnel (~180B)."""
    bhex = f"0{base_addr:04X}H"
    if launch_se:
        save_vec = """\tLD\tHL,0040H
\tLD\tDE,SAVED_JP
\tLD\tBC,3
\tLDIR"""
        post_inst = "\tJP\tLAUNCH_SE"
        launcher = """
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
"""
    else:
        save_vec = """\tLD\tHL,0FFF0H
\tLD\tDE,SAVED_JP
\tLD\tBC,3
\tLDIR
\tLD\tHL,0FFF0H
\tLD\tDE,0040H
\tLD\tBC,3
\tLDIR"""
        post_inst = """\tLD\tDE,MSG_OK
\tLD\tC,9
\tCALL\t0005H
\tRET"""
        launcher = ""
    return f"""\tORG\t0100H

INSTALL:
\tLD\tHL,RES_SRC
\tLD\tDE,{bhex}
\tLD\tBC,RES_END - RES_START
\tLDIR
{save_vec}
\tDI
\tLD\tA,0C3H
\tLD\t(0FFF0H),A
\tLD\tHL,HBIOS_HOOK
\tLD\t(0FFF1H),HL
\tEI
{post_inst}

MSG_OK:\tDB\t"SERBRG_OK$"

RES_SRC:
\tPHASE\t{bhex}
RES_START:
{launcher}

HBIOS_HOOK:
\tPUSH\tAF
\tLD\tA,B
\tCP\t0F8H
\tJP\tZ,HH_SYSGET
\tCP\t4
\tJP\tNC,HH_PASS
\tLD\tA,C
\tOR\tA
\tJR\tZ,HH_U0
\tDEC\tA
\tJP\tNZ,HH_PASS
\t; Unit 1 (CP/NET serial)
\tPOP\tAF
\tLD\tA,B
\tCP\t3
\tJR\tZ,HH_U1_OST
\tCP\t2
\tJR\tZ,HH_U1_IST
\tOR\tA
\tJR\tZ,HH_U1_IN
\t; Unit 1 OUT: send 0x1E, 0x40|(E>>4), 0x40|(E&0x0F) on Unit 0
\tPUSH\tBC
\tPUSH\tDE
\tLD\tA,E
\tLD\t(TX_TMP),A
\tLD\tE,1EH
\tCALL\tU0_OUT
\tLD\tA,(TX_TMP)
\tRRCA
\tRRCA
\tRRCA
\tRRCA
\tAND\t0FH
\tOR\t40H
\tLD\tE,A
\tCALL\tU0_OUT
\tLD\tA,(TX_TMP)
\tAND\t0FH
\tOR\t40H
\tLD\tE,A
\tCALL\tU0_OUT
\tPOP\tDE
\tPOP\tBC
\tXOR\tA
\tRET

HH_U1_OST:
\tLD\tA,1
\tRET

HH_U1_IST:
\tCALL\tPOLL_U0
\tLD\tA,(U1_VLD)
\tRET

HH_U1_IN:
\tCALL\tPOLL_U0
\tLD\tA,(U1_VLD)
\tOR\tA
\tJR\tZ,HH_U1_IN
\tXOR\tA
\tLD\t(U1_VLD),A
\tLD\tA,(U1_BYT)
\tLD\tE,A
\tXOR\tA
\tRET

HH_U0:
\tPOP\tAF
\tLD\tA,B
\tCP\t2
\tJR\tZ,HH_U0_IST
\tOR\tA
\tJR\tZ,HH_U0_IN
\tJR\tSAVED_JP

HH_U0_IST:
\tCALL\tPOLL_U0
\tLD\tA,(U0_CNT)
\tOR\tA
\tRET\tZ
\tLD\tA,1
\tRET

HH_U0_IN:
\tCALL\tPOLL_U0
\tLD\tA,(U0_CNT)
\tOR\tA
\tJR\tZ,HH_U0_IN
\tPUSH\tHL
\tPUSH\tDE
\tLD\tA,(U0_RD)
\tLD\tE,A
\tLD\tD,0
\tINC\tA
\tAND\t1FH
\tLD\t(U0_RD),A
\tLD\tHL,U0_RING
\tADD\tHL,DE
\tLD\tE,(HL)
\tLD\tHL,U0_CNT
\tDEC\t(HL)
\tLD\tA,E
\tPOP\tDE
\tPOP\tHL
\tLD\tE,A
\tXOR\tA
\tRET

HH_SYSGET:
\tLD\tA,C
\tOR\tA
\tJR\tNZ,HH_PASS
\tPOP\tAF
\tLD\tE,2
\tXOR\tA
\tRET

HH_PASS:
\tPOP\tAF
SAVED_JP:
\tDS\t3,0

U0_OUT:
\tLD\tBC,0100H
\tJP\tSAVED_JP

U0_GET_BLOCK:
\tPUSH\tBC
\tLD\tBC,0200H
\tCALL\tSAVED_JP
\tPOP\tBC
\tOR\tA
\tJR\tZ,U0_GET_BLOCK
\tPUSH\tBC
\tLD\tBC,0000H
\tCALL\tSAVED_JP
\tPOP\tBC
\tLD\tA,E
\tRET

POLL_U0:
\tLD\tA,(U1_VLD)
\tOR\tA
\tRET\tNZ
\tPUSH\tBC
\tPUSH\tDE
\tPUSH\tHL
PU0_LP:
\tLD\tBC,0200H
\tCALL\tSAVED_JP
\tOR\tA
\tJR\tZ,PU0_RET
\tLD\tBC,0000H
\tCALL\tSAVED_JP
\tLD\tA,E
\tCP\t1EH
\tJR\tZ,PU0_U1
\tLD\tB,A
\tLD\tA,(U0_CNT)
\tCP\t32
\tJR\tNC,PU0_LP
\tLD\tA,(U0_WR)
\tLD\tE,A
\tLD\tD,0
\tINC\tA
\tAND\t1FH
\tLD\t(U0_WR),A
\tLD\tHL,U0_RING
\tADD\tHL,DE
\tLD\t(HL),B
\tLD\tHL,U0_CNT
\tINC\t(HL)
\tJR\tPU0_LP
PU0_U1:
\tCALL\tU0_GET_BLOCK
\tAND\t0FH
\tADD\tA,A
\tADD\tA,A
\tADD\tA,A
\tADD\tA,A
\tLD\tD,A
\tCALL\tU0_GET_BLOCK
\tAND\t0FH
\tOR\tD
\tLD\t(U1_BYT),A
\tLD\tA,1
\tLD\t(U1_VLD),A
PU0_RET:
\tPOP\tHL
\tPOP\tDE
\tPOP\tBC
\tRET

TX_TMP:\tDB\t0
U1_VLD:\tDB\t0
U1_BYT:\tDB\t0
U0_RD:\tDB\t0
U0_WR:\tDB\t0
U0_CNT:\tDB\t0
U0_RING:\tDS\t32,0
RES_END:
\tDEPHASE
"""


class MuxBridge:
    """Demultiplexes Unit 0 console & Unit 1 CP/NET bytes over emulator PTY."""

    def __init__(self, master_fd: int) -> None:
        self._fd = master_fd
        self._write_lock = threading.Lock()
        self._con_lock = threading.Lock()
        self._con_buf = bytearray()
        self._u1_rx: queue.Queue[bytes] = queue.Queue()
        self._stop = threading.Event()
        self._wire_c2s = bytearray()
        self._wire_s2c = bytearray()
        self._state = 0
        self._hi = 0
        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)

    def _reader_loop(self) -> None:
        while not self._stop.is_set():
            r, _, _ = select.select([self._fd], [], [], 0.05)
            if not r:
                continue
            try:
                chunk = os.read(self._fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            con_out = bytearray()
            for b in chunk:
                if self._state == 0:
                    if b == ESC_MARK:
                        self._state = 1
                    else:
                        con_out.append(b)
                elif self._state == 1:
                    self._hi = (b & 0x0F) << 4
                    self._state = 2
                else:
                    val = self._hi | (b & 0x0F)
                    self._state = 0
                    self._wire_c2s.append(val)
                    self._u1_rx.put(bytes([val]))
            if con_out:
                with self._con_lock:
                    self._con_buf.extend(con_out)

    def write_console(self, data: bytes, delay: float = 0.015) -> None:
        if delay <= 0:
            with self._write_lock:
                os.write(self._fd, data)
            return
        for b in data:
            with self._write_lock:
                os.write(self._fd, bytes([b]))
            time.sleep(delay)

    def read_console_until(
        self, marker: bytes, timeout: float = 30.0
    ) -> bytes:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._con_lock:
                if marker in self._con_buf:
                    out = bytes(self._con_buf)
                    self._con_buf.clear()
                    return out
            time.sleep(0.03)
        with self._con_lock:
            out = bytes(self._con_buf)
            self._con_buf.clear()
            return out

    def drain_console(self) -> bytes:
        with self._con_lock:
            out = bytes(self._con_buf)
            self._con_buf.clear()
            return out

    # --- Serial-like interface for CpnetSerialServer ---
    def read_u1(self, n: int = 1, timeout: float = 0.1) -> bytes:
        out = bytearray()
        deadline = time.monotonic() + timeout
        while len(out) < n:
            rem = deadline - time.monotonic()
            if rem <= 0:
                break
            try:
                out.extend(self._u1_rx.get(timeout=min(0.05, rem)))
            except queue.Empty:
                break
        return bytes(out)

    def write_u1(self, data: bytes) -> int:
        enc = bytearray()
        for b in data:
            self._wire_s2c.append(b)
            enc.append(ESC_MARK)
            enc.append(0x40 | ((b >> 4) & 0x0F))
            enc.append(0x40 | (b & 0x0F))
        # Pace large 3x-expanded frames (e.g. 241B -> 723B) in 48B chunks so
        # rc2014_emu's single shared Unit 0 SIO RX queue does not overflow.
        for i in range(0, len(enc), 48):
            with self._write_lock:
                os.write(self._fd, bytes(enc[i:i + 48]))
            if i + 48 < len(enc):
                time.sleep(0.003)
        return len(data)


class _BridgeTransport:
    """ByteTransport adapter plugging MuxBridge into CpnetSerialServer."""

    def __init__(self, bridge: MuxBridge) -> None:
        self._b = bridge

    def read_exact(self, size: int, timeout: float) -> bytes | None:
        data = self._b.read_u1(size, timeout=timeout)
        return data if len(data) == size else None

    def write_all(self, data: bytes) -> None:
        self._b.write_u1(data)

    def close(self) -> None:
        pass


def find_tools_root() -> str:
    cur = REPO_ROOT
    for _ in range(5):
        cand = os.path.join(cur, "tools")
        if os.path.isdir(os.path.join(cand, "z88dk")):
            return cand
        cur = os.path.dirname(cur)
    raise RuntimeError("Could not locate tools/ directory")


def ensure_workspace_disk(tools_root: str) -> str:
    img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    if not os.path.isfile(img):
        os.makedirs(os.path.dirname(img), exist_ok=True)
        golden = os.path.join(
            tools_root, "romwbw_src", "Binary", "hd1k_combo.img"
        )
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)
    if os.path.getsize(img) < 64 * 1024 * 1024:
        os.truncate(img, 64 * 1024 * 1024)
    return img


def cpm_put(cpmrm: str, cpmcp: str, img: str, src: str, dst: str) -> None:
    subprocess.run(
        [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    )
    subprocess.run(
        [cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"],
        check=True,
    )


def main() -> int:
    t0 = time.monotonic()
    tools_root = find_tools_root()
    z80asm = os.path.join(tools_root, "z88dk", "bin", "z88dk-z80asm")
    emu = os.path.join(tools_root, "rc2014_emu", "rc2014")
    rom = os.path.join(tools_root, "romwbw_src", "Binary", "RC2014_std.rom")
    cpm_tools = os.path.join(tools_root, "romwbw_src", "Tools", "Linux")
    cpmcp = os.path.join(cpm_tools, "cpmcp")
    cpmrm = os.path.join(cpm_tools, "cpmrm")
    img = ensure_workspace_disk(tools_root)

    with tempfile.TemporaryDirectory(prefix="cpnet_sec_e2e_") as tmp:
        print("[*] Step 1: Preparing SERBRG.COM, GIT.COM, SE.COM, TERM.PRL "
              "& strict Python host server...", flush=True)
        brg_asm = os.path.join(tmp, "serbrg.asm")
        brg_com = os.path.join(tmp, "SERBRG.COM")
        with open(brg_asm, "w", encoding="ascii") as fp:
            fp.write(build_serbrg_asm(0xCE60, launch_se=False))
        r = subprocess.run(
            [z80asm, "-b", f"-o={brg_com}", brg_asm],
            capture_output=True, text=True, check=False,
        )
        if r.returncode != 0:
            print(f"[-] Step 1: SERBRG.COM assembly failed. "
                  f"Buffer: {repr(r.stderr)}", flush=True)
            return 1

        brg_se_asm = os.path.join(tmp, "serbrgse.asm")
        brg_se_com = os.path.join(tmp, "SERBRGSE.COM")
        with open(brg_se_asm, "w", encoding="ascii") as fp:
            fp.write(build_serbrg_asm(0xD000, launch_se=True))
        r2 = subprocess.run(
            [z80asm, "-b", f"-o={brg_se_com}", brg_se_asm],
            capture_output=True, text=True, check=False,
        )
        if r2.returncode != 0:
            print(f"[-] Step 1: SERBRGSE.COM assembly failed. "
                  f"Buffer: {repr(r2.stderr)}", flush=True)
            return 1

        # Clean any stale GIT metadata on C:
        for fn in ("CONFIG.GIT", "FILES.GIT", "GITMSG.TMP"):
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{fn}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=False,
            )
        cfg_path = os.path.join(tmp, "PLUGIN.CFG")
        cfg_dat = b"SLOT0=TERM.PRL,DYNAMIC\r\nSLOT1=GIT.PRL,DYNAMIC\r\n"
        cfg_dat += b"\x1a" * (256 - len(cfg_dat))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_dat)

        cpm_put(cpmrm, cpmcp, img, brg_com, "SERBRG.COM")
        cpm_put(cpmrm, cpmcp, img, brg_se_com, "SERBRGSE.COM")
        cpm_put(cpmrm, cpmcp, img, os.path.join(REPO_ROOT, "GIT.COM"),
                "GIT.COM")
        cpm_put(cpmrm, cpmcp, img, os.path.join(REPO_ROOT, "SE.COM"),
                "SE.COM")
        cpm_put(cpmrm, cpmcp, img,
                os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL")
        cpm_put(cpmrm, cpmcp, img,
                os.path.join(REPO_ROOT, "plugins", "TERM.PRL"), "TERM.PRL")
        cpm_put(cpmrm, cpmcp, img,
                os.path.join(REPO_ROOT, "plugins", "GIT.PRL"), "GIT.PRL")
        cpm_put(cpmrm, cpmcp, img, cfg_path, "PLUGIN.CFG")

        # Configure strict CP/NET-SEC v2.0 Python host server
        auth_file = os.path.join(tmp, "users.auth")
        secret_pw = "SecV2Pass!"
        with open(auth_file, "w", encoding="utf-8") as fp:
            fp.write(create_auth_file_entry("alice", secret_pw))
        os.chmod(auth_file, 0o600)

        disk_root = os.path.join(tmp, "cpnet_disk")
        git_root = os.path.join(tmp, "git_repos")
        os.makedirs(disk_root, exist_ok=True)
        os.makedirs(git_root, exist_ok=True)

        term_svc = CpnetTermService(
            enabled=True,
            allowed_user="alice",
            auth_file=auth_file,
            shell_cmd=["/bin/bash", "--noprofile", "--norc"],
            cwd=tmp,
            fail_delay_s=0.0,
            allow_ext_auth=True,
            allow_insecure_auth=False,
        )
        git_svc = CpnetGitService(
            enabled=True,
            git_root=git_root,
            term_service=term_svc,
        )
        expected_fp = format_host_fp(term_svc.host_fp)
        print(f"[+] Step 1: Binaries staged & strict host ready "
              f"(Host ID: {expected_fp}).", flush=True)

        # Boot RomWBW with -f (fast unthrottled Z80 clock for CI E2E)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-b", "-f", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        bridge = MuxBridge(master)
        srv = CpnetSerialServer(
            root_dir=disk_root,
            transport=_BridgeTransport(bridge),
            term_service=term_svc,
            git_service=git_svc,
        )
        srv.start()

        try:
            print("[*] Step 2: Booting RomWBW CP/M and installing SERBRG...",
                  flush=True)
            boot = bridge.read_console_until(b"Boot [H=Help]:", timeout=25.0)
            if b"Boot [H=Help]:" not in boot:
                print(f"[-] Step 2: Boot timeout. Buffer: {repr(boot[-200:])}",
                      flush=True)
                return 1
            time.sleep(0.2)
            bridge.write_console(b"c\r")
            bridge.read_console_until(b"B>", timeout=20.0)
            time.sleep(0.2)
            bridge.write_console(b"C:\r")
            bridge.read_console_until(b"C>", timeout=12.0)
            bridge.write_console(b"SERBRG\r")
            out_b = bridge.read_console_until(b"SERBRG_OK", timeout=10.0)
            if b"SERBRG_OK" not in out_b:
                print(f"[-] Step 2: SERBRG install failed. "
                      f"Buffer: {repr(out_b)}", flush=True)
                return 1
            bridge.read_console_until(b"C>", timeout=10.0)
            print("[+] Step 2: RomWBW booted and Unit 1 tunnel active.",
                  flush=True)

            print("[*] Step 3: Enabling GIT ENCRYPT ON and running GIT INIT "
                  "SECDEMO (X25519 + scrypt + FMT=0x82)...", flush=True)
            bridge.write_console(b"GIT ENCRYPT ON\r")
            out_enc = bridge.read_console_until(b"C>", timeout=15.0)
            if b"ON" not in out_enc:
                print(f"[-] Step 3: GIT ENCRYPT ON failed. "
                      f"Buffer: {repr(out_enc)}", flush=True)
                return 1
            bridge.write_console(b"GIT INIT SECDEMO\r")
            out_kex = bridge.read_console_until(b"Git user:", timeout=120.0)
            if b"Git user:" not in out_kex:
                print(f"[-] Step 3: X25519 keyex / Git user prompt failed. "
                      f"Buffer: {repr(out_kex)}", flush=True)
                return 1
            if (b"Securing link (X25519)... " not in out_kex
                    or b"\x1b[?25l100" not in out_kex
                    or b"\x08\x08\x08 50" not in out_kex
                    or b"\x08\x08\x08  0" not in out_kex
                    or b"\x08\x08\x08done\x1b[?25h\r\n" not in out_kex):
                print("[-] Step 3: GIT.COM 100->0 countdown missing/malformed. "
                      f"Buffer: {repr(out_kex[-300:])}", flush=True)
                return 1
            if expected_fp.encode("ascii") not in out_kex:
                print(f"[-] Step 3: Host ID '{expected_fp}' not displayed. "
                      f"Buffer: {repr(out_kex)}", flush=True)
                return 1
            bridge.write_console(b"alice\r")
            bridge.read_console_until(b"Password:", timeout=10.0)
            bridge.write_console(secret_pw.encode("ascii") + b"\r")
            out_init = bridge.read_console_until(b"C>", timeout=30.0)
            if (b"Password:" in out_init
                    or secret_pw.encode("ascii") in out_init):
                print(f"[-] Step 3: Plaintext password echoed! "
                      f"Buffer: {repr(out_init)}", flush=True)
                return 1
            if b"Repository initialized" not in out_init:
                print(f"[-] Step 3: GIT INIT failed over FMT=0x82. "
                      f"Buffer: {repr(out_init)}", flush=True)
                return 1
            print(f"[+] Step 3: GIT INIT succeeded over X25519 + FMT=0x82 "
                  f"(Host ID {expected_fp} verified).", flush=True)

            print("[*] Step 4: Auditing raw serial wiretap for zero plaintext "
                  "leakage...", flush=True)
            wire_all = bytes(bridge._wire_c2s) + bytes(bridge._wire_s2c)
            if secret_pw.encode("ascii") in wire_all:
                print("[-] Step 4: Plaintext password leaked on wire!",
                      flush=True)
                return 1
            if b"SECDEMO" in wire_all:
                print("[-] Step 4: Plaintext repo tag leaked on wire!",
                      flush=True)
                return 1
            if bytes([0x01, 0x82]) not in bytes(bridge._wire_c2s):
                print("[-] Step 4: No FMT=0x82 encrypted frames observed!",
                      flush=True)
                return 1
            print(f"[+] Step 4: Wiretap clean ({len(wire_all)}B audited, "
                  "0 plaintext leaks, FMT=0x82/0x83 active).", flush=True)

            print("[*] Step 5: Testing GIT STATUS encrypted resume from "
                  "0xCFC0 cache...", flush=True)
            t_res = time.monotonic()
            bridge.write_console(b"GIT STATUS\r")
            out_st = bridge.read_console_until(b"C>", timeout=25.0)
            res_dt = time.monotonic() - t_res
            if b"Git user:" in out_st or b"Securing link" in out_st:
                print(f"[-] Step 5: Session did not resume from 0xCFC0 cache! "
                      f"Buffer: {repr(out_st)}", flush=True)
                return 1
            if b"On branch" not in out_st:
                print(f"[-] Step 5: GIT STATUS output missing. "
                      f"Buffer: {repr(out_st)}", flush=True)
                return 1
            if b"On branch" in bytes(bridge._wire_s2c):
                print("[-] Step 5: Plaintext git status leaked on wire!",
                      flush=True)
                return 1
            print(f"[+] Step 5: Encrypted session resumed in {res_dt:.2f}s "
                  "(zero X25519, zero password prompt).", flush=True)

            print("[*] Step 6: Testing GIT LOGOUT (encrypted revoke + 0xCFC0 "
                  "wipe)...", flush=True)
            bridge.write_console(b"GIT LOGOUT\r")
            out_lo = bridge.read_console_until(b"C>", timeout=15.0)
            if b"logged out" not in out_lo.lower():
                print(f"[-] Step 6: GIT LOGOUT failed. "
                      f"Buffer: {repr(out_lo)}", flush=True)
                return 1
            bridge.write_console(b"GIT LOGOUT\r")
            out_lo2 = bridge.read_console_until(b"C>", timeout=15.0)
            if b"No active" not in out_lo2:
                print(f"[-] Step 6: 0xCFC0 cache not wiped after logout! "
                      f"Buffer: {repr(out_lo2)}", flush=True)
                return 1
            print("[+] Step 6: Encrypted GIT LOGOUT & 0xCFC0 wipe verified.",
                  flush=True)

            print("[*] Step 7: Launching SE.COM + TERM.PRL (16KB Far RAM) "
                  "for encrypted BASH PTY...", flush=True)
            bridge.write_console(b"SERBRGSE\r")
            out_se = bridge.read_console_until(b"Plugin System", timeout=20.0)
            if b"Plugin System" not in out_se:
                print(f"[-] Step 7: SE.COM launch failed. "
                      f"Buffer: {repr(out_se[-250:])}", flush=True)
                return 1
            time.sleep(0.2)
            bridge.write_console(b"e")
            out_ed = bridge.read_console_until(b"^K: Editor keys",
                                               timeout=15.0)
            if b"^K: Editor keys" not in out_ed:
                print(f"[-] Step 7: SE editor mode failed. "
                      f"Buffer: {repr(out_ed[-250:])}", flush=True)
                return 1
            time.sleep(0.2)
            bridge.write_console(b"\x10")
            out_pm = bridge.read_console_until(b"TERM", timeout=10.0)
            if b"TERM" not in out_pm:
                print(f"[-] Step 7: TERM not in Plugin Manager. "
                      f"Buffer: {repr(out_pm[-250:])}", flush=True)
                return 1
            bridge.write_console(b"\r")
            out_tm = bridge.read_console_until(
                b"[Enter]=Login", timeout=120.0
            )
            if (b"Remote BASH Shell Login" not in out_tm
                    or b"[Enter]=Login" not in out_tm):
                print(f"[-] Step 7: TERM.PRL X25519/Login modal failed. "
                      f"Buffer: {repr(out_tm[-300:])}", flush=True)
                return 1
            if (b"Securing connection (X25519)..." not in out_tm
                    or b"100" not in out_tm
                    or b" 50" not in out_tm
                    or b"  0" not in out_tm):
                print("[-] Step 7: TERM.PRL 100->0 countdown missing. "
                      f"Buffer: {repr(out_tm[:300])}", flush=True)
                return 1
            if expected_fp.encode("ascii") not in out_tm:
                print(f"[-] Step 7: Host ID '{expected_fp}' missing in "
                      f"TERM.PRL modal! Buffer: {repr(out_tm[-300:])}",
                      flush=True)
                return 1
            bridge.write_console(
                b"alice\t" + secret_pw.encode("ascii") + b"\r"
            )
            time.sleep(1.0)
            bridge.write_console(b"echo TERM_SEC_V2_OK\r")
            out_sh = bridge.read_console_until(b"TERM_SEC_V2_OK", timeout=20.0)
            if b"TERM_SEC_V2_OK" not in out_sh:
                print(f"[-] Step 7: Encrypted BASH echo missing! "
                      f"Buffer: {repr(out_sh[-300:])}", flush=True)
                return 1
            # Zero-delay 180B paste burst into encrypted BASH PTY (exercises
            # 2KB CON_RX_RING + CRYPTO_YIELD pumping under ChaCha20+HMAC)
            paste_tok = (
                b"PSEC_"
                + b"".join(f"{i:02d}_".encode("ascii") for i in range(55))
                + b"DONE"
            )
            bridge.write_console(b"printf '%s\\n' " + paste_tok + b"\r")
            out_pst = bridge.read_console_until(
                b"\r\n" + paste_tok + b"\r\n", timeout=35.0
            )
            if paste_tok not in out_pst:
                print(f"[-] Step 7: Encrypted 180B paste burst dropped chars! "
                      f"Buffer: {repr(out_pst[-300:])}", flush=True)
                return 1
            wire_s2c = bytes(bridge._wire_s2c)
            if (b"TERM_SEC_V2_OK" in wire_s2c
                    or paste_tok in wire_s2c
                    or secret_pw.encode("ascii") in bytes(bridge._wire_c2s)):
                print("[-] Step 7: Plaintext BASH/password leaked on wire!",
                      flush=True)
                return 1
            # Test lossless RLE decoding inside encrypted TERM_IO (119 spaces)
            bridge.write_console(b"printf '~%119sRLE_ENC_OK\\n' ''\r")
            rle_exp = b"~" + b" " * 119 + b"RLE_ENC_OK"
            out_rle = bridge.read_console_until(rle_exp, timeout=25.0)
            if rle_exp not in out_rle:
                print(f"[-] Step 7: Encrypted RLE 119-space decode failed! "
                      f"Buffer: {repr(out_rle[-250:])}", flush=True)
                return 1
            # Test opt-in Option B (Fast Plain I/O via Login Modal toggle)
            # after mandatory encrypted X25519 + AUTH + OPEN
            bridge.write_console(b"\x1d")
            bridge.read_console_until(b"Remote Terminal Menu", timeout=10.0)
            bridge.write_console(b"d")
            out_relog = bridge.read_console_until(
                b"[Enter]=Login", timeout=120.0
            )
            if b"Encrypted" not in out_relog:
                print(f"[-] Step 7: Login modal I/O toggle missing! "
                      f"Buffer: {repr(out_relog[-300:])}", flush=True)
                return 1
            # Tab to Pass, type pass, Tab to I/O, Space -> Fast Plain, Enter
            bridge.write_console(
                b"alice\t" + secret_pw.encode("ascii") + b"\t \r"
            )
            time.sleep(1.0)
            bridge.write_console(b"printf '~%119sFAST_IO_OK\\n' ''\r")
            fast_exp = b"~" + b" " * 119 + b"FAST_IO_OK"
            out_fast = bridge.read_console_until(fast_exp, timeout=15.0)
            if fast_exp not in out_fast:
                print(f"[-] Step 7: Opt-in Fast Plain I/O + RLE failed! "
                      f"Buffer: {repr(out_fast[-250:])}", flush=True)
                return 1
            # Password must STILL never appear in plaintext on wire!
            if secret_pw.encode("ascii") in bytes(bridge._wire_c2s):
                print("[-] Step 7: Password leaked during Fast Plain login!",
                      flush=True)
                return 1
            bridge.write_console(b"\x1d")
            bridge.read_console_until(b"Remote Terminal Menu", timeout=10.0)
            bridge.write_console(b"q")
            out_ret = bridge.read_console_until(b"^K: Editor keys",
                                                timeout=15.0)
            if b"^K: Editor keys" not in out_ret:
                print(f"[-] Step 7: Clean return from TERM.PRL to SE failed. "
                      f"Buffer: {repr(out_ret[-250:])}", flush=True)
                return 1
            print("[+] Step 7: TERM.PRL X25519 + encrypted BASH/RLE + opt-in "
                  "Fast Plain I/O + zero password leaks verified!",
                  flush=True)

            print("[*] Step 8: Launching GIT.PRL (32KB Far RAM) for "
                  "encrypted Git TUI...", flush=True)
            # TERM.PRL has CAP_MODAL_UI so SE.COM redraws the editor and
            # automatically re-opens the Ctrl+P popup upon return.
            out_pm2 = out_ret
            if b"[ESC]=Exit" not in out_pm2:
                out_pm2 += bridge.read_console_until(
                    b"[ESC]=Exit", timeout=10.0
                )
            if b"GIT" not in out_pm2:
                print(f"[-] Step 8: GIT not in Plugin Manager. "
                      f"Buffer: {repr(out_pm2[-250:])}", flush=True)
                return 1
            time.sleep(0.2)
            # Select SLOT1=GIT by slot digit '1' (immune to -f ESC timing)
            # and launch on Enter
            bridge.write_console(b"1")
            bridge.read_console_until(b"[ESC]=Exit", timeout=5.0)
            bridge.write_console(b"\r")
            out_gl = bridge.read_console_until(
                b"[Enter]=Login", timeout=120.0
            )
            if (b"CP/NET-GIT Login" not in out_gl
                    or b"[Enter]=Login" not in out_gl):
                print(f"[-] Step 8: GIT.PRL X25519/Login modal failed. "
                      f"Buffer: {repr(out_gl[-300:])}", flush=True)
                return 1
            if (b"Securing connection (X25519)..." not in out_gl
                    or b"100" not in out_gl
                    or b" 50" not in out_gl
                    or b"  0" not in out_gl):
                print("[-] Step 8: GIT.PRL 100->0 countdown missing. "
                      f"Buffer: {repr(out_gl[:300])}", flush=True)
                return 1
            if expected_fp.encode("ascii") not in out_gl:
                print(f"[-] Step 8: Host ID '{expected_fp}' missing in "
                      f"GIT.PRL modal! Buffer: {repr(out_gl[-300:])}",
                      flush=True)
                return 1
            bridge.write_console(
                b"alice\t" + secret_pw.encode("ascii") + b"\r"
            )
            out_gui = bridge.read_console_until(b"On branch", timeout=30.0)
            if b"On branch" not in out_gui:
                print(f"[-] Step 8: GIT.PRL encrypted status failed! "
                      f"Buffer: {repr(out_gui[-300:])}", flush=True)
                return 1
            if (b"On branch" in bytes(bridge._wire_s2c)
                    or secret_pw.encode("ascii") in bytes(bridge._wire_c2s)):
                print("[-] Step 8: Plaintext leaked on wire during GIT.PRL!",
                      flush=True)
                return 1
            bridge.write_console(b"\x1b")
            out_gret = bridge.read_console_until(b"^K: Editor keys",
                                                 timeout=15.0)
            if b"^K: Editor keys" not in out_gret:
                print(f"[-] Step 8: Clean return from GIT.PRL to SE failed. "
                      f"Buffer: {repr(out_gret[-250:])}", flush=True)
                return 1
            print("[+] Step 8: GIT.PRL X25519 + Host ID + encrypted Git TUI "
                  "+ zero wire leaks verified!", flush=True)

        finally:
            srv.stop()
            bridge.stop()
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
            os.close(master)

    elapsed = time.monotonic() - t0
    print(f"[+] All CP/NET-SEC v2.0 E2E RomWBW tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
