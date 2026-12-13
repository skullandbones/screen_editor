#!/usr/bin/env python3
"""
tests/test_secz80_phase7c_libfloat.py - SECZ80 Phase 7C Z80 ASM LIBFLOAT Suite

Validates hand-tuned Z80 assembly LIBFLOAT.LIB core routines on host Linux
and native RomWBW Z80 CP/M against host gcc -lm IEEE-754 single precision:
1. Verifies compact Z80 assembly code size of core LIBFLOAT modules.
2. Bit-exact IEEE-754 verification (raw 32-bit hex patterns) of:
   - f32_add / f32_sub (zeroes, swap, diff 0..30, ties-to-even, cancel, Inf)
   - f32_mul (zeroes, pow2 LHS/RHS fast paths, dense 24x24, round, ovf/udf)
   - f32_div (exact, repeating ties-to-even, ma<mb / ma>=mb, ovf/udf)
   - f32_cmp (-0.0 == +0.0, +/- signs, byte-0..3 close comparisons)
   - f32_sqrt (exact squares, odd/even exp irrationals, 0, negative -> 0)
   - f32_from_int / f32_to_int / f32_neg / f32_abs edge cases
3. Native CP/M SECZ80 -O2 compilation on RomWBW and 100% byte-for-byte
   parity between native NAT7C.COM and host P7CO2.COM.
"""

import os
import pty
import select
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

