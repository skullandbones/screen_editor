#!/usr/bin/env python3
"""SECZ80 Write-Error & Disk-Full Regression Test (Host + RomWBW CP/M).

Validates Bug 2.1.49 fix:
  1. Host /dev/full verification: sezcpp, sezcc1, sezopt, sezas, sezld, and
     sezar all report explicit write errors and exit non-zero (never OK).
  2. Builds FILLDISK.COM (fills CP/M A: RAM drive to 0 KB free while leaving
     directory entries free so bdos(22) Make succeeds and bdos(34) Write fails)
     plus minimal TINY.C / TINY.ASM / TINY.OBJ inputs.
  3. On RomWBW Z80 CP/M with A: at 0 KB free, verifies SEZCC1, SEZOPT, SEZAS,
     SEZLD, and SEZCPP all report 'write error' (never 'OK').
  4. Frees 16 KB on A: (enough for A:$$$.SUB, too small for 28 KB C89TEST.S0)
     and runs SECZ80 -O1 -T A: -O ABORT.COM C89TEST.C, asserting SEZCC1 catches
     the mid-file BDOS 34 disk-full error and erases A:$$$.SUB so SEZOPT,
     SEZAS, and SEZLD do not execute.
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

TINY_C = "int main(void) { return 0; }\n"

FILLDISK_C = r'''#include <cpm.h>
#include <stdio.h>

static unsigned char g_fcb[36];
static unsigned char g_buf[128];

static void mk_fill_fcb(int idx)
{
    int i;
    for (i = 0; i < 36; i++) g_fcb[i] = 0;
    for (i = 1; i <= 11; i++) g_fcb[i] = ' ';
    g_fcb[0] = 1; /* Drive A: */
    g_fcb[1] = 'F'; g_fcb[2] = 'I'; g_fcb[3] = 'L'; g_fcb[4] = 'L';
    g_fcb[5] = (char)('0' + (idx / 10));
    g_fcb[6] = (char)('0' + (idx % 10));
    g_fcb[9] = 'B'; g_fcb[10] = 'I'; g_fcb[11] = 'N';
}

int main(void)
{
    int f, r, total = 0;
    for (r = 0; r < 128; r++) g_buf[r] = 0x55;
    for (f = 0; f < 30; f++) {
        mk_fill_fcb(f);
        bdos(19, (unsigned int)g_fcb);
        if ((bdos(22, (unsigned int)g_fcb) & 0xFF) == 0xFF) break;
        for (r = 0; r < 128; r++) {
            bdos(26, (unsigned int)g_buf);
            if ((bdos(21, (unsigned int)g_fcb) & 0xFF) != 0) {
                bdos(16, (unsigned int)g_fcb);
                printf("FILLDISK: full at %d recs\n", total);
                return 0;
            }
            total++;
        }
        bdos(16, (unsigned int)g_fcb);
    }
    printf("FILLDISK: wrote %d recs\n", total);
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

    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    crt0_obj = os.path.join(lib_dir, "CRT0.OBJ")
    libc_lib = os.path.join(lib_dir, "LIBC.LIB")
    c89_src = os.path.join(REPO_ROOT, "examples", "C89TEST.C")

    tmp = tempfile.mkdtemp(prefix="secz80_wrerr_")
    try:
        print("[*] Step 1: Testing host SECZ80 tools against /dev/full...",
              flush=True)
        tiny_c = os.path.join(tmp, "tiny.c")
        tiny_ir = os.path.join(tmp, "tiny.ir")
        tiny_asm = os.path.join(tmp, "tiny.asm")
        tiny_obj = os.path.join(tmp, "tiny.obj")
        with open(tiny_c, "w", encoding="ascii") as fp:
            fp.write(TINY_C)
        subprocess.run([os.path.join(REPO_ROOT, "sezp1"), "-c", tiny_c,
                        tiny_ir], check=True)
        subprocess.run([os.path.join(REPO_ROOT, "sezcg"), "-c", tiny_ir,
                        tiny_asm], check=True)
        subprocess.run([os.path.join(REPO_ROOT, "sezas"), tiny_asm, tiny_obj],
                       check=True)

        host_cases = [
            ("sezcpp", [os.path.join(REPO_ROOT, "sezcpp"), tiny_c,
                        "/dev/full"]),
            ("sezp1", [os.path.join(REPO_ROOT, "sezp1"), "-c", tiny_c,
                       "/dev/full"]),
            ("sezcg", [os.path.join(REPO_ROOT, "sezcg"), "-c", tiny_ir,
                       "/dev/full"]),
            ("sezcc1", [os.path.join(REPO_ROOT, "sezcc1"), "-C", tiny_c,
                        "/dev/full"]),
            ("sezopt", [os.path.join(REPO_ROOT, "sezopt"), tiny_asm,
                        "/dev/full"]),
            ("sezas", [os.path.join(REPO_ROOT, "sezas"), tiny_asm,
                       "/dev/full"]),
            ("sezld", [os.path.join(REPO_ROOT, "sezld"), "-o", "/dev/full",
                       crt0_obj, tiny_obj, libc_lib]),
            ("sezar", [os.path.join(REPO_ROOT, "sezar"), "r", "/dev/full",
                       tiny_obj]),
        ]
        for name, cmd in host_cases:
            res = subprocess.run(cmd, capture_output=True, text=True)
            comb = res.stdout + res.stderr
            if res.returncode == 0 or "write error" not in comb.lower():
                print(f"[-] Step 1: {name} did not fail with write error. "
                      f"rc={res.returncode} Buffer: {repr(comb)}", flush=True)
                return 1
            if ": OK ->" in comb:
                print(f"[-] Step 1: {name} falsely printed OK. "
                      f"Buffer: {repr(comb)}", flush=True)
                return 1
        print("[+] Step 1: All 8 host tools failed with write error on "
              "/dev/full.", flush=True)

        print("[*] Step 2: Building FILLDISK.COM & staging workspace disk...",
              flush=True)
        fill_c = os.path.join(tmp, "filldisk.c")
        fill_com = os.path.join(tmp, "FILLDISK.COM")
        with open(fill_c, "w", encoding="ascii") as fp:
            fp.write(FILLDISK_C)
        subprocess.run([os.path.join(REPO_ROOT, "sezcc"), "-O1",
                        "-I", inc_dir, "-L", lib_dir, "-o", fill_com, fill_c],
                       check=True)

        tiny_c_cpm = os.path.join(tmp, "TINY.C")
        tiny_a_cpm = os.path.join(tmp, "TINY.ASM")
        c89_cpm = os.path.join(tmp, "C89TEST.C")
        with open(tiny_c_cpm, "wb") as fp:
            fp.write(to_cpm_crlf(TINY_C))
        with open(tiny_asm, "r", encoding="ascii") as fi:
            with open(tiny_a_cpm, "wb") as fo:
                fo.write(to_cpm_crlf(fi.read()))
        with open(c89_src, "r", encoding="ascii") as fi:
            with open(c89_cpm, "wb") as fo:
                fo.write(to_cpm_crlf(fi.read()))

        inject = [
            (fill_com, "FILLDISK.COM"),
            (tiny_c_cpm, "TINY.C"),
            (tiny_ir, "TINY.IR"),
            (tiny_a_cpm, "TINY.ASM"),
            (tiny_obj, "TINY.OBJ"),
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
        for tool in ("SECZ80.COM", "SEZCPP.COM", "SEZP1.COM", "SEZCG.COM",
                     "SEZCC1.COM", "SEZOPT.COM", "SEZAS.COM", "SEZLD.COM"):
            inject.append((os.path.join(REPO_ROOT, tool), tool))

        for src, dst in inject:
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"],
                           check=True)
        print("[+] Step 2: Workspace disk image prepared.", flush=True)

        print("[*] Step 3: Testing CP/M BDOS 34 disk-full error detection "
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
                print(f"[-] Step 3: Boot timeout. Buffer: {repr(out[-250:])}",
                      flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", 15.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", 10.0)

            os.write(master, b"FILLDISK\r")
            out_f = read_until(master, b"C>", 30.0)
            if b"FILLDISK: full" not in out_f:
                print(f"[-] Step 3: FILLDISK did not fill A:. "
                      f"Buffer: {repr(out_f[-300:])}", flush=True)
                return 1

            cpm_cases = [
                ("SEZP1", "SEZP1 -C TINY.C A:OUT.IR"),
                ("SEZCG", "SEZCG -C TINY.IR A:OUT.S0"),
                ("SEZCC1", "SEZCC1 -C TINY.C A:OUT.S0"),
                ("SEZOPT", "SEZOPT TINY.ASM A:OUT.ASM"),
                ("SEZAS", "SEZAS TINY.ASM A:OUT.OBJ"),
                ("SEZLD", "SEZLD -O A:OUT.COM CRT0.OBJ TINY.OBJ LIBC.LIB"),
                ("SEZCPP", "SEZCPP TINY.C A:OUT.I"),
            ]
            for name, cmd in cpm_cases:
                os.write(master, f"{cmd}\r".encode("ascii"))
                raw = read_until(master, b"C>", 20.0)
                if b"write error" not in raw.lower() or b": OK ->" in raw:
                    print(f"[-] Step 3: {name} missed CP/M disk-full error. "
                          f"Buffer: {repr(raw[-300:])}", flush=True)
                    return 1
            print("[+] Step 3: SEZP1, SEZCG, SEZCC1, SEZOPT, SEZAS, SEZLD, "
                  "SEZCPP all caught BDOS 34 disk-full error.", flush=True)

            print("[*] Step 4: Testing mid-file disk-full A:$$$.SUB abort "
                  "during SECZ80 pipeline...", flush=True)
            os.write(master, b"ERA A:FILL00.BIN\r")
            read_until(master, b"C>", 10.0)

            os.write(master, b"SECZ80 -O1 -T A: -O ABORT.COM C89TEST.C\r")
            out_ab = read_until(master, b": write error", 60.0)
            out_ab += read_until(master, b"C>", 15.0)
            time.sleep(0.5)
            # Drain any unexpected subsequent submit command
            out_ab += read_until(master, b"SEZOPT A:C89TEST.S0", 2.0)

            if b": write error" not in out_ab:
                print(f"[-] Step 4: Pipeline did not report mid-file write "
                      f"error. Buffer: {repr(out_ab[-400:])}", flush=True)
                return 1
            # Check that SEZOPT was NOT executed after write error
            after_err = out_ab.split(b": write error", 1)[1]
            if b"SEZOPT" in after_err or b"SEZAS" in after_err:
                print(f"[-] Step 4: A:$$$.SUB was not aborted after write "
                      f"error. Buffer: {repr(after_err[-300:])}", flush=True)
                return 1
            print("[+] Step 4: Mid-file BDOS 34 write error caught and "
                  "A:$$$.SUB cleanly aborted!", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        elapsed = time.monotonic() - t0
        print(f"[+] All SECZ80 write-error tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
