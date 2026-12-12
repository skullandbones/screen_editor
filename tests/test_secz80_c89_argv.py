#!/usr/bin/env python3
"""SECZ80 C89 & argc/argv Validation Suite (Host gcc + RomWBW Z80 CP/M).

Validates Bug 2.1.48 fix and examples/C89TEST.C:
  1. Verifies rt_argv.OBJ is archived in LIBC.LIB (36 modules) and TINY.COM
     with int main(void) stays <= 180 B (demand-loaded dead-code stripping).
  2. Compiles examples/C89TEST.C with host cc -x c -std=c89 (ground truth)
     and cross-compiles C89T0.COM (-O0) and C89T1.COM (-O1) via sezcc.
  3. Injects C89T0.COM, C89T1.COM, TINY.COM, CRLF C89TEST.C, headers, and
     the native SECZ80 toolchain onto workspace-local disks/hd1k_combo.img.
  4. Executes TINY, C89T0 (0 args), C89T1 FOO BAR 123, and
     C89T1 "HELLO WORLD"   42 on RomWBW and verifies 100% parity with host cc.
  5. Compiles C89TEST.C natively on RomWBW CP/M via SECZ80 -O1 -T A: to
     NATC89.COM and verifies NATC89 ALPHA BETA achieves 9/9 PASSED.
"""

import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def to_cpm_crlf(text: str) -> bytes:
    return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


def read_until(fd, marker, timeout=20.0):
    buf = b""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        rem = end - time.monotonic()
        r, _, _ = select.select([fd], [], [], min(0.2, max(0.01, rem)))
        if r:
            try:
                c = os.read(fd, 4096)
            except OSError:
                break
            if not c:
                break
            buf += c
            if marker in buf:
                break
    return buf