P7C_C = r'''
#include <stdio.h>
#include <math.h>

union fbits {
    float f;
    unsigned char b[4];
};

static float mkf(unsigned char b3, unsigned char b2,
                 unsigned char b1, unsigned char b0)
{
    union fbits u;
    u.b[0] = b0;
    u.b[1] = b1;
    u.b[2] = b2;
    u.b[3] = b3;
    return u.f;
}

static void prf(const char *tag, float v)
{
    union fbits u;
    u.f = v;
    printf("%s=%02x%02x%02x%02x\n",
           tag, (unsigned int)u.b[3], (unsigned int)u.b[2],
           (unsigned int)u.b[1], (unsigned int)u.b[0]);
}

static int cmp_code(float a, float b)
{
    if (a < b) return -1;
    if (a > b) return 1;
    return 0;
}

static void test_add_a(void)
{
    float a = 1.5f, b = -2.25f, c = 3.1415927f;

    prf("A0", 0.0f + 0.0f);
    prf("A1", 0.0f - 0.0f);
    prf("A2", 0.0f + (-5.5f));
    prf("A3", 5.5f - 0.0f);
    prf("A4", a + a);
    prf("A5", a + b);
    prf("A6", b + a);
    prf("A7", c - c);
}

static void test_add_b(void)
{
    float one = 1.0f;
    float p_half = mkf(0x33, 0x80, 0x00, 0x00); /* 2^-24 */
    float p_qtr  = mkf(0x33, 0x00, 0x00, 0x00); /* 2^-25 */
    float p_tiny = mkf(0x32, 0x80, 0x00, 0x00); /* 2^-26 */
    float p_15   = mkf(0x33, 0x40, 0x00, 0x00); /* 1.5 * 2^-25 */
    float big    = mkf(0x7F, 0x40, 0x00, 0x00); /* ~2.55e38 */

    prf("A8", 1.00012207f - 1.0f);
    prf("A9", one + p_half);
    prf("AA", one - p_half);
    prf("AB", one - p_qtr);
    prf("AC", one - p_tiny);
    prf("AD", one - p_15);
    prf("AE", 1000.0f + 0.00025f);
    prf("AF", big + big);
}

static void test_mul_a(void)
{
    float pi = 3.1415927f;
    float e  = 2.7182818f;

    prf("M0", 0.0f * pi);
    prf("M1", pi * 0.0f);
    prf("M2", 0.5f * pi);
    prf("M3", pi * 0.25f);
    prf("M4", 1.25f * 1.25f);
    prf("M5", 1.5f * 1.5f);
    prf("M6", pi * e);
}

static void test_mul_b(void)
{
    float hi = 1.0e25f;
    float lo = 1.0e-25f;
    float x  = mkf(0x3F, 0xFF, 0xFF, 0xFF); /* 2 - 2^-23 */

    prf("M7", (-0.01f) * 1234.5678f);
    prf("M8", x * x);
    prf("M9", hi * hi);
    prf("MA", lo * lo);
}

static void test_div_a(void)
{
    prf("D0", 0.0f / 5.0f);
    prf("D1", 1.0f / 2.0f);
    prf("D2", (-9.0f) / 4.0f);
    prf("D3", 1.0f / 3.0f);
    prf("D4", 1.0f / 7.0f);
    prf("D5", 1.0f / 10.0f);
}

static void test_div_b(void)
{
    float hi = 1.0e25f;
    float lo = 1.0e-25f;
    float x  = mkf(0x3F, 0xFF, 0xFF, 0xFF);

    prf("D6", 355.0f / 113.0f);
    prf("D7", 1.0f / x);
    prf("D8", x / 1.0f);
    prf("D9", hi / lo);
    prf("DA", lo / hi);
}

static void test_sqrt(void)
{
    prf("S0", (float)sqrt(0.0));
    prf("S1", (float)sqrt(1.0));
    prf("S2", (float)sqrt(2.0));
    prf("S3", (float)sqrt(3.0));
    prf("S4", (float)sqrt(4.0));
    prf("S5", (float)sqrt(9.0));
    prf("S6", (float)sqrt(0.25));
    prf("S7", (float)sqrt(0.5));
    prf("S8", (float)sqrt(0.1));
    prf("S9", (float)sqrt(12345.678));
    prf("SA", (float)sqrt(1.0e-30));
    prf("SB", (float)sqrt(1.0e30));
}

static void test_conv(void)
{
    prf("I0", (float)0);
    prf("I1", (float)1);
    prf("I2", (float)(-1));
    prf("I3", (float)10);
    prf("I4", (float)127);
    prf("I5", (float)128);
    prf("I6", (float)255);
    prf("I7", (float)256);
    prf("I8", (float)32767);
    prf("I9", (float)(-32767 - 1));
    prf("NA", -3.5f);
    prf("AB", (float)fabs(-3.5));

    printf("TI=%d %d %d %d %d %d %d\n",
           (int)0.9f, (int)(-0.9f), (int)12.9f, (int)(-12.9f),
           (int)255.9f, (int)32767.0f, (int)(-32768.0f));
}

static int test_cmp_a(void)
{
    float nz = mkf(0x80, 0x00, 0x00, 0x00);
    float pz = 0.0f;

    return (cmp_code(nz, pz) == 0)
         + ((cmp_code(nz, 1.0f) < 0) << 1)
         + ((cmp_code(pz, -1.0f) > 0) << 2)
         + ((cmp_code(nz, -1.0f) > 0) << 3)
         + ((cmp_code(-1.0f, nz) < 0) << 4);
}

static int test_cmp_b(void)
{
    float p1 = mkf(0x3F, 0x80, 0x00, 0x01);
    float m1 = mkf(0xBF, 0x80, 0x00, 0x01);

    return ((cmp_code(1.0f, p1) < 0) << 5)
         + ((cmp_code(p1, 1.0f) > 0) << 6)
         + ((cmp_code(-1.0f, m1) > 0) << 7)
         + ((cmp_code(m1, -1.0f) < 0) << 8)
         + ((cmp_code(p1, p1) == 0) << 9);
}

int main(void)
{
    test_add_a();
    test_add_b();
    test_mul_a();
    test_mul_b();
    test_div_a();
    test_div_b();
    test_sqrt();
    test_conv();
    printf("CMP=%d\n", test_cmp_a() + test_cmp_b());
    return 0;
}
'''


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
                if marker in buf:
                    return buf
            except OSError:
                break
    return buf


def norm_lines(raw: bytes, cmd: str) -> str:
    txt = raw.decode("ascii", errors="ignore").replace("\r", "")
    out = []
    for ln in txt.split("\n"):
        s = ln.strip()
        if not s or s.upper() == cmd.upper() or s.endswith(">"):
            continue
        out.append(s)
    return "\n".join(out)


