#!/usr/bin/env python3
"""RomWBW Z80 Emulator E2E Test for Sandboxed .COM Quick-Run inside SE.COM.

Verifies Option 2 (Z80DBG.PRL Quick-Run, Z80ASM.PRL [R]/[D] handoff, and
standalone RUNCOM.PRL launcher) on unmodified SE.COM:
  Step 1: Assemble ARGSHOW.COM fixture, inject SE.COM + plugins + sources onto
          workspace-local disks/hd1k_combo.img, boot RomWBW, open HELLO.ASM.
  Step 2: Run Z80ASM.PRL on HELLO.ASM -> press [R] Run on Build Report ->
          verify Z80DBG Quick-Run immediately runs HELLO.COM in full-screen
          Console View and displays the Quick-Run exit action bar.
  Step 3: Press [R] inside Quick-Run Console View to re-run HELLO.COM without
          rebuilding, press [D] to switch to Z80DBG Debug View, press [Q] to
          return cleanly to SE.COM Editor Mode.
  Step 4: Run HELLO.COM without building via Ctrl+P -> RUNCOM from Editor Mode,
          press [L] to load and run ARGSHOW.COM via Tier 1 browser, press [A]
          to pass args 'FOO 42' and verify 'ARGS: FOO 42', then [Q] to SE.COM.
  Step 5: Close to Splash Screen (Ctrl+W), launch Ctrl+P -> RUNCOM (no open
          file, no rebuild) -> pick HELLO.COM in Tier 1 browser -> verify
          Quick-Run output -> exit; also verify Z80ASM [D] Debug handoff.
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
ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")

HELLO_ASM = """\
\tORG\t0100H

START:
\tLD\tDE,MSG_OK
\tLD\tC,9
\tCALL\t0005H
\tRET

MSG_OK:\tDB\t"QRUN_HELLO_OK",13,10,"$"
"""

ARGSHOW_ASM = """\
\tORG\t0100H

START:
\tLD\tDE,MSG_PFX
\tLD\tC,9
\tCALL\t0005H
\tLD\tHL,0080H
\tLD\tB,(HL)
\tLD\tA,B
\tOR\tA
\tJR\tZ,DONE
\tINC\tHL
LP:
\tPUSH\tBC
\tPUSH\tHL
\tLD\tE,(HL)
\tLD\tC,2
\tCALL\t0005H
\tPOP\tHL
\tPOP\tBC
\tINC\tHL
\tDJNZ\tLP
DONE:
\tLD\tDE,MSG_NL
\tLD\tC,9
\tCALL\t0005H
\tRET

