#!/usr/bin/env python3
"""
tests/test_secz80_regressions.py - SECZ80 Regression Suite (Bugs 2.1.88-100)

Verifies fixes for:
- Bug 2.1.88: Parenthesized assignment expressions ((c = f()) != -1, etc.)
- Bug 2.1.89: ANSI C89 adjacent string literal concatenation (BASE64/BFVM)
- Bug 2.1.90: Nested switch jump-table preservation
- Bug 2.1.91: Persistent function-local static variables in DATA/BSS
- Bug 2.1.92: Mixed long/int ternary widening and C89 const expr precedence
- Bug 2.1.93: Native SEZLD.COM >8 KB CODE linking with LIBFLOAT + LIBC
- Bug 2.1.98: SEZOPT.COM >43/>80-char line preservation & SEZAS unterminated DB
- Bug 2.1.99: SEZOPT opt_shorten_jumps() safety across #asm DS/DB blocks
- Bug 2.1.100: SEZOPT is_func_start() for uppercase L/S/G functions & #asm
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

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CFIXES_C = """\
#include <stdio.h>
#include <string.h>

enum ConstPrec {
    CP_A = 1 << 2 + 1,
    CP_B = 1 | 2 & 0,
    CP_C = 1 + 2 << 1,
    CP_D = (1 << 3) | (3 & 6) ^ 1
};

static const char *s_feed = "ABC";
static int s_fpos = 0;

static int next_ch(void) {
    int c = s_feed[s_fpos];
    if (!c) return -1;
    s_fpos++;
    return c;
}

static int counter_a(void) {
    static int n = 10;
    n++;
    return n;
}

static int counter_b(void) {
    static int n = 100;
    static long acc = 100000L;
    n += 5;
    acc += (long)n;
    return (int)(acc - 100000L);
}

static int nested_sw(int a, int b) {
    int r = 0;
    switch (a) {
    case 1:
        switch (b) {
        case 10: r = 11; break;
        case 20: r = 12; break;
        default: r = 19; break;
        }
        break;
    case 2:
        switch (b) {
        case 10: r = 21; break;
        default: r = 29; break;
        }
        break;
    default:
        r = 99;
        break;
    }
    return r;
}

static long tern_li(int c) { return c ? 100000L : 5; }
static long tern_il(int c) { return c ? 5 : 100000L; }

int main(void) {
    int ok = 1;
    int c, sum = 0, s = 0, s1 = 0, s2 = 0, a = 4, r;
    const char *cat = "Hello, " "CP/M " "Z80!";
    long t0, t1, t2, t3;

    while ((c = next_ch()) != -1) sum += c;
    if (sum != ('A' + 'B' + 'C')) ok = 0;
    r = (0 && (s = 1));
    r += (1 || (s = 2));
    if (r != 1 || s != 0) ok = 0;
    r = (s1 = 3, s2 = 4, s1 + s2);
    if (r != 7 || s1 != 3 || s2 != 4) ok = 0;
    r = (a += 5) * 2;
    if (r != 18 || a != 9) ok = 0;
    if (strcmp(cat, "Hello, CP/M Z80!") != 0) ok = 0;
    if (nested_sw(1, 10) != 11 || nested_sw(1, 20) != 12 ||
        nested_sw(1, 7) != 19 || nested_sw(2, 10) != 21 ||
        nested_sw(2, 7) != 29 || nested_sw(9, 10) != 99) ok = 0;
    if (counter_a() != 11 || counter_a() != 12 || counter_a() != 13) ok = 0;
    if (counter_b() != 105 || counter_b() != 215) ok = 0;
    t0 = tern_li(0); t1 = tern_li(1);
    t2 = tern_il(1); t3 = tern_il(0);
    if (t0 != 5L || t1 != 100000L || t2 != 5L || t3 != 100000L) ok = 0;
    if (CP_A != 8 || CP_B != 1 || CP_C != 6 || CP_D != 11) ok = 0;
    puts(ok ? "CFIXES_ALL_PASS" : "CFIXES_FAIL");
    return 0;
}
"""

BIGFLT_C = """\
#include <stdio.h>
#include <float32.h>

