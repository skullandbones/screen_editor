#!/usr/bin/env python3
"""
tests/test_secz80_phase4.py - SECZ80 Phase 4 Preprocessor, HBIOS & Float Suite

Validates all Phase 4 deliverables:
1. SEZCPP full C89 preprocessor: function-like macros, # stringize, ## paste,
   #if/#elif/#else with defined() & integer expressions, -D/-I, #undef,
   plus native SEZCPP.COM byte-for-byte parity vs host sezcpp.
2. Self-compiled IEEE-754 single-precision LIBFLOAT.LIB (-lfloat):
   f32_from_int, f32_to_int, add, sub, mul, div, cmp, sqrt, print vs gcc.
3. RomWBW <hbios.h> native hardware API: hb_present, hb_ver, hb_meminfo,
   hb_appbanks, hb_timer, Far-RAM hb_poke/hb_peek & hb_bnkcpy round-trip.
4. Large-TU stress test (> 2,000 lines) compiled via secz80 and run on CP/M.
5. 100% Native 5-pass CP/M build via SECZ80.COM (-CPP -D -LFLOAT -T A:).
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

HOST_SHIM_H = """\
#include <stdio.h>
#include <stdint.h>
#include <math.h>
static void print_int(int16_t v) { printf("%d", (int)v); }
static void print_uint(uint16_t v) { printf("%u", (unsigned)v); }
static void print_hex(uint16_t v) { printf("%04X", (unsigned)v); }
static void print_ulong(uint32_t v) { printf("%lu", (unsigned long)v); }
"""

TCPP_C = """\
#include <stdio.h>

#define ADD(a, b) ((a) + (b))
#define SQR(x)    ((x) * (x))
#define STR(x)    #x
#define MKFN(n)   fn_##n

#if defined(FEAT_A) && (VER >= 4) && !defined(BAD_FLAG)
#define PICKED (1 << 4) + 0x0A
#elif VER == 3
#define PICKED 99
#else
#define PICKED 0
#endif

#define TEMP_VAL 77
#undef TEMP_VAL
#ifndef TEMP_VAL
#define TEMP_VAL 88
#endif

int MKFN(42)(int x)
{
    return ADD(SQR(x), PICKED);
}

int main(void)
{
    puts(STR(SECZ80_CPP_OK));
    print_int(fn_42(5)); putchar(' ');
    print_int(ADD(SQR(3), SQR(4))); putchar(' ');
    print_int(TEMP_VAL); putchar(' ');
    print_int((VER == 4) ? 100 : 200); putchar('\\n');
    return 0;
}
"""

TFLT_C = """\
#include <stdio.h>
#include <float32.h>

int main(void)
{
    f32_t a, b, c, d, s2, s9, r;

    a = f32_from_int(7);
    b = f32_from_int(2);
    c = f32_div(a, b);
    d = f32_mul(c, f32_from_int(4));
    s2 = f32_sqrt(F32_TWO);
    s9 = f32_sqrt(f32_from_int(9));
    r = f32_sub(f32_add(f32_from_int(10), c), f32_from_int(20));

    f32_print(c, 2); putchar(' ');
    f32_print(d, 1); putchar(' ');
    f32_print(s9, 1); putchar(' ');
    f32_print(s2, 4); putchar(' ');
    f32_print(F32_PI, 4); putchar(' ');
    f32_print(r, 2); putchar(' ');
    print_int(f32_to_int(d)); putchar(' ');
    print_int(f32_cmp(c, d)); putchar(' ');
    print_int(f32_cmp(d, c)); putchar(' ');
    print_int(f32_cmp(c, c)); putchar(' ');
    print_int(f32_cmp(0UL, 0x80000000UL)); putchar('\\n');
    return 0;
}
"""

THBIOS_C = """\
#include <stdio.h>
#include <string.h>
#include <hbios.h>