MSG_PFX:\tDB\t"ARGS:$"
MSG_NL:\t\tDB\t13,10,"$"
"""

QR_BADGE = b"[EXITED: R=Run A=Args L=Load D=Debug Q=Exit]"


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def resolve_tool(rel_parts):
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
    subprocess.run(
        [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    )
    subprocess.run(
        [cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"], check=True,
    )


def ensure_workspace_image():
    img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    if not os.path.isfile(img):
        os.makedirs(os.path.dirname(img), exist_ok=True)
        golden = resolve_tool(
            ["tools", "romwbw_src", "Binary", "hd1k_combo.img"]
        )
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)
    return img


def drain(fd, duration=0.25):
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


def read_until(fd, marker, timeout=20.0):
    out = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rem = max(0.02, min(0.2, deadline - time.monotonic()))
        r, _, _ = select.select([fd], [], [], rem)
        if not r:
            if marker in strip_ansi(out):
                break
            continue
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
        if marker in strip_ansi(out):
            time.sleep(0.15)
            out += drain(fd, 0.2)
            break
    return out


def type_slow(fd, data, delay=0.05):
    for byte in data:
        os.write(fd, bytes([byte]))
        time.sleep(delay)


def select_plugin_slot(master, down_presses):
    """Open Ctrl+P context popup and launch plugin at 0-based menu index."""
    os.write(master, b"\x10")
    out = read_until(master, b"RUNCOM", timeout=12.0)
    if b"RUNCOM" not in strip_ansi(out):
        return out, False
    for _ in range(down_presses):
        os.write(master, b"\x1b[B")
        time.sleep(0.15)
    drain(master, 0.15)
    os.write(master, b"\r")
    return out, True


def main() -> bool:
    t0 = time.monotonic()
    emu = resolve_tool(["tools", "rc2014_emu", "rc2014"])
    rom = resolve_tool(["tools", "romwbw_src", "Binary", "RC2014_std.rom"])
    cpmcp = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmcp"])
    cpmrm = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmrm"])
    z80asm = resolve_tool(["tools", "z88dk", "bin", "z88dk-z80asm"])
    img = ensure_workspace_image()

    print("[*] Step 1: Preparing fixtures, injecting plugins, and launching "
          "SE.COM on HELLO.ASM...", flush=True)
    with tempfile.TemporaryDirectory(prefix="z80dbg_qrun_") as tmp:
        hello_src = os.path.join(tmp, "HELLO.ASM")
        with open(hello_src, "wb") as fp:
            fp.write(HELLO_ASM.replace("\n", "\r\n").encode("ascii"))

        arg_src = os.path.join(tmp, "ARGSHOW.ASM")
        arg_com = os.path.join(tmp, "ARGSHOW.COM")
        with open(arg_src, "w", encoding="ascii") as fp:
            fp.write(ARGSHOW_ASM)
        res = subprocess.run(
            [z80asm, "-b", f"-o={arg_com}", arg_src],
            capture_output=True, text=True,
        )
        if res.returncode != 0:
            print(f"[-] Step 1: ARGSHOW.ASM assembly failed: {res.stderr}",
                  flush=True)
            return False

        cfg_path = os.path.join(tmp, "PLUGIN.CFG")
        cfg_raw = (
            b"SLOT0=Z80ASM.PRL,DYNAMIC\r\n"
            b"SLOT1=Z80DBG.PRL,DYNAMIC\r\n"
            b"SLOT2=RUNCOM.PRL,DYNAMIC\r\n"
            b"SLOT3=\r\nSLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
        )
        cfg_raw += b"\x1a" * (256 - len(cfg_raw))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_raw)

        for stale in ("HELLO.COM", "HELLO.SYM", "ARGSHOW.SYM"):
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=False,
            )
        for src, dst in [
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"), "Z80ASM.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL"), "Z80DBG.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "RUNCOM.PRL"), "RUNCOM.PRL"),
            (cfg_path, "PLUGIN.CFG"),
            (hello_src, "HELLO.ASM"),
            (arg_com, "ARGSHOW.COM"),
        ]:
            cpm_put(cpmrm, cpmcp, img, src, dst)

        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            read_until(master, b"Boot [H=Help]:", timeout=20.0)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=20.0)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain(master, 0.25)

            type_slow(master, b"SE HELLO.ASM\r")
            out_se = read_until(master, b"QRUN_HELLO_OK", timeout=25.0)
            out_se += drain(master, 0.4)
            if b"QRUN_HELLO_OK" not in strip_ansi(out_se):
                print(f"[-] Step 1: SE.COM failed loading HELLO.ASM. "
                      f"Buffer: {repr(strip_ansi(out_se)[-300:])}", flush=True)
                return False
            print("[+] Step 1: RomWBW booted and SE.COM opened HELLO.ASM.",
                  flush=True)

            # ---- Step 2: Z80ASM -> Build Report [R] Run -> Quick-Run ----
            print("[*] Step 2: Assembling HELLO.ASM via Z80ASM and pressing "
                  "[R] Run...", flush=True)
            out_p, ok_p = select_plugin_slot(master, 0)
            if not ok_p:
                print(f"[-] Step 2: Ctrl+P menu missing plugins. "
                      f"Buffer: {repr(strip_ansi(out_p)[-300:])}", flush=True)
                return False
            out_asm = read_until(master, b"Write .SYM", timeout=25.0)
            plain_asm = strip_ansi(out_asm)
            if (b"[R] Run" not in plain_asm
                    or b"[D] Debug" not in plain_asm
                    or b"HELLO.COM" not in plain_asm):
                print(f"[-] Step 2: Build Report missing [R]/[D]. "
                      f"Buffer: {repr(plain_asm[-350:])}", flush=True)
                return False

            os.write(master, b"r")
            out_qr = read_until(master, QR_BADGE, timeout=30.0)
            plain_qr = strip_ansi(out_qr)
            if b"QRUN_HELLO_OK" not in plain_qr or QR_BADGE not in plain_qr:
                print(f"[-] Step 2: Z80ASM [R] Quick-Run failed. "
                      f"Buffer: {repr(plain_qr[-350:])}", flush=True)
                return False
            print("[+] Step 2: Z80ASM [R] chained directly to Z80DBG "
                  "Quick-Run and verified HELLO.COM output.", flush=True)

            # ---- Step 3: [R] Re-run -> [D] Debug View -> [Q] Editor ----
            print("[*] Step 3: Pressing [R] to re-run, [D] for Debug View, "
                  "and [Q] to exit...", flush=True)
            os.write(master, b"r")
            out_rr = read_until(master, QR_BADGE, timeout=20.0)
            plain_rr = strip_ansi(out_rr)
            if b"QRUN_HELLO_OK" not in plain_rr or QR_BADGE not in plain_rr:
                print(f"[-] Step 3: Quick-Run [R] re-run failed. "
                      f"Buffer: {repr(plain_rr[-350:])}", flush=True)
                return False

            os.write(master, b"d")
            out_db = read_until(master, b"[EXITED]", timeout=15.0)
            plain_db = strip_ansi(out_db)
            if b"[EXITED]" not in plain_db or b"HELLO.COM" not in plain_db:
                print(f"[-] Step 3: [D] did not switch to Debug View. "
                      f"Buffer: {repr(plain_db[-350:])}", flush=True)
                return False

            os.write(master, b"q")
            out_ed = read_until(master, b"HELLO.ASM", timeout=15.0)
            if b"HELLO.ASM" not in strip_ansi(out_ed):
                print(f"[-] Step 3: [Q] did not return to SE.COM editor. "
                      f"Buffer: {repr(strip_ansi(out_ed)[-300:])}", flush=True)
                return False
            print("[+] Step 3: Quick-Run [R] re-run, [D] Debug transition, "
                  "and [Q] return verified.", flush=True)

            # ---- Step 4: RUNCOM without building -> [L] Load -> [A] Args ----
            print("[*] Step 4: Launching RUNCOM without building, [L] load "
                  "ARGSHOW.COM, and [A] args...", flush=True)
            out_p2, ok_p2 = select_plugin_slot(master, 2)
            if not ok_p2:
                print(f"[-] Step 4: Failed opening RUNCOM from Ctrl+P. "
                      f"Buffer: {repr(strip_ansi(out_p2)[-300:])}", flush=True)
                return False
            out_rc = read_until(master, QR_BADGE, timeout=30.0)
            plain_rc = strip_ansi(out_rc)
            if b"QRUN_HELLO_OK" not in plain_rc or QR_BADGE not in plain_rc:
                print(f"[-] Step 4: RUNCOM auto-run of HELLO.COM failed. "
                      f"Buffer: {repr(plain_rc[-350:])}", flush=True)
                return False

            # Press [L] -> Tier 1 browser -> type ARGSHOW.COM -> Enter -> runs
            os.write(master, b"l")
            out_br = read_until(master, b"Select .COM", timeout=15.0)
            if b"Select .COM" not in strip_ansi(out_br):
                print(f"[-] Step 4: [L] did not open Tier 1 .COM browser. "
                      f"Buffer: {repr(strip_ansi(out_br)[-300:])}", flush=True)
                return False
            type_slow(master, b"ARGSHOW.COM\r")
            out_a0 = read_until(master, QR_BADGE, timeout=25.0)
            plain_a0 = strip_ansi(out_a0)
            if b"ARGS:" not in plain_a0 or QR_BADGE not in plain_a0:
                print(f"[-] Step 4: [L] ARGSHOW.COM Quick-Run failed. "
                      f"Buffer: {repr(plain_a0[-350:])}", flush=True)
                return False

            # Press [A] -> enter 'FOO 42' -> Enter -> immediately re-runs
            os.write(master, b"a")
            out_am = read_until(master, b"CMDLINE ARGS", timeout=12.0)
            if b"CMDLINE ARGS" not in strip_ansi(out_am):
                print(f"[-] Step 4: [A] Args modal missing. "
                      f"Buffer: {repr(strip_ansi(out_am)[-300:])}", flush=True)
                return False
            type_slow(master, b"FOO 42\r")
            out_a1 = read_until(master, QR_BADGE, timeout=25.0)
            plain_a1 = strip_ansi(out_a1)
            if b"ARGS: FOO 42" not in plain_a1 or QR_BADGE not in plain_a1:
                print(f"[-] Step 4: [A] args 'FOO 42' not echoed. "
                      f"Buffer: {repr(plain_a1[-350:])}", flush=True)
                return False

            os.write(master, b"q")
            read_until(master, b"HELLO.ASM", timeout=15.0)
            print("[+] Step 4: RUNCOM no-build launch, [L] ARGSHOW.COM, and "
                  "[A] 'FOO 42' verified.", flush=True)

            # ---- Step 5: Splash RUNCOM browser + Z80ASM [D] Debug handoff ----
            print("[*] Step 5: Testing Z80ASM [D] Debug handoff and Splash "
                  "RUNCOM browser...", flush=True)
            select_plugin_slot(master, 0)
            read_until(master, b"Write .SYM", timeout=25.0)
            os.write(master, b"d")
            out_zd = read_until(master, b"[PAUSED]", timeout=25.0)
            plain_zd = strip_ansi(out_zd)
            if b"[PAUSED]" not in plain_zd or b"HELLO.COM" not in plain_zd:
                print(f"[-] Step 5: Z80ASM [D] Debug handoff failed. "
                      f"Buffer: {repr(plain_zd[-350:])}", flush=True)
                return False
            os.write(master, b"q")
            read_until(master, b"HELLO.ASM", timeout=15.0)

            # Close file to Splash Screen (Ctrl+W) -> RUNCOM -> browse HELLO
            os.write(master, b"\x17")
            read_until(master, b"for about", timeout=15.0)
            drain(master, 0.3)
            select_plugin_slot(master, 2)
            out_sb = read_until(master, b"Select .COM", timeout=20.0)
            if b"Select .COM" not in strip_ansi(out_sb):
                print(f"[-] Step 5: Splash RUNCOM did not open .COM browser. "
                      f"Buffer: {repr(strip_ansi(out_sb)[-300:])}", flush=True)
                return False
            type_slow(master, b"HELLO.COM\r")
            out_sr = read_until(master, QR_BADGE, timeout=25.0)
            plain_sr = strip_ansi(out_sr)
            if b"QRUN_HELLO_OK" not in plain_sr or QR_BADGE not in plain_sr:
                print(f"[-] Step 5: Splash RUNCOM HELLO.COM failed. "
                      f"Buffer: {repr(plain_sr[-350:])}", flush=True)
                return False
            os.write(master, b"q")
            out_sp_ret = read_until(master, b"for about", timeout=15.0)
            if b"for about" not in strip_ansi(out_sp_ret):
                print(f"[-] Step 5: Splash RUNCOM [Q] did not return to "
                      f"Splash Screen (Bug 2.1.126). "
                      f"Buffer: {repr(strip_ansi(out_sp_ret)[-300:])}",
                      flush=True)
                return False
            print("[+] Step 5: Z80ASM [D] Debug handoff and Splash RUNCOM "
                  "browser launch verified.", flush=True)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
            os.close(master)

    elapsed = time.monotonic() - t0
    print(f"[+] All Z80DBG Quick-Run & RUNCOM tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