static f32_t pad_work(f32_t a, f32_t b) {
    f32_t x = f32_add(a, b);
    f32_t y = f32_mul(x, f32_from_int(3));
    f32_t z = f32_div(y, f32_from_int(2));
    f32_t w = f32_sqrt(f32_from_int(144));
    return f32_add(f32_sub(z, a), w);
}

int main(void) {
    f32_t r = pad_work(f32_from_int(10), f32_from_int(20));
    int iv = f32_to_int(r);
    int cmp = f32_cmp(r, f32_from_int(47));
    f32_print(r, 2);
    printf(" FLT=%d CMP=%d\\n", iv, cmp);
    puts((iv == 47 && cmp == 0) ? "BIGFLT_PASS" : "BIGFLT_FAIL");
    return 0;
}
"""

OPTFIX_C = """\
#include <stdio.h>

char *get_long_asm(void) {
#asm
\tLD\tHL, _OF_STR
\tLD\tSP, IX
\tPOP\tIX
\tRET
_OF_STR:
\tDB\t"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_OVER80_LINE_STREAM_OK", 0
#endasm
    return 0;
}

int SortPair(int a, int b) { return a > b ? a - b : b - a; }
int LoopSum(int n) {
    int i, s;
    s = 0;
    for (i = 1; i <= n; i++) s += i;
    return s;
}
int GetMix(int x) { return (x << 1) + (x >> 1) + (x * 4) + (x - 2) + (x + 2); }

int jr_ds_guard(int flag) {
    int r = 10;
    if (flag == 0) {
        r = 20;
#asm
\tJP\t_S_SKIP
\tDS\t160
_S_SKIP:
#endasm
        r = r + 5;
    }
    return r;
}