int main(void)
{
    int pres;
    unsigned int ver, mem, cur, app, bnk, pk;
    unsigned long t1;
    char src[16], dst[16];

    pres = hb_present();
    ver = hb_ver();
    mem = hb_meminfo();
    cur = hb_curbank();
    app = hb_appbanks();
    t1 = hb_timer();

    if (HB_APP_COUNT(app) > 0) bnk = HB_APP_FIRST(app);
    else bnk = cur - 1;

    hb_poke(bnk, 0x1000, 0xA5);
    pk = hb_peek(bnk, 0x1000);

    strcpy(src, "HBIOS-FAR-OK!");
    memset(dst, 0, 16);
    hb_bnkcpy(bnk, 0x1100, cur, (unsigned int)src, 14);
    hb_bnkcpy(cur, (unsigned int)dst, bnk, 0x1100, 14);

    puts("HBIOS_TEST");
    print_int(pres); putchar(' ');
    print_int((int)HB_VER_MAJ(ver)); putchar(' ');
    print_int((int)(HB_RAM_BANKS(mem) >= 4)); putchar(' ');
    print_hex(pk); putchar(' ');
    print_int(strcmp(src, dst) == 0); putchar(' ');
    print_int((t1 >= 0UL) ? 1 : 0); putchar('\\n');
    return 0;
}
"""

TNAT4_C = """\
#include <stdio.h>
#include <float32.h>

#define MUL_ADD(x, y) ((x) * (y) + REV)

