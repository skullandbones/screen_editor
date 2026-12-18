#!/usr/bin/env python3
"""Mandatory pre-merge sanity test suite for GIT.COM (CP/M-80 Z80).

Verifies before any merge request:
  1. Fresh GIT.COM assembly, LOCAL_STACK <= 0xCFC0 (protecting the 0xCFC0
     volatile session cache and 0xD000 CP/M CCP), and zero BSS overlap.
  2. Clean boot on RomWBW CP/M 2.2 emulator: GIT VER and GIT ENCRYPT.
  3. Interactive REPL (GIT -I): banner, prompt, in-REPL 'ver', clean exit.
  4. CLI guards: Option A protected-file rejection (GIT ADD GIT.COM).
  5. Full CP/NET-GIT host protocol suite (tests/test_cpnet_git_proto.py).
"""

import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _resolve_workspace_root() -> str:
    ws = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    if os.path.isdir(os.path.join(ws, "tools", "rc2014_emu")):
        return ws
    alt = os.path.abspath(os.path.join(REPO_ROOT, "..", "screen_editor"))
    if os.path.isdir(os.path.join(alt, "tools", "rc2014_emu")):
        return alt
    return REPO_ROOT


def _read_until(fd: int, needle: bytes, timeout: float = 15.0) -> bytes:
    buf = bytearray()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        rem = max(0.05, end - time.monotonic())
        r, _, _ = select.select([fd], [], [], min(rem, 0.2))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf.extend(chunk)
            if needle in buf:
                break
    return bytes(buf)


def _drain(fd: int, idle_s: float = 0.2) -> None:
    end = time.monotonic() + idle_s
    while time.monotonic() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if not r:
            break
        try:
            os.read(fd, 4096)
        except OSError:
            break


def _parse_map_symbols(map_path: str) -> dict[str, int]:
    syms: dict[str, int] = {}
    pat = re.compile(r"^([A-Z0-9_]+)\s*=\s*\$([0-9A-Fa-f]+)\b")
    with open(map_path, "r", encoding="ascii", errors="ignore") as fp:
        for line in fp:
            m = pat.match(line.strip())
            if m:
                syms[m.group(1)] = int(m.group(2), 16)
    return syms


