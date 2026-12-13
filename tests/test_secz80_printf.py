#!/usr/bin/env python3
"""SECZ80 printf Regression Test (Host Cross-Compile + Native RomWBW CP/M).

Validates Bug 2.1.47 fix:
  1. Verifies io_printf.OBJ is archived in LIBC.LIB.
  2. Compiles a comprehensive printf test suite with host gcc (ground truth),
     sezcc -O0, and sezcc -O1 covering %c, %s, NULL, %%, %d, %i, %u, %x, %X,
     %ld, %lu, %lx, %lX, width, '-', '0', mixed int/long/str args, and
     printf return value.
  3. Executes PRINTF0.COM and PRINTF1.COM on the RomWBW Z80 emulator and
     asserts 100% character-for-character parity with host gcc output.
  4. Performs a native CP/M build via SECZ80.COM on RomWBW (compiling a
     multi-printf HELLPF.C program to NATPF.COM) and verifies execution.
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

PRINTF_C = r'''#include <stdio.h>

int main(void)
{
    int n;
    long neg_min;
    unsigned long big_u;

    n = printf("Hello from SECZ80!\n");
    printf("ret=%d\n", n);
    printf("char=%c pct=%% str=%s null=%s\n", 'A', "world", (char *)0);
    printf("d=%d %d %d %i\n", 0, 42, -123, -32767 - 1);
    printf("u=%u %u\n", 0, 65535U);
    printf("hex=%x %X %04x %04X\n", 0, 0x1a2b, 0x2a, 0xBEEF);
    printf("w=[%5d][%-5d][%05d][%05d]\n", 7, 7, 7, -42);
    printf("sw=[%6s][%-6s]\n", "hi", "hi");
    neg_min = -2147483647L - 1L;
    big_u = 4000000000UL;
    printf("ld=%ld %ld %ld\n", 0L, 123456789L, neg_min);
    printf("lu=%lu lx=%lx %08lX\n", big_u, 0x00cafe42L, 0x00cafe42L);
    printf("mix=%s:%d:%ld:%04X:%c%%\n", "ok", -9, 100000L, 0x2A, 'Z');
    return 0;
}
'''

HELLPF_C = r'''#include <stdio.h>

int main(void)
{
    int i;
    printf("Native SECZ80 printf OK!\n");
    for (i = 1; i <= 3; i++) {
        printf("Line %d: hex=%02X\n", i, i * 16);
    }
    return 0;
}
'''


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
    lines = [ln for ln in txt.split("\n")]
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

    print("[*] Step 1: Verifying LIBC.LIB contains io_printf.OBJ...",
          flush=True)
    res_ar = subprocess.run([sezar, "t", libc_lib],
                            capture_output=True, text=True, check=True)
    if "IO_PRINTF.OBJ" not in res_ar.stdout.upper():
        print(f"[-] Step 1: io_printf.OBJ missing from LIBC.LIB. "
              f"Buffer: {repr(res_ar.stdout)}", flush=True)
        return 1
    print("[+] Step 1: io_printf.OBJ verified in LIBC.LIB.", flush=True)

    tmp = tempfile.mkdtemp(prefix="secz80_printf_")
    try:
        print("[*] Step 2: Building host gcc ground truth & PRINTF0/PRINTF1...",
              flush=True)
        src_p = os.path.join(tmp, "printf_test.c")
        with open(src_p, "w", encoding="ascii") as fp:
            fp.write(PRINTF_C)
        # Ground truth via gcc (with explicit 16/32-bit portable casts)
        gcc_src = os.path.join(tmp, "gcc_truth.c")
        gcc_body = (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "  int n = printf(\"Hello from SECZ80!\\n\");\n"
            "  printf(\"ret=%d\\n\", n);\n"
            "  printf(\"char=%c pct=%% str=%s null=(null)\\n\", "
            "'A', \"world\");\n"
            "  printf(\"d=%d %d %d %i\\n\", 0, 42, -123, -32768);\n"
            "  printf(\"u=%u %u\\n\", 0U, 65535U);\n"
            "  printf(\"hex=%x %X %04x %04X\\n\", 0, 0x1a2b, 0x2a, 0xBEEF);\n"
            "  printf(\"w=[%5d][%-5d][%05d][%05d]\\n\", 7, 7, 7, -42);\n"
            "  printf(\"sw=[%6s][%-6s]\\n\", \"hi\", \"hi\");\n"
            "  printf(\"ld=%ld %ld %ld\\n\", 0L, 123456789L, -2147483648L);\n"
            "  printf(\"lu=%lu lx=%lx %08lX\\n\", "
            "4000000000UL, 0x00cafe42UL, 0x00cafe42UL);\n"
            "  printf(\"mix=%s:%d:%ld:%04X:%c%%\\n\", "
            "\"ok\", -9, 100000L, 0x2A, 'Z');\n"
            "  return 0;\n"
            "}\n"
        )
        with open(gcc_src, "w", encoding="ascii") as fp:
            fp.write(gcc_body)
        gcc_bin = os.path.join(tmp, "gcc_truth")
        subprocess.run(["cc", "-O2", "-o", gcc_bin, gcc_src], check=True)
        exp_out = subprocess.run([gcc_bin], capture_output=True, text=True,
                                 check=True).stdout.rstrip("\n")

        pf0 = os.path.join(tmp, "PRINTF0.COM")
        pf1 = os.path.join(tmp, "PRINTF1.COM")
        subprocess.run([sezcc, "-O0", "-I", inc_dir, "-L", lib_dir,
                        "-o", pf0, src_p], check=True)
        subprocess.run([sezcc, "-O1", "-I", inc_dir, "-L", lib_dir,
                        "-o", pf1, src_p], check=True)
        print(f"[+] Step 2: Built PRINTF0 ({os.path.getsize(pf0)}B) and "
              f"PRINTF1 ({os.path.getsize(pf1)}B).", flush=True)

        print("[*] Step 3: Injecting binaries, toolchain & HELLPF.C onto "
              "workspace disk...", flush=True)
        hell_p = os.path.join(tmp, "HELLPF.C")
        with open(hell_p, "wb") as fp:
            fp.write(to_cpm_crlf(HELLPF_C))
        stdio_p = os.path.join(tmp, "STDIO.H")
        with open(os.path.join(inc_dir, "stdio.h"), "r") as fi:
            with open(stdio_p, "wb") as fo:
                fo.write(to_cpm_crlf(fi.read()))

        inject = [
            (pf0, "PRINTF0.COM"), (pf1, "PRINTF1.COM"),
            (hell_p, "HELLPF.C"), (stdio_p, "STDIO.H"),
            (crt0_obj, "CRT0.OBJ"), (libc_lib, "LIBC.LIB"),
        ]
        for tool in ("SECZ80.COM", "SEZP1.COM", "SEZCG.COM", "SEZOPT.COM",
                     "SEZAS.COM", "SEZLD.COM"):
            inject.append((os.path.join(REPO_ROOT, tool), tool))

        for stale in ("NATPF.COM", "HELLPF.OBJ"):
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

        print("[*] Step 4: Running PRINTF0, PRINTF1 & native SECZ80 build on "
              "RomWBW...", flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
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

            for cmd in ("PRINTF0", "PRINTF1"):
                os.write(master, f"{cmd}\r".encode("ascii"))
                raw = read_until(master, b"C>", 20.0)
                got = norm_lines(raw, cmd)
                if got != exp_out:
                    print(f"[-] Step 4: {cmd} mismatch!\n"
                          f"  Expected:\n{exp_out}\n"
                          f"  Got:\n{got}\n"
                          f"  Buffer: {repr(raw[-300:])}", flush=True)
                    return 1

            os.write(master, b"SECZ80 -O1 -T A: -O NATPF.COM HELLPF.C\r")
            out_nat = read_until(master, b"SEZLD: OK -> NATPF.COM", 240.0)
            out_nat += read_until(master, b"C>", 15.0)
            if b"SEZLD: OK -> NATPF.COM" not in out_nat:
                print(f"[-] Step 4: Native SECZ80 build failed. "
                      f"Buffer: {repr(out_nat[-400:])}", flush=True)
                return 1

            os.write(master, b"NATPF\r")
            raw_h = read_until(master, b"C>", 15.0)
            got_h = norm_lines(raw_h, "NATPF")
            exp_h = (
                "Native SECZ80 printf OK!\n"
                "Line 1: hex=10\n"
                "Line 2: hex=20\n"
                "Line 3: hex=30"
            )
            if got_h != exp_h:
                print(f"[-] Step 4: NATPF output mismatch!\n"
                      f"  Expected: {repr(exp_h)}\n"
                      f"  Got     : {repr(got_h)}\n"
                      f"  Buffer  : {repr(raw_h[-300:])}", flush=True)
                return 1
            print("[+] Step 4: PRINTF0, PRINTF1 (100% gcc parity) and native "
                  "NATPF.COM all PASSED!", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        elapsed = time.monotonic() - t0
        print(f"[+] All SECZ80 printf tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