int main(void) {
    int ok = 1;
    if (SortPair(3, 10) != 7 || LoopSum(10) != 55 || GetMix(10) != 85) ok = 0;
    if (jr_ds_guard(0) != 25 || jr_ds_guard(1) != 10) ok = 0;
    printf("S=%s\\n", get_long_asm());
    if (ok) puts("OPTFIX_PASS");
    return ok ? 0 : 1;
}
"""


def find_tools():
    roots = [
        REPO_ROOT,
        os.path.abspath(os.path.join(REPO_ROOT, "..", "..")),
        os.path.abspath(os.path.join(REPO_ROOT, "..", "screen_editor")),
        os.path.abspath(os.path.join(REPO_ROOT, "..", "..", "screen_editor")),
    ]
    emu = rom = golden = cpmcp = cpmrm = None
    for rt in roots:
        c_emu = os.path.join(rt, "tools", "rc2014_emu", "rc2014")
        c_rom = os.path.join(rt, "tools", "romwbw_src", "Binary",
                             "RC2014_std.rom")
        c_img = os.path.join(rt, "tools", "romwbw_src", "Binary",
                             "hd1k_combo.img")
        c_cp = os.path.join(rt, "tools", "romwbw_src", "Tools", "Linux",
                            "cpmcp")
        c_rm = os.path.join(rt, "tools", "romwbw_src", "Tools", "Linux",
                            "cpmrm")
        if not emu and os.path.isfile(c_emu):
            emu = c_emu
        if not rom and os.path.isfile(c_rom):
            rom = c_rom
        if not golden and os.path.isfile(c_img):
            golden = c_img
        if not cpmcp and os.path.isfile(c_cp):
            cpmcp = c_cp
        if not cpmrm and os.path.isfile(c_rm):
            cpmrm = c_rm
    if not cpmcp:
        cpmcp = shutil.which("cpmcp")
    if not cpmrm:
        cpmrm = shutil.which("cpmrm")
    return emu, rom, golden, cpmcp, cpmrm


def read_until(fd, marker, timeout=20.0):
    buf = bytearray()
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        r, _, _ = select.select([fd], [], [], 0.1)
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


def main():
    t0 = time.monotonic()
    sezcc = os.path.join(REPO_ROOT, "sezcc")
    sezas = os.path.join(REPO_ROOT, "sezas")
    sezld_com = os.path.join(REPO_ROOT, "SEZLD.COM")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    emu, rom, golden, cpmcp, cpmrm = find_tools()

    print("[*] Step 1: Verifying toolchain binaries and RomWBW emulator...",
          flush=True)
    for lbl, p in (
        ("sezcc", sezcc), ("sezas", sezas), ("SEZLD.COM", sezld_com),
        ("emu", emu), ("rom", rom), ("golden", golden), ("cpmcp", cpmcp),
        ("cpmrm", cpmrm),
    ):
        if not p or not os.path.isfile(p):
            print(f"[-] Step 1: Missing {lbl}: {p}", flush=True)
            return 1
    print("[+] Step 1: All toolchain binaries and emulator tools ready.",
          flush=True)

    img_dir = os.path.join(REPO_ROOT, "disks")
    os.makedirs(img_dir, exist_ok=True)
    img = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.isfile(img):
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)

    with tempfile.TemporaryDirectory(prefix="secz80_reg_") as tmp:
        print("[*] Step 2: Building CFIXES (-O0/-O1), BASE64, BFVM, and "
              "BIGFLT.OBJ...", flush=True)
        cf_c = os.path.join(tmp, "CFIXES.C")
        bf_c = os.path.join(tmp, "BIGFLT.C")
        of_c = os.path.join(tmp, "OPTFIX.C")
        bad_s = os.path.join(tmp, "BADSTR.ASM")
        with open(cf_c, "w", encoding="ascii") as fp:
            fp.write(CFIXES_C)
        with open(bf_c, "w", encoding="ascii") as fp:
            fp.write(BIGFLT_C)
        with open(of_c, "w", encoding="ascii") as fp:
            fp.write(OPTFIX_C)
        with open(bad_s, "w", encoding="ascii") as fp:
            fp.write('\t.SECTION\tDATA\n_X:\n\tDB\t"UNTERM\n')
        b64_c = os.path.join(tmp, "BASE64.C")
        bfvm_c = os.path.join(tmp, "BFVM.C")
        shutil.copy2(
            os.path.join(REPO_ROOT, "examples", "c", "BASE64.C"), b64_c
        )
        shutil.copy2(
            os.path.join(REPO_ROOT, "examples", "c", "BFVM.C"), bfvm_c
        )

        cf0 = os.path.join(tmp, "CFIX0.COM")
        cf1 = os.path.join(tmp, "CFIX1.COM")
        b64_com = os.path.join(tmp, "BASE64.COM")
        bfvm_com = os.path.join(tmp, "BFVM.COM")
        bf_obj = os.path.join(tmp, "BIGFLT.OBJ")
        of0 = os.path.join(tmp, "OPT0.COM")
        of1 = os.path.join(tmp, "OPT1.COM")

        builds = [
            [sezcc, "-O0", "-I", inc_dir, "-L", lib_dir, "-o", cf0, cf_c],
            [sezcc, "-O1", "-I", inc_dir, "-L", lib_dir, "-o", cf1, cf_c],
            [sezcc, "-O1", "-I", inc_dir, "-L", lib_dir, "-o", b64_com, b64_c],
            [sezcc, "-O1", "-I", inc_dir, "-L", lib_dir, "-o", bfvm_com,
             bfvm_c],
            [sezcc, "-O1", "-c", "-I", inc_dir, "-o", bf_obj, bf_c],
            [sezcc, "-O0", "-I", inc_dir, "-L", lib_dir, "-o", of0, of_c],
            [sezcc, "-O1", "-I", inc_dir, "-L", lib_dir, "-o", of1, of_c],
        ]
        for cmd in builds:
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                print(f"[-] Step 2: Build failed for {cmd[-1]}. "
                      f"Buffer: {(r.stdout + r.stderr)[-300:]!r}", flush=True)
                return 1
        if os.path.getsize(of1) >= os.path.getsize(of0):
            print("[-] Step 2: SEZOPT did not shrink OPTFIX (-O1 >= -O0).",
                  flush=True)
            return 1
        r_bad = subprocess.run(
            [sezas, bad_s, os.path.join(tmp, "BADSTR.OBJ")],
            capture_output=True, text=True,
        )
        if r_bad.returncode == 0 or "unterminated str" not in (
                r_bad.stdout + r_bad.stderr):
            print(f"[-] Step 2: sezas failed to reject unterminated DB. "
                  f"Buffer: {(r_bad.stdout + r_bad.stderr)!r}", flush=True)
            return 1
        print("[+] Step 2: All regression targets compiled cleanly.",
              flush=True)

        print("[*] Step 3: Injecting regression binaries and SEZLD.COM onto "
              "workspace CP/M disk...", flush=True)
        inject = [
            (cf0, "CFIX0.COM"),
            (cf1, "CFIX1.COM"),
            (b64_com, "BASE64.COM"),
            (bfvm_com, "BFVM.COM"),
            (of1, "OPT1.COM"),
            (bf_obj, "BIGFLT.OBJ"),
            (sezld_com, "SEZLD.COM"),
            (os.path.join(lib_dir, "CRT0.OBJ"), "CRT0.OBJ"),
            (os.path.join(lib_dir, "LIBC.LIB"), "LIBC.LIB"),
            (os.path.join(lib_dir, "LIBFLOAT.LIB"), "LIBFLOAT.LIB"),
        ]
        for stale in ("BIGFLT.COM",):
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        for src_p, name in inject:
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{name}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, src_p,
                            f"0:{name}"], check=True)
        print("[+] Step 3: Workspace disk prepared on Drive C:.", flush=True)

        print("[*] Step 4: Executing CFIX0, CFIX1, BASE64, BFVM, and native "
              "SEZLD.COM BIGFLT (>8 KB CODE) on RomWBW...", flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            boot = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [" not in boot:
                print(f"[-] Step 4: Boot failed. Buffer: {boot[-250:]!r}",
                      flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=15.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=10.0)

            for cmd, expect in (
                ("CFIX0", b"CFIXES_ALL_PASS"),
                ("CFIX1", b"CFIXES_ALL_PASS"),
                ("BASE64", b"B64_OK"),
                ("BFVM", b"HI_Z80!"),
                ("OPT1", b"OPTFIX_PASS"),
            ):
                os.write(master, f"{cmd}\r".encode("ascii"))
                out = read_until(master, b"C>", timeout=20.0)
                if expect not in out or b"FAIL" in out:
                    print(f"[-] Step 4: {cmd} failed. Buffer: {out[-300:]!r}",
                          flush=True)
                    return 1

            # Native CP/M SEZLD.COM linking LIBFLOAT + LIBC (>8 KB CODE!)
            os.write(
                master,
                b"SEZLD -O BIGFLT.COM CRT0.OBJ BIGFLT.OBJ "
                b"LIBFLOAT.LIB LIBC.LIB\r",
            )
            out_ld = read_until(master, b"C>", timeout=240.0)
            print(f"    [SEZLD BIGFLT]: {out_ld[-220:]!r}", flush=True)
            if b"SEZLD: OK -> BIGFLT.COM" not in out_ld:
                print(f"[-] Step 4: Native SEZLD.COM failed on BIGFLT. "
                      f"Buffer: {out_ld[-300:]!r}", flush=True)
                return 1
            time.sleep(0.3)
            os.write(master, b"BIGFLT\r")
            out_bf = read_until(master, b"BIGFLT_PASS", timeout=25.0)
            out_bf += read_until(master, b"C>", timeout=10.0)
            if b"BIGFLT_PASS" not in out_bf:
                print(f"[-] Step 4: BIGFLT.COM output mismatch. "
                      f"Buffer: {out_bf[-300:]!r}", flush=True)
                return 1
            print("[+] Step 4: CFIX0, CFIX1, BASE64, BFVM, and native "
                  "SEZLD.COM BIGFLT (>8 KB CODE) all PASSED!", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Regression (Bugs 2.1.88-100) tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