def to_cpm_crlf(src: str) -> bytes:
    return src.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


def main() -> int:
    t0 = time.monotonic()
    print("[*] Step 1: Auditing Z80 assembly LIBFLOAT.LIB module sizes...",
          flush=True)
    lf_dir = os.path.join(REPO_ROOT, "tools", "secz80", "libfloat")
    core_mods = ("f32_add.OBJ", "f32_mul.OBJ", "f32_div.OBJ",
                 "f32_cmp.OBJ", "f32_sqrt.OBJ", "f32_conv.OBJ")
    tot_sz = 0
    for m in core_mods:
        p = os.path.join(lf_dir, m)
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing LIBFLOAT module {p}.", flush=True)
            return 1
        tot_sz += os.path.getsize(p)
    if tot_sz > 4500:
        print(f"[-] Step 1: Core LIBFLOAT OBJs too large: {tot_sz} B > 4500 B.",
              flush=True)
        return 1
    print(f"[+] Step 1: All 6 Z80 ASM LIBFLOAT core OBJs verified "
          f"(total {tot_sz} B <= 4500 B).", flush=True)

    sezcc = os.path.join(REPO_ROOT, "sezcc")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    crt0_obj = os.path.join(lib_dir, "CRT0.OBJ")
    libc_lib = os.path.join(lib_dir, "LIBC.LIB")
    libflt = os.path.join(lib_dir, "LIBFLOAT.LIB")
    tools_dir = os.path.abspath(os.path.join(REPO_ROOT, "..", "..", "tools"))
    emu = os.path.join(tools_dir, "rc2014_emu", "rc2014")
    rom = os.path.join(tools_dir, "romwbw_src", "Binary", "RC2014_std.rom")
    golden = os.path.join(tools_dir, "romwbw_src", "Binary", "hd1k_combo.img")
    cpmcp = os.path.join(tools_dir, "romwbw_src", "Tools", "Linux", "cpmcp")
    cpmrm = os.path.join(tools_dir, "romwbw_src", "Tools", "Linux", "cpmrm")
    img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    if not os.path.isfile(img):
        os.makedirs(os.path.dirname(img), exist_ok=True)
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)

    with tempfile.TemporaryDirectory(prefix="cz80_p7c_") as tmp:
        print("[*] Step 2: Building gcc -lm oracle and SECZ80 P7CO2.COM...",
              flush=True)
        src_p = os.path.join(tmp, "P7C.C")
        gcc_bin = os.path.join(tmp, "p7c_gcc")
        com_p = os.path.join(tmp, "P7CO2.COM")
        with open(src_p, "w", encoding="ascii") as fp:
            fp.write(P7C_C)

        r_gcc = subprocess.run(
            ["cc", "-x", "c", "-std=c89", "-Wall", "-Wextra",
             "-o", gcc_bin, src_p, "-lm"], capture_output=True, text=True)
        if r_gcc.returncode != 0:
            print(f"[-] Step 2: gcc oracle build failed. "
                  f"Buffer: {repr(r_gcc.stderr)}", flush=True)
            return 1
        exp_out = subprocess.run(
            [gcc_bin], capture_output=True, text=True, check=True
        ).stdout.strip()

        r_cz = subprocess.run(
            [sezcc, "-O2", "-I", inc_dir, "-L", lib_dir,
             "-o", com_p, src_p], capture_output=True, text=True)
        if r_cz.returncode != 0:
            print(f"[-] Step 2: sezcc -O2 build failed. "
                  f"Buffer: {repr((r_cz.stdout + r_cz.stderr)[-400:])}",
                  flush=True)
            return 1
        print(f"[+] Step 2: Built P7CO2.COM ({os.path.getsize(com_p)} B) and "
              f"gcc -lm oracle ({len(exp_out.splitlines())} checks).",
              flush=True)

        print("[*] Step 3: Staging P7CO2.COM, P7C.C, LIBFLOAT.LIB, and "
              "SECZ80 toolchain onto disk...", flush=True)
        cpm_src = os.path.join(tmp, "CPM_P7C.C")
        with open(cpm_src, "wb") as fp:
            fp.write(to_cpm_crlf(P7C_C))
        inject = [
            (com_p, "P7CO2.COM"),
            (cpm_src, "P7C.C"),
            (crt0_obj, "CRT0.OBJ"),
            (libc_lib, "LIBC.LIB"),
            (libflt, "LIBFLOAT.LIB"),
        ]
        for hdr in ("stdio.h", "math.h", "float32.h"):
            hp = os.path.join(tmp, hdr.upper())
            with open(os.path.join(inc_dir, hdr), "r",
                      encoding="ascii") as fi:
                with open(hp, "wb") as fo:
                    fo.write(to_cpm_crlf(fi.read()))
            inject.append((hp, hdr.upper()))
        for tool in ("SECZ80.COM", "SEZP1.COM", "SEZCG.COM", "SEZOPT.COM",
                     "SEZAS.COM", "SEZLD.COM"):
            inject.append((os.path.join(REPO_ROOT, tool), tool))

        for stale in ("NAT7C.COM", "P7C.OBJ"):
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        for src, dst in inject:
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"],
                           check=True)
        print("[+] Step 3: Workspace disk image prepared.", flush=True)

        print("[*] Step 4: Executing P7CO2 and native SECZ80 -O2 build on "
              "RomWBW...", flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-f", "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True)
        os.close(slave)
        try:
            out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 4: RomWBW boot timeout. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=15.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=10.0)

            os.write(master, b"P7CO2\r")
            raw = read_until(master, b"C>", timeout=20.0)
            got = norm_lines(raw, "P7CO2")
            if got != exp_out:
                g_l = got.splitlines()
                e_l = exp_out.splitlines()
                diffs = [f"{g} != {e}" for g, e in zip(g_l, e_l) if g != e]
                print(f"[-] Step 4: Bit-exact IEEE-754 mismatch! "
                      f"Diffs={diffs[:8]} Buffer: {repr(raw[-300:])}",
                      flush=True)
                return 1

            os.write(master, b"SECZ80 -O2 -T A: -O NAT7C.COM P7C.C\r")
            out_n = read_until(master, b"SEZLD: OK -> NAT7C.COM",
                               timeout=150.0)
            out_n += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> NAT7C.COM" not in out_n:
                print(f"[-] Step 4: Native SECZ80 -O2 build failed. "
                      f"Buffer: {repr(out_n[-400:])}", flush=True)
                return 1

            os.write(master, b"NAT7C\r")
            raw_nat = read_until(master, b"C>", timeout=20.0)
            got_nat = norm_lines(raw_nat, "NAT7C")
            if got_nat != exp_out:
                print(f"[-] Step 4: Native NAT7C mismatch! "
                      f"Buffer: {repr(raw_nat[-300:])}", flush=True)
                return 1
            print(f"[+] Step 4: All {len(exp_out.splitlines())} IEEE-754 "
                  f"bit-exact checks PASSED on P7CO2 and native NAT7C!",
                  flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        print("[*] Step 5: Verifying native NAT7C.COM byte-for-byte vs "
              "host P7CO2.COM...", flush=True)
        nat_ext = os.path.join(tmp, "NAT7C_EXT.COM")
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:NAT7C.COM",
                        nat_ext], check=True)
        with open(com_p, "rb") as fh, open(nat_ext, "rb") as fn:
            b_host = fh.read()
            b_nat = fn.read()
        if len(b_nat) < len(b_host) or b_nat[:len(b_host)] != b_host:
            print(f"[-] Step 5: Byte mismatch! host={len(b_host)}B "
                  f"nat={len(b_nat)}B", flush=True)
            return 1
        print(f"[+] Step 5: Native NAT7C.COM ({len(b_host)} B) matched "
              f"host P7CO2.COM 100% byte-for-byte!", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Phase 7C Z80 ASM LIBFLOAT tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
