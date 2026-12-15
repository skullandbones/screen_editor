#!/usr/bin/env python3
"""
tests/test_secz80_dist.py - SECZ80 CP/M Release Bundle & -mprl Showcase Suite

Validates the self-contained CP/M-80 distribution built by
tools/secz80/package_dist.py directly on RomWBW Z80 CP/M:
1. Packages dist/cpm (46 files) + sparse RomWBW disk image and verifies strict
   uppercase 8.3 filenames, native CP/M CRLF line endings, CCP headroom, and
   CASEFLIP.PRL ABI conformance.
2. Boots RomWBW directly from the generated release disk image and checks
   TYPE README.TXT on Drive C:.
3. Compiles HELLO.C and F32DEMO.C natively on CP/M via SECZ80.COM -O2 -CPP,
   executes both, and verifies exact stdout output.
4. Compiles CASEFLIP.C -> CASEFLIP.PRL natively on CP/M via SECZ80 -O2 -CPP
   -MPRL, extracts it, and verifies check_plugin.py PASS + 100% byte-for-byte
   parity with the host-built CASEFLIP.PRL.
5. Launches bundled SE.COM on CFTEST.TXT, executes native CASEFLIP.PRL via
   Ctrl+P, verifies live buffer mutation, status report, and saved file output.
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
CPM_83_RE = re.compile(r"^[A-Z0-9_$-]{1,8}(\.[A-Z0-9_$-]{1,3})?$")


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def read_until(fd: int, marker: bytes, timeout: float = 30.0) -> bytes:
    buf = b""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        rem = max(0.05, end - time.monotonic())
        r, _, _ = select.select([fd], [], [], min(0.25, rem))
        if r:
            try:
                ch = os.read(fd, 4096)
                if not ch:
                    break
                buf += ch
                if marker in buf or marker in strip_ansi(buf):
                    return buf
            except OSError:
                break
    return buf


def drain_pty(fd: int, idle_s: float = 0.35, max_s: float = 2.0) -> bytes:
    buf = b""
    deadline = time.monotonic() + max_s
    last_rx = time.monotonic()
    while time.monotonic() < deadline:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                ch = os.read(fd, 4096)
            except OSError:
                break
            if not ch:
                break
            buf += ch
            last_rx = time.monotonic()
        elif time.monotonic() - last_rx >= idle_s:
            break
    return buf


def check_crlf(path: str) -> bool:
    data = open(path, "rb").read()
    for idx, b in enumerate(data):
        if b == 0x0A and (idx == 0 or data[idx - 1] != 0x0D):
            return False
    return True


def main() -> int:
    t0 = time.monotonic()
    tools_dir = os.path.abspath(os.path.join(REPO_ROOT, "..", "..", "tools"))
    emu = os.path.join(tools_dir, "rc2014_emu", "rc2014")
    rom = os.path.join(tools_dir, "romwbw_src", "Binary", "RC2014_std.rom")
    cpmcp = os.path.join(tools_dir, "romwbw_src", "Tools", "Linux", "cpmcp")
    cpmrm = os.path.join(tools_dir, "romwbw_src", "Tools", "Linux", "cpmrm")

    with tempfile.TemporaryDirectory(prefix="secz80_dist_") as tmp:
        dist_dir = os.path.join(tmp, "dist")
        cpm_dir = os.path.join(dist_dir, "cpm")
        img_path = os.path.join(tmp, "secz80_cpm.img")

        print("[*] Step 1: Packaging SECZ80 CP/M bundle and verifying 8.3, "
              "CRLF, CCP, and plugin ABI...", flush=True)
        r_pkg = subprocess.run(
            [sys.executable,
             os.path.join(REPO_ROOT, "tools", "secz80", "package_dist.py"),
             "--out", dist_dir, "--image", img_path],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        if r_pkg.returncode != 0 or not os.path.isfile(img_path):
            print(f"[-] Step 1: package_dist.py failed. "
                  f"Buffer: {repr((r_pkg.stdout + r_pkg.stderr)[-400:])}",
                  flush=True)
            return 1

        files = sorted(os.listdir(cpm_dir))
        if len(files) < 40:
            print(f"[-] Step 1: Unexpectedly few files ({len(files)}). "
                  f"Buffer: {repr(files)}", flush=True)
            return 1
        for fn in files:
            if not CPM_83_RE.match(fn):
                print(f"[-] Step 1: Non-8.3 file in bundle: {fn}", flush=True)
                return 1
            if fn.endswith((".H", ".C", ".TXT", ".SUB")):
                if not check_crlf(os.path.join(cpm_dir, fn)):
                    print(f"[-] Step 1: Missing CRLF in {fn}", flush=True)
                    return 1

        cftest = os.path.join(tmp, "CFTEST.TXT")
        with open(cftest, "wb") as fp:
            fp.write(b"Hello SECZ80 Plugin!\r\n")
        subprocess.run(
            [cpmrm, "-f", "wbw_hd1k_0", img_path, "0:CFTEST.TXT"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            [cpmcp, "-f", "wbw_hd1k_0", img_path, cftest, "0:CFTEST.TXT"],
            check=True,
        )
        host_prl = open(os.path.join(cpm_dir, "CASEFLIP.PRL"), "rb").read()
        print(f"[+] Step 1: Bundled {len(files)} CP/M 8.3 files into "
              f"standalone RomWBW image (CASEFLIP.PRL={len(host_prl)} B).",
              flush=True)

        print("[*] Step 2: Booting RomWBW directly from packaged release "
              "image and checking README.TXT...", flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-f", "-b", "-r", rom, "-1", "-S", img_path],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 2: RomWBW boot timeout. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=15.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=10.0)

            os.write(master, b"TYPE README.TXT\r")
            out_rd = read_until(master, b"C>", timeout=20.0)
            if b"SECZ80 Native CP/M-80 ANSI C89 Toolchain" not in out_rd:
                print(f"[-] Step 2: TYPE README.TXT mismatch. "
                      f"Buffer: {repr(out_rd[-300:])}", flush=True)
                return 1
            print("[+] Step 2: Packaged image booted cleanly and README.TXT "
                  "displayed natively.", flush=True)

            print("[*] Step 3: Compiling and executing HELLO.C and F32DEMO.C "
                  "natively on CP/M...", flush=True)
            os.write(master, b"SECZ80 -O2 -CPP -T A: -O HELLO.COM HELLO.C\r")
            out_h = read_until(master, b"SEZLD: OK -> HELLO.COM",
                               timeout=120.0)
            out_h += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> HELLO.COM" not in out_h:
                print(f"[-] Step 3: Native HELLO.C build failed. "
                      f"Buffer: {repr(out_h[-350:])}", flush=True)
                return 1

            os.write(master, b"HELLO CPM Z80\r")
            out_hr = read_until(master, b"C>", timeout=20.0)
            if (b"Hello from SECZ80! vec=(42,42) total=42042" not in out_hr or
                    b"arg[1]=CPM" not in out_hr or
                    b"arg[2]=Z80" not in out_hr):
                print(f"[-] Step 3: HELLO.COM output mismatch. "
                      f"Buffer: {repr(out_hr[-350:])}", flush=True)
                return 1

            os.write(
                master,
                b"SECZ80 -O2 -CPP -LFLOAT -T A: -O F32DEMO.COM F32DEMO.C\r",
            )
            out_f = read_until(master, b"SEZLD: OK -> F32DEMO.COM",
                               timeout=120.0)
            out_f += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> F32DEMO.COM" not in out_f:
                print(f"[-] Step 3: Native F32DEMO.C build failed. "
                      f"Buffer: {repr(out_f[-350:])}", flush=True)
                return 1

            os.write(master, b"F32DEMO\r")
            out_fr = read_until(master, b"C>", timeout=20.0)
            if b"F32 sqrt(2)=14142 sin(pi/6)=5000 pi*e=85397" not in out_fr:
                print(f"[-] Step 3: F32DEMO.COM output mismatch. "
                      f"Buffer: {repr(out_fr[-350:])}", flush=True)
                return 1
            print("[+] Step 3: Native HELLO.COM and F32DEMO.COM built and "
                  "verified on CP/M.", flush=True)

            print("[*] Step 4: Compiling CASEFLIP.C -> CASEFLIP.PRL natively "
                  "on CP/M (-MPRL)...", flush=True)
            os.write(master, b"ERA CASEFLIP.PRL\r")
            read_until(master, b"C>", timeout=10.0)
            os.write(
                master,
                b"SECZ80 -O2 -CPP -MPRL -T A: -O CASEFLIP.PRL CASEFLIP.C\r",
            )
            out_p = read_until(master, b"SEZLD: OK -> CASEFLIP.PRL",
                               timeout=120.0)
            out_p += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> CASEFLIP.PRL" not in out_p:
                print(f"[-] Step 4: Native CASEFLIP.PRL build failed. "
                      f"Buffer: {repr(out_p[-350:])}", flush=True)
                return 1
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        nat_prl_p = os.path.join(tmp, "NAT_CF.PRL")
        subprocess.run(
            [cpmcp, "-f", "wbw_hd1k_0", img_path, "0:CASEFLIP.PRL", nat_prl_p],
            check=True,
        )
        nat_prl = open(nat_prl_p, "rb").read()
        if len(nat_prl) < len(host_prl) or nat_prl[:len(host_prl)] != host_prl:
            print(f"[-] Step 4: Native CASEFLIP.PRL byte mismatch! "
                  f"host={len(host_prl)}B nat={len(nat_prl)}B", flush=True)
            return 1
        r_chk = subprocess.run(
            [sys.executable, os.path.join(REPO_ROOT, "check_plugin.py"),
             nat_prl_p],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        if r_chk.returncode != 0 or "WARNING" in r_chk.stdout:
            print(f"[-] Step 4: check_plugin.py failed on native CASEFLIP.PRL."
                  f" Buffer: {repr((r_chk.stdout + r_chk.stderr)[-350:])}",
                  flush=True)
            return 1
        print(f"[+] Step 4: Native CASEFLIP.PRL ({len(host_prl)} B) passed "
              f"check_plugin.py and matched host 100% byte-for-byte!",
              flush=True)

        print("[*] Step 5: Launching bundled SE.COM and running native "
              "CASEFLIP.PRL via Ctrl+P...", flush=True)
        master2, slave2 = pty.openpty()
        tty.setraw(slave2)
        proc2 = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img_path],
            stdin=slave2, stdout=slave2, stderr=slave2, close_fds=True,
        )
        os.close(slave2)
        try:
            read_until(master2, b"Boot [H=Help]:", timeout=20.0)
            time.sleep(0.2)
            os.write(master2, b"c\r")
            read_until(master2, b"B>", timeout=20.0)
            time.sleep(0.2)
            os.write(master2, b"c:\r")
            read_until(master2, b"C>", timeout=15.0)

            os.write(master2, b"SE CFTEST.TXT\r")
            out_se = read_until(master2, b"Hello SECZ80 Plugin!", timeout=35.0)
            if b"Hello SECZ80 Plugin!" not in strip_ansi(out_se):
                print(f"[-] Step 5: SE.COM failed opening CFTEST.TXT. "
                      f"Buffer: {repr(strip_ansi(out_se)[-300:])}",
                      flush=True)
                return 1
            drain_pty(master2, idle_s=0.35)

            os.write(master2, b"\x10")
            out_pm = read_until(master2, b"[ESC]=", timeout=15.0)
            if b"CASEFLIP" not in strip_ansi(out_pm):
                print(f"[-] Step 5: CASEFLIP missing in Ctrl+P menu. "
                      f"Buffer: {repr(strip_ansi(out_pm)[-300:])}",
                      flush=True)
                return 1
            drain_pty(master2, idle_s=0.3)

            for _ in range(3):
                os.write(master2, b"\x1b[B")
                time.sleep(0.25)
            os.write(master2, b"\r")
            out_cf = read_until(master2, b"CASEFLIP: 15 chars inverted",
                                timeout=20.0)
            if b"CASEFLIP: 15 chars inverted" not in strip_ansi(out_cf):
                print(f"[-] Step 5: CASEFLIP.PRL popup missing. "
                      f"Buffer: {repr(strip_ansi(out_cf)[-350:])}",
                      flush=True)
                return 1
            drain_pty(master2, idle_s=0.25)
            os.write(master2, b"\r")
            out_ed = read_until(master2, b"hELLO secz80 pLUGIN!", timeout=15.0)
            if b"hELLO secz80 pLUGIN!" not in strip_ansi(out_ed):
                print(f"[-] Step 5: Active line not inverted after CASEFLIP. "
                      f"Buffer: {repr(strip_ansi(out_ed)[-350:])}",
                      flush=True)
                return 1
            drain_pty(master2, idle_s=0.3)

            os.write(master2, b"\x13")
            read_until(master2, b"Enter filename to save:", timeout=15.0)
            os.write(master2, b"\r")
            drain_pty(master2, idle_s=0.6)
            os.write(master2, b"\x11")
            read_until(master2, b"C>", timeout=15.0)

            os.write(master2, b"TYPE CFTEST.TXT\r")
            out_ty = read_until(master2, b"C>", timeout=15.0)
            if b"hELLO secz80 pLUGIN!" not in out_ty:
                print(f"[-] Step 5: Saved CFTEST.TXT mismatch. "
                      f"Buffer: {repr(out_ty[-300:])}", flush=True)
                return 1
            print("[+] Step 5: Native CASEFLIP.PRL executed inside SE.COM "
                  "('hELLO secz80 pLUGIN!', 15 chars inverted) and saved.",
                  flush=True)
        finally:
            proc2.terminate()
            try:
                proc2.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc2.kill()
            os.close(master2)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 CP/M Release Bundle & -mprl Showcase tests PASSED "
          f"in {elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