def norm_lines(raw: bytes, cmd: str) -> str:
    txt = raw.decode("ascii", errors="replace").replace("\r\n", "\n")
    txt = txt.replace("\r", "\n")
    lines = txt.split("\n")
    out = []
    started = False
    for ln in lines:
        if not started:
            if cmd in ln:
                started = True
            continue
        if ln.strip() == "C>":
            break
        out.append(ln)
    while out and out[0] == "":
        out.pop(0)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def main() -> int:
    t0 = time.monotonic()
    ws = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    if not os.path.isdir(os.path.join(ws, "tools")):
        ws = os.path.abspath(os.path.join(REPO_ROOT, "..", "screen_editor"))

    emu = os.path.join(ws, "tools", "rc2014_emu", "rc2014")
    rom = os.path.join(ws, "tools", "romwbw_src", "Binary", "RC2014_std.rom")
    cpmcp = os.path.join(ws, "tools", "romwbw_src", "Tools", "Linux", "cpmcp")
    cpmrm = os.path.join(ws, "tools", "romwbw_src", "Tools", "Linux", "cpmrm")
    golden = os.path.join(ws, "tools", "romwbw_src", "Binary",
                          "hd1k_combo.img")
    img_dir = os.path.join(REPO_ROOT, "disks")
    os.makedirs(img_dir, exist_ok=True)
    img = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.exists(img):
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)
    if os.path.getsize(img) < 64 * 1024 * 1024:
        os.truncate(img, 64 * 1024 * 1024)

    sezcc = os.path.join(REPO_ROOT, "sezcc")
    sezar = os.path.join(REPO_ROOT, "sezar")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    libc_lib = os.path.join(lib_dir, "LIBC.LIB")
    crt0_obj = os.path.join(lib_dir, "CRT0.OBJ")
    c89_src = os.path.join(REPO_ROOT, "examples", "C89TEST.C")

    tmp = tempfile.mkdtemp(prefix="secz80_c89_argv_")
    try:
        print("[*] Step 1: Verifying rt_argv.OBJ in LIBC.LIB and TINY.COM "
              "dead-code stripping...", flush=True)
        res_ar = subprocess.run([sezar, "t", libc_lib],
                                capture_output=True, text=True, check=True)
        if "RT_ARGV.OBJ" not in res_ar.stdout.upper():
            print(f"[-] Step 1: rt_argv.OBJ missing from LIBC.LIB. "
                  f"Buffer: {repr(res_ar.stdout)}", flush=True)
            return 1
        tiny_src = os.path.join(tmp, "tiny.c")
        tiny_com = os.path.join(tmp, "TINY.COM")
        with open(tiny_src, "w", encoding="ascii") as fp:
            fp.write("int main(void) { return 0; }\n")
        subprocess.run([sezcc, "-O1", "-I", inc_dir, "-L", lib_dir,
                        "-o", tiny_com, tiny_src], check=True)
        tiny_sz = os.path.getsize(tiny_com)
        if tiny_sz > 180:
            print(f"[-] Step 1: TINY.COM exceeded 180B ({tiny_sz}B). "
                  f"Buffer: {repr(res_ar.stdout)}", flush=True)
            return 1
        print(f"[+] Step 1: rt_argv.OBJ in LIBC.LIB and TINY.COM={tiny_sz}B "
              f"(<=180B).", flush=True)

        print("[*] Step 2: Building host cc ground truth and C89T0/C89T1...",
              flush=True)
        host_bin = os.path.join(tmp, "c89test_host")
        subprocess.run(["cc", "-x", "c", "-std=c89", "-Wall", "-Wextra",
                        "-Werror", "-O2", "-o", host_bin, c89_src],
                       check=True)
        exp_0 = subprocess.run([host_bin], capture_output=True, text=True,
                               check=True).stdout.rstrip("\n")
        exp_3 = subprocess.run([host_bin, "FOO", "BAR", "123"],
                               capture_output=True, text=True,
                               check=True).stdout.rstrip("\n")
        exp_q = subprocess.run([host_bin, "HELLO WORLD", "42"],
                               capture_output=True, text=True,
                               check=True).stdout.rstrip("\n")
        exp_nat = subprocess.run([host_bin, "ALPHA", "BETA"],
                                 capture_output=True, text=True,
                                 check=True).stdout.rstrip("\n")

        local_c = os.path.join(tmp, "c89test.c")
        shutil.copyfile(c89_src, local_c)
        c89_0 = os.path.join(tmp, "C89T0.COM")
        c89_1 = os.path.join(tmp, "C89T1.COM")
        subprocess.run([sezcc, "-O0", "-I", inc_dir, "-L", lib_dir,
                        "-o", c89_0, local_c], check=True)
        subprocess.run([sezcc, "-O1", "-I", inc_dir, "-L", lib_dir,
                        "-o", c89_1, local_c], check=True)
        print(f"[+] Step 2: Built C89T0 ({os.path.getsize(c89_0)}B) and "
              f"C89T1 ({os.path.getsize(c89_1)}B).", flush=True)

        print("[*] Step 3: Injecting binaries, C89TEST.C, headers & toolchain "
              "onto workspace disk...", flush=True)
        c89_cpm = os.path.join(tmp, "C89TEST.C")
        with open(c89_src, "r", encoding="ascii") as fi:
            with open(c89_cpm, "wb") as fo:
                fo.write(to_cpm_crlf(fi.read()))

        inject = [
            (tiny_com, "TINY.COM"),
            (c89_0, "C89T0.COM"),
            (c89_1, "C89T1.COM"),
            (c89_cpm, "C89TEST.C"),
            (crt0_obj, "CRT0.OBJ"),
            (libc_lib, "LIBC.LIB"),
        ]
        for hdr in ("stdio.h", "string.h", "stdlib.h"):
            dst_h = os.path.join(tmp, hdr.upper())
            with open(os.path.join(inc_dir, hdr), "r", encoding="ascii") as fi:
                with open(dst_h, "wb") as fo:
                    fo.write(to_cpm_crlf(fi.read()))
            inject.append((dst_h, hdr.upper()))

        for tool in ("SECZ80.COM", "SEZP1.COM", "SEZCG.COM", "SEZOPT.COM",
                     "SEZAS.COM", "SEZLD.COM"):
            inject.append((os.path.join(REPO_ROOT, tool), tool))

        for stale in ("NATC89.COM", "C89TEST.OBJ"):
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        for src, dst in inject:
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"],
                           check=True)
        print("[+] Step 3: Disk image prepared.", flush=True)

        print("[*] Step 4: Executing TINY, C89T0, and C89T1 (args + quotes) "
              "on RomWBW...", flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-f", "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            out = read_until(master, b"Boot [H=Help]:", 20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 4: Boot timeout. Buffer: {repr(out[-250:])}",
                      flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", 15.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", 10.0)

            os.write(master, b"TINY\r")
            raw_t = read_until(master, b"C>", 10.0)
            if b"C>" not in raw_t:
                print(f"[-] Step 4: TINY did not return to C>. "
                      f"Buffer: {repr(raw_t[-200:])}", flush=True)
                return 1

            cases = [
                ("C89T0", exp_0),
                ("C89T1 FOO BAR 123", exp_3),
                ('C89T1 "HELLO WORLD"   42', exp_q),
            ]
            for cmd, expected in cases:
                os.write(master, f"{cmd}\r".encode("ascii"))
                raw = read_until(master, b"C>", 25.0)
                got = norm_lines(raw, cmd)
                if got != expected:
                    print(f"[-] Step 4: {cmd} mismatch!\n"
                          f"  Expected:\n{expected}\n"
                          f"  Got:\n{got}\n"
                          f"  Buffer: {repr(raw[-300:])}", flush=True)
                    return 1
            print("[+] Step 4: TINY, C89T0 (0 args), C89T1 (3 args), and "
                  "C89T1 (quoted args) 100% matched host cc!", flush=True)

            print("[*] Step 5: Compiling C89TEST.C natively on RomWBW via "
                  "SECZ80.COM...", flush=True)
            os.write(master, b"SECZ80 -O1 -T A: -O NATC89.COM C89TEST.C\r")
            out_nat = read_until(master, b"SEZLD: OK -> NATC89.COM", 180.0)
            out_nat += read_until(master, b"C>", 20.0)
            if b"SEZLD: OK -> NATC89.COM" not in out_nat:
                print(f"[-] Step 5: Native SECZ80 build failed. "
                      f"Buffer: {repr(out_nat[-400:])}", flush=True)
                return 1

            cmd_nat = "NATC89 ALPHA BETA"
            os.write(master, f"{cmd_nat}\r".encode("ascii"))
            raw_n = read_until(master, b"C>", 25.0)
            got_n = norm_lines(raw_n, cmd_nat)
            if got_n != exp_nat:
                print(f"[-] Step 5: NATC89 output mismatch!\n"
                      f"  Expected:\n{exp_nat}\n"
                      f"  Got:\n{got_n}\n"
                      f"  Buffer: {repr(raw_n[-300:])}", flush=True)
                return 1
            print("[+] Step 5: Native NATC89.COM built and passed 9/9 with "
                  "100% host cc parity!", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        elapsed = time.monotonic() - t0
        print(f"[+] All SECZ80 C89 & argc/argv tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