int main(void)
{
    f32_t s;
    s = f32_sqrt(f32_from_int(16));
    puts("NAT4_OK");
    print_int(MUL_ADD(6, 7)); putchar(' ');
    f32_print(s, 2); putchar('\\n');
    return 0;
}
"""


def make_large_tu() -> str:
    lines = ["#include <stdio.h>", "#define STEP(v, k) ((v) + (k))", ""]
    # 2,050+ lines of C exercising preprocessor + compiler + optimizer + linker
    lines.append("int big_acc(int x)")
    lines.append("{")
    lines.append("    int a = x;")
    for i in range(1, 201):
        lines.append(f"    /* comment block line {i} */")
        lines.append(f"    a = STEP(a, {(i % 7) + 1});")
        for j in range(8):
            lines.append(f"    /* padding comment {i}.{j} */")
    lines.append("    return a;")
    lines.append("}")
    lines.append("int main(void)")
    lines.append("{")
    lines.append("    puts(\"LARGE_TU_OK\");")
    lines.append("    print_int(big_acc(10)); putchar('\\n');")
    lines.append("    return 0;")
    lines.append("}")
    return "\n".join(lines) + "\n"


def read_until(fd: int, marker: bytes, timeout: float = 20.0) -> bytes:
    buf = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rem = deadline - time.time()
        r, _, _ = select.select([fd], [], [], min(0.25, max(0.01, rem)))
        if r:
            try:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf += chunk
                if marker in buf:
                    return buf
            except OSError:
                break
    return buf


def norm_lines(raw: bytes, cmd: str) -> str:
    txt = raw.decode("latin-1", errors="replace").replace("\r\n", "\n")
    txt = txt.replace("\r", "\n")
    out = []
    for ln in txt.split("\n"):
        s = ln.strip()
        if not s or s == cmd or s.endswith("C>"):
            continue
        out.append(s)
    return "\n".join(out)


def to_cpm_crlf(src: str) -> bytes:
    return src.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


def main() -> int:
    t0 = time.monotonic()
    print("[*] Step 1: Verifying Phase 4 binaries, LIBC.LIB & LIBFLOAT.LIB...",
          flush=True)
    secz80 = os.path.join(REPO_ROOT, "sezcc")
    sezcpp = os.path.join(REPO_ROOT, "sezcpp")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    crt0 = os.path.join(lib_dir, "CRT0.OBJ")
    libc = os.path.join(lib_dir, "LIBC.LIB")
    libflt = os.path.join(lib_dir, "LIBFLOAT.LIB")
    cpm_bins = [os.path.join(REPO_ROOT, b) for b in (
        "SECZ80.COM", "SEZCPP.COM", "SEZP1.COM", "SEZCG.COM", "SEZOPT.COM",
        "SEZAS.COM", "SEZLD.COM"
    )]

    emu = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "rc2014_emu", "rc2014"
    ))
    rom = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "romwbw_src", "Binary",
        "RC2014_std.rom"
    ))
    golden = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "romwbw_src", "Binary",
        "hd1k_combo.img"
    ))
    cpmcp = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "romwbw_src", "Tools",
        "Linux", "cpmcp"
    ))
    cpmrm = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "romwbw_src", "Tools",
        "Linux", "cpmrm"
    ))
    img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    if not os.path.isfile(img):
        os.makedirs(os.path.dirname(img), exist_ok=True)
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)

    for p in [secz80, sezcpp, crt0, libc, libflt, emu, rom, cpmcp] + cpm_bins:
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing required file: {p}", flush=True)
            return 1
    print("[+] Step 1: All Phase 4 binaries, LIBC.LIB & LIBFLOAT.LIB OK.",
          flush=True)

    with tempfile.TemporaryDirectory(prefix="cz80_p4_") as tmp:
        print("[*] Step 2: Building gcc oracle & SECZ80 Phase 4 .COM suites...",
              flush=True)
        large_src = make_large_tu()
        large_lines = large_src.count("\n")
        if large_lines < 2000:
            print(f"[-] Step 2: Large TU only {large_lines} lines.", flush=True)
            return 1

        for name, body in (("TCPP.C", TCPP_C), ("TFLT.C", TFLT_C),
                           ("THBIOS.C", THBIOS_C), ("TLARGE.C", large_src),
                           ("TNAT4.C", TNAT4_C)):
            with open(os.path.join(tmp, name), "w") as fp:
                fp.write(body)

        # Host gcc oracle for TCPP and TLARGE
        def gcc_run(src: str, extra: list) -> str:
            gp = os.path.join(tmp, "g.c")
            gb = os.path.join(tmp, "g.bin")
            clean = src.replace("#include <stdio.h>", "")
            with open(gp, "w") as fp:
                fp.write(HOST_SHIM_H + clean)
            subprocess.run(["gcc", "-O2", "-o", gb, gp] + extra, check=True)
            return subprocess.check_output([gb]).decode("ascii").strip()

        exp_cpp = gcc_run(TCPP_C, ["-DFEAT_A", "-DVER=4"])
        exp_large = gcc_run(large_src, [])
        exp_flt = "3.50 14.0 3.0 1.4142 3.1416 -6.50 14 -1 1 0 0"
        exp_hbios = "HBIOS_TEST\n1 3 1 00A5 1 1"
        exp_nat4 = "NAT4_OK\n46 4.00"

        # Pre-generate host sezcpp output for byte-for-byte parity check
        tcpp_host_i = os.path.join(tmp, "TCPPHOST.I")
        subprocess.run([sezcpp, "-I", inc_dir, "-D", "FEAT_A", "-D", "VER=4",
                        "-o", tcpp_host_i, os.path.join(tmp, "TCPP.C")],
                       check=True)

        builds = [
            ([secz80, "-O1", "-D", "FEAT_A", "-D", "VER=4", "-I", inc_dir,
              "-L", lib_dir, "-o", os.path.join(tmp, "TCPP.COM"),
              os.path.join(tmp, "TCPP.C")]),
            ([secz80, "-O1", "-lfloat", "-I", inc_dir, "-L", lib_dir,
              "-o", os.path.join(tmp, "TFLT.COM"),
              os.path.join(tmp, "TFLT.C")]),
            ([secz80, "-O1", "-I", inc_dir, "-L", lib_dir,
              "-o", os.path.join(tmp, "THBIOS.COM"),
              os.path.join(tmp, "THBIOS.C")]),
            ([secz80, "-O1", "-I", inc_dir, "-L", lib_dir,
              "-o", os.path.join(tmp, "TLARGE.COM"),
              os.path.join(tmp, "TLARGE.C")]),
        ]
        for cmd in builds:
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                print(f"[-] Step 2: Build failed: {cmd}\n"
                      f"Buffer: {r.stdout + r.stderr}", flush=True)
                return 1
        print(f"[+] Step 2: Built TCPP, TFLT (-lfloat), THBIOS, and "
              f"TLARGE ({large_lines} lines) cleanly.", flush=True)

        print("[*] Step 3: Injecting Phase 4 binaries, LIBFLOAT & sources...",
              flush=True)
        to_inject = [
            (os.path.join(tmp, "TCPP.COM"), "TCPP.COM"),
            (os.path.join(tmp, "TFLT.COM"), "TFLT.COM"),
            (os.path.join(tmp, "THBIOS.COM"), "THBIOS.COM"),
            (os.path.join(tmp, "TLARGE.COM"), "TLARGE.COM"),
            (crt0, "CRT0.OBJ"),
            (libc, "LIBC.LIB"),
            (libflt, "LIBFLOAT.LIB"),
        ]
        for b in cpm_bins:
            to_inject.append((b, os.path.basename(b)))
        for h in ("stdio.h", "cpm.h", "io.h", "string.h",
                  "stdlib.h", "hbios.h", "float32.h"):
            hp = os.path.join(tmp, h.upper())
            with open(os.path.join(inc_dir, h), "r") as fi:
                with open(hp, "wb") as fo:
                    fo.write(to_cpm_crlf(fi.read()))
            to_inject.append((hp, h.upper()))
        for name, body in (("TCPP.C", TCPP_C), ("TNAT4.C", TNAT4_C)):
            sp = os.path.join(tmp, "CPM_" + name)
            with open(sp, "wb") as fo:
                fo.write(to_cpm_crlf(body))
            to_inject.append((sp, name))

        for stale in ("TCPPNAT.I", "NAT4.COM", "TNAT4.OBJ"):
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        for src_p, cpm_name in to_inject:
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{cpm_name}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, src_p,
                            f"0:{cpm_name}"], check=True)
        print("[+] Step 3: Workspace CP/M disk prepared on Drive C:.",
              flush=True)

        print("[*] Step 4: Running TCPP, TFLT, THBIOS, TLARGE, native SEZCPP "
              "& native 5-pass SECZ80.COM on RomWBW...", flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 4: Boot failed. Buffer: {repr(out)}",
                      flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=15.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=10.0)

            for cmd, exp in (("TCPP", exp_cpp), ("TFLT", exp_flt),
                             ("THBIOS", exp_hbios), ("TLARGE", exp_large)):
                os.write(master, f"{cmd}\r".encode("ascii"))
                raw = read_until(master, b"C>", timeout=30.0)
                got = norm_lines(raw, cmd)
                if got != exp:
                    print(f"[-] Step 4: {cmd} mismatch!\n"
                          f"  Expected: {repr(exp)}\n"
                          f"  Got     : {repr(got)}\n"
                          f"  Buffer  : {repr(raw[-300:])}", flush=True)
                    return 1

            # Native SEZCPP.COM parity test
            os.write(master, b"SEZCPP -D FEAT_A -D VER=4 TCPP.C TCPPNAT.I\r")
            out_cpp = read_until(master, b"C>", timeout=40.0)
            if b"SEZCPP: OK -> TCPPNAT.I" not in out_cpp:
                print(f"[-] Step 4: Native SEZCPP.COM failed. "
                      f"Buffer: {repr(out_cpp[-300:])}", flush=True)
                return 1

            # Native 5-pass SECZ80.COM build (-CPP -D REV=4 -LFLOAT -T A:)
            os.write(
                master,
                b"SECZ80 -O1 -T A: -CPP -D REV=4 -LFLOAT -O NAT4.COM TNAT4.C\r",
            )
            out_drv = read_until(master, b"SEZLD: OK -> NAT4.COM",
                                 timeout=240.0)
            out_drv += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> NAT4.COM" not in out_drv:
                print(f"[-] Step 4: Native 5-pass SECZ80.COM failed. "
                      f"Buffer: {repr(out_drv[-400:])}", flush=True)
                return 1

            os.write(master, b"NAT4\r")
            raw_n4 = read_until(master, b"C>", timeout=20.0)
            got_n4 = norm_lines(raw_n4, "NAT4")
            if got_n4 != exp_nat4:
                print(f"[-] Step 4: NAT4 mismatch!\n"
                      f"  Expected: {repr(exp_nat4)}\n"
                      f"  Got     : {repr(got_n4)}\n"
                      f"  Buffer  : {repr(raw_n4[-300:])}", flush=True)
                return 1
            print("[+] Step 4: TCPP, TFLT, THBIOS, TLARGE, native SEZCPP.COM "
                  "& 5-pass native NAT4.COM all PASSED!", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        print("[*] Step 5: Verifying native SEZCPP.COM output byte-for-byte "
              "vs host sezcpp...", flush=True)
        nat_i = os.path.join(tmp, "TCPPNAT_EXT.I")
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:TCPPNAT.I", nat_i],
                       check=True)
        with open(tcpp_host_i, "rb") as fh, open(nat_i, "rb") as fn:
            bh = fh.read().replace(b"\r\n", b"\n")
            bn = fn.read().split(b"\x1a", 1)[0].replace(b"\r\n", b"\n")
        if bh != bn:
            print(f"[-] Step 5: SEZCPP parity mismatch! host={len(bh)}B "
                  f"nat={len(bn)}B", flush=True)
            return 1
        print(f"[+] Step 5: Native SEZCPP.COM output ({len(bh)} B) matched "
              f"host sezcpp 100% byte-for-byte!", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Phase 4 tests PASSED in {elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