def run_tests() -> bool:
    t0 = time.monotonic()
    ws = _resolve_workspace_root()
    z80asm = os.path.join(ws, "tools", "z88dk", "bin", "z88dk-z80asm")
    emu_bin = os.path.join(ws, "tools", "rc2014_emu", "rc2014")
    rom_bin = os.path.join(
        ws, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    golden_img = os.path.join(
        ws, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
    )
    cpmcp_bin = os.path.join(
        ws, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    git_asm = os.path.join(REPO_ROOT, "tools", "git_cpm", "git.asm")

    # ------------------------------------------------------------------
    # Step 1: Assemble GIT.COM with map & enforce LOCAL_STACK <= 0xCFC0
    # ------------------------------------------------------------------
    print("[*] Step 1: Assembling GIT.COM and auditing 0xCFC0 stack/CCP "
          "headroom...", flush=True)
    with tempfile.TemporaryDirectory(prefix="git_sanity_") as tmp:
        out_com = os.path.join(tmp, "GIT.COM")
        out_map = os.path.join(tmp, "GIT.map")
        ver_res = subprocess.run(
            [sys.executable,
             os.path.join(REPO_ROOT, "tools", "git_cpm",
                          "gen_git_version.py")],
            cwd=REPO_ROOT, capture_output=True, text=True, check=False,
        )
        if ver_res.returncode != 0:
            print(f"[-] Step 1: gen_git_version.py failed: "
                  f"{ver_res.stderr!r}", flush=True)
            return False
        asm_res = subprocess.run(
            [z80asm, "-b", "-m", f"-o={out_com}", git_asm],
            cwd=REPO_ROOT, capture_output=True, text=True, check=False,
        )
        if asm_res.returncode != 0 or not os.path.isfile(out_map):
            print(f"[-] Step 1: z80asm failed: {asm_res.stderr!r}",
                  flush=True)
            return False
        syms = _parse_map_symbols(out_map)
        lstack = syms.get("LOCAL_STACK", 0xFFFF)
        bulk = syms.get("BULK_BUF", 0)
        cbss = syms.get("CRYPTO_BSS", 0)
        csize = syms.get("CRYPTO_BSS_SIZE", 0)
        if lstack > 0xCFC0:
            print(f"[-] Step 1: LOCAL_STACK 0x{lstack:04X} exceeds 0xCFC0 "
                  f"(session cache / CCP collision)!", flush=True)
            return False
        if not (bulk + 2048 <= cbss or bulk >= cbss + csize):
            print(f"[-] Step 1: BULK_BUF 0x{bulk:04X} overlaps CRYPTO_BSS "
                  f"0x{cbss:04X}+0x{csize:04X}!", flush=True)
            return False
        ccp_res = subprocess.run(
            [sys.executable, os.path.join(REPO_ROOT, "check_ccp.py"),
             "--ccp-base", "0xCFC0", "--map", out_map, out_com],
            cwd=REPO_ROOT, capture_output=True, text=True, check=False,
        )
        if ccp_res.returncode != 0:
            print(f"[-] Step 1: check_ccp.py failed:\n{ccp_res.stdout}",
                  flush=True)
            return False
        margin = 0xCFC0 - lstack
        print(f"[+] Step 1: GIT.COM assembled cleanly (LOCAL_STACK="
              f"0x{lstack:04X}, +{margin} B below 0xCFC0).", flush=True)

        # --------------------------------------------------------------
        # Step 2: Boot RomWBW CP/M 2.2 emulator & run GIT VER / ENCRYPT
        # --------------------------------------------------------------
        print("[*] Step 2: Booting RomWBW CP/M 2.2 & verifying GIT VER / "
              "GIT ENCRYPT...", flush=True)
        img = os.path.join(tmp, "hd1k_sanity.img")
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img], check=True
        )
        os.chmod(img, 0o644)
        subprocess.run(
            [cpmcp_bin, "-f", "wbw_hd1k_0", img, out_com, "0:GIT.COM"],
            check=True,
        )

        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu_bin, "-b", "-r", rom_bin, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            out_b = _read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out_b:
                print(f"[-] Step 2: RomWBW boot prompt missing. "
                      f"Buffer: {out_b[-200:]!r}", flush=True)
                return False
            time.sleep(0.2)
            os.write(master, b"c\r")
            out_cpm = _read_until(master, b"B>", timeout=20.0)
            if b"B>" not in out_cpm:
                print(f"[-] Step 2: CP/M B> prompt missing. "
                      f"Buffer: {out_cpm[-200:]!r}", flush=True)
                return False
            time.sleep(0.1)
            os.write(master, b"C:\r")
            out_c = _read_until(master, b"C>", timeout=10.0)
            if b"C>" not in out_c:
                print(f"[-] Step 2: Drive C> prompt missing. "
                      f"Buffer: {out_c[-200:]!r}", flush=True)
                return False
            _drain(master)

            os.write(master, b"GIT VER\r")
            out_ver = _read_until(master, b"C>", timeout=20.0)
            if b"GIT.COM v1." not in out_ver or b"C>" not in out_ver:
                print(f"[-] Step 2: GIT VER failed. "
                      f"Buffer: {out_ver[-250:]!r}", flush=True)
                return False

            os.write(master, b"GIT ENCRYPT\r")
            out_enc = _read_until(master, b"C>", timeout=20.0)
            if b"data encryption:" not in out_enc or b"C>" not in out_enc:
                print(f"[-] Step 2: GIT ENCRYPT failed. "
                      f"Buffer: {out_enc[-250:]!r}", flush=True)
                return False
            print("[+] Step 2: GIT VER and GIT ENCRYPT returned cleanly to "
                  "C>.", flush=True)

            # ----------------------------------------------------------
            # Step 3: Interactive mode (GIT -I) enter, in-REPL ver, exit
            # ----------------------------------------------------------
            print("[*] Step 3: Testing GIT -I interactive REPL enter, "
                  "'ver', and exit...", flush=True)
            os.write(master, b"GIT -I\r")
            out_i = _read_until(master, b"git>", timeout=20.0)
            if (
                b"CP/NET-GIT interactive" not in out_i
                or b"git>" not in out_i
            ):
                print(f"[-] Step 3: GIT -I prompt did not appear (hang?). "
                      f"Buffer: {out_i[-250:]!r}", flush=True)
                return False

            os.write(master, b"ver\r")
            out_iv = _read_until(master, b"git>", timeout=10.0)
            if b"GIT.COM v1." not in out_iv or b"git>" not in out_iv:
                print(f"[-] Step 3: In-REPL 'ver' failed. "
                      f"Buffer: {out_iv[-250:]!r}", flush=True)
                return False

            os.write(master, b"\r")
            out_ix = _read_until(master, b"C>", timeout=10.0)
            if b"C>" not in out_ix:
                print(f"[-] Step 3: GIT -I did not exit cleanly to C>. "
                      f"Buffer: {out_ix[-250:]!r}", flush=True)
                return False
            print("[+] Step 3: GIT -I entered, ran 'ver', and exited "
                  "cleanly to C>.", flush=True)

            # ----------------------------------------------------------
            # Step 4: Option A CLI guard (GIT ADD GIT.COM)
            # ----------------------------------------------------------
            print("[*] Step 4: Verifying Option A guard (GIT ADD "
                  "GIT.COM)...", flush=True)
            os.write(master, b"GIT ADD GIT.COM\r")
            out_g = _read_until(master, b"C>", timeout=20.0)
            if b"Protected CP/M tool" not in out_g or b"C>" not in out_g:
                print(f"[-] Step 4: Option A guard failed. "
                      f"Buffer: {out_g[-250:]!r}", flush=True)
                return False
            print("[+] Step 4: Option A protected-file guard verified.",
                  flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

    # ------------------------------------------------------------------
    # Step 5: CP/NET-GIT host protocol suite (test_cpnet_git_proto.py)
    # ------------------------------------------------------------------
    print("[*] Step 5: Running CP/NET-GIT host protocol test suite...",
          flush=True)
    proto_res = subprocess.run(
        [sys.executable,
         os.path.join(REPO_ROOT, "tests", "test_cpnet_git_proto.py")],
        cwd=REPO_ROOT, capture_output=True, text=True, check=False,
    )
    if proto_res.returncode != 0:
        print(f"[-] Step 5: test_cpnet_git_proto.py failed:\n"
              f"{proto_res.stdout[-400:]}\n{proto_res.stderr[-200:]}",
              flush=True)
        return False
    print("[+] Step 5: CP/NET-GIT host protocol test suite PASSED.",
          flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All GIT.COM Sanity tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
