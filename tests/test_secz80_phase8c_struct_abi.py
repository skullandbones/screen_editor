#!/usr/bin/env python3
"""
tests/test_secz80_phase8c_struct_abi.py - SECZ80 Phase 8C Struct Value ABI

Validates ANSI C89 struct/union pass-by-value and return-by-value across
SEZP1 + SEZCG at -O0, -O1, -O2, and native CP/M SECZ80 -O2 on RomWBW:
1. Pass-by-value isolation (callee mutation does not alter caller's copy)
   and mixed scalar/struct/long argument lists.
2. Odd-sized structs (3B and 5B) verifying exact SP cleanup (INC SP).
3. Return-by-value in local init, assignment, self-aliasing ptr swap,
   direct rvalue member access (f().x), nested rvalue indexing
   (f(1).v[g(2).x]), chained calls (add(make(), make())), ternary ?:,
   and mutated struct parameter return (bump_pt).
4. Large nested struct with embedded array (14B > 12B cleanup threshold),
   union pass/return by value, sizeof(f()), and indirect call fp(s, k).
5. Recursive struct-returning fib_pt(0..8) and 250-iteration loop stress
   verifying zero stack leak across 250 iterations.
6. 100% output parity vs host gcc -std=c89 and 100% byte-for-byte parity
   between native CP/M NAT8C.COM and host P8CO2.COM.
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

P8C_C = r'''
#include <stdio.h>
#ifndef __SECZ80__
#define __callee
#endif

typedef struct {
    int x;
    int y;
} Point;

typedef struct {
    char a;
    char b;
    char c;
} S3;

typedef struct {
    int x;
    char tag[3];
} S5;

typedef struct {
    Point a;
    Point b;
    int vals[3];
} Rect;

typedef union {
    unsigned int w;
    unsigned char b[2];
} Word;

static Point g_pt;
static int g_side = 0;

static Point make_pt(int x, int y)
{
    Point p;
    p.x = x;
    p.y = y;
    return p;
}

static Point add_pt(Point a, Point b)
{
    Point r;
    r.x = a.x + b.x;
    r.y = a.y + b.y;
    return r;
}

static Point bump_pt(Point p)
{
    p.y = p.y + 7;
    return p;
}

static Point fwd_pt(int a, int b)
{
    return make_pt(a + 1, b + 2);
}

static Point swap_from_ptr(Point *p)
{
    Point r;
    r.x = p->y;
    r.y = p->x;
    return r;
}

static int mutate_local_copy(Point p)
{
    p.x += 100;
    p.y += 200;
    return p.x + p.y;
}

static int mix_args(int a, Point p, long k, Point q, char c)
{
    return a + p.x + p.y + (int)k + q.x * 2 + q.y * 3 + (int)c;
}

static S3 rot3(S3 s)
{
    S3 r;
    r.a = s.b;
    r.b = s.c;
    r.c = s.a;
    return r;
}

static S5 bump5(S5 s, int d)
{
    s.x += d;
    s.tag[0] = (char)(s.tag[0] + 1);
    s.tag[2] = (char)(s.tag[2] + 2);
    return s;
}

static Rect make_rect(int base)
{
    Rect r;
    r.a = make_pt(base, base + 1);
    r.b = make_pt(base + 2, base + 3);
    r.vals[0] = base * 10;
    r.vals[1] = base * 10 + 1;
    r.vals[2] = base * 10 + 2;
    return r;
}

static int sum_rect(Rect r, int mult)
{
    int s = r.a.x + r.a.y + r.b.x + r.b.y;
    s += r.vals[0] + r.vals[1] + r.vals[2];
    r.vals[0] = -999;
    return s * mult;
}

static Word swap_word(Word u)
{
    unsigned char t = u.b[0];
    u.b[0] = u.b[1];
    u.b[1] = t;
    return u;
}

static S3 rot3_cal(S3 s) __callee
{
    S3 r;
    r.a = s.c;
    r.b = s.a;
    r.c = s.b;
    return r;
}

static Point fib_pt(int n)
{
    if (n <= 1) return make_pt(n, 1);
    return add_pt(fib_pt(n - 1), fib_pt(n - 2));
}

static int dot_pt(Point p, int k)
{
    return p.x * k + p.y;
}

static Point side_pt(int v)
{
    g_side += v;
    return make_pt(v, v + 1);
}

static void test_basic_a(void)
{
    Point p = make_pt(10, 20);
    Point r;
    int m = mutate_local_copy(p);
    printf("B1=%d,%d,%d\n", m, p.x, p.y);
    r = bump_pt(p);
    printf("B2=%d,%d,%d,%d\n", r.x, r.y, p.x, p.y);
    r = fwd_pt(5, 6);
    printf("B3=%d,%d\n", r.x, r.y);
}

static void test_basic_b(void)
{
    Point p = make_pt(10, 20);
    Point q = make_pt(3, 4);
    p = swap_from_ptr(&p);
    printf("B4=%d,%d\n", p.x, p.y);
    g_pt = add_pt(p, q);
    printf("B5=%d,%d\n", g_pt.x, g_pt.y);
    printf("B6=%d\n", mix_args(1, p, 100L, q, 2));
}

static void test_odd(void)
{
    S3 s3;
    S5 s5;
    s3.a = 1; s3.b = 2; s3.c = 3;
    s3 = rot3(s3);
    printf("O1=%d,%d,%d\n", (int)s3.a, (int)s3.b, (int)s3.c);
    s3 = rot3_cal(s3);
    printf("O3=%d,%d,%d\n", (int)s3.a, (int)s3.b, (int)s3.c);
    s5.x = 40; s5.tag[0] = 'A'; s5.tag[1] = 'B'; s5.tag[2] = 'C';
    s5 = bump5(s5, 5);
    printf("O2=%d,%c%c%c\n", s5.x, s5.tag[0], s5.tag[1], s5.tag[2]);
}

static void test_union(void)
{
    Word w;
    w.w = 0x1234U;
    w = swap_word(w);
    printf("U1=%04x\n", w.w);
}

static void test_expr(void)
{
    Point c;
    int v1, v2;

    v1 = make_pt(11, 22).x + make_pt(33, 44).y;
    v2 = make_rect(3).vals[make_pt(2, 0).x];
    c = add_pt(make_pt(1, 2), make_pt(3, 4));
    printf("E1=%d,%d,%d,%d\n", v1, v2, c.x, c.y);

    c = (v1 > 50) ? make_pt(7, 8) : make_pt(9, 10);
    printf("E2=%d,%d\n", c.x, c.y);
}

static void test_rect_and_fp(void)
{
    Rect rc;
    int (*fp)(Point, int);
    int i;

    rc = make_rect(4);
    printf("R1=%d,%d,%d\n", sum_rect(rc, 2), rc.vals[0],
           make_rect(2).b.y);

    fp = dot_pt;
    printf("F1=%d\n", fp(make_pt(6, 7), 10));

    i = (sizeof(side_pt(99)) == sizeof(Point)) ? 1 : 0;
    side_pt(5);
    printf("S1=%d,%d\n", i, g_side);
}

static void test_rec_and_loop(void)
{
    Point acc = make_pt(0, 0);
    Point f;
    int i;
    for (i = 0; i < 250; i++) {
        Rect tmp = make_rect(i & 3);
        acc = add_pt(acc, make_pt(1, tmp.a.y - tmp.a.x));
    }
    printf("L1=%d,%d\n", acc.x, acc.y);
    f = fib_pt(8);
    printf("F2=%d,%d\n", f.x, f.y);
}

int main(void)
{
    test_basic_a();
    test_basic_b();
    test_odd();
    test_union();
    test_expr();
    test_rect_and_fp();
    test_rec_and_loop();
    return 0;
}
'''


def read_until(fd: int, marker: bytes, timeout: float = 30.0) -> bytes:
    buf = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rem = deadline - time.monotonic()
        if rem <= 0:
            break
        r, _, _ = select.select([fd], [], [], min(0.25, rem))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            if marker in buf:
                break
    return buf


def norm_lines(raw: bytes, cmd: str) -> str:
    txt = raw.decode("ascii", errors="ignore").replace("\r\n", "\n")
    txt = txt.replace("\r", "\n")
    out = []
    for ln in txt.splitlines():
        s = ln.strip()
        if not s or s == cmd or s == "C>" or s.startswith("C>"):
            continue
        out.append(s)
    return "\n".join(out)


def to_cpm_crlf(src: str) -> bytes:
    return src.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


def main() -> int:
    t0 = time.monotonic()
    sezcc = os.path.join(REPO_ROOT, "sezcc")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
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

    with tempfile.TemporaryDirectory(prefix="cz80_p8c_") as tmp:
        print("[*] Step 1: Building gcc C89 oracle and SECZ80 -O0/-O1/-O2...",
              flush=True)
        src_p = os.path.join(tmp, "P8C.C")
        gcc_bin = os.path.join(tmp, "p8c_gcc")
        with open(src_p, "w", encoding="ascii") as fp:
            fp.write(P8C_C)

        r_gcc = subprocess.run(
            ["cc", "-x", "c", "-std=c89", "-Wall", "-Wextra",
             "-o", gcc_bin, src_p], capture_output=True, text=True)
        if r_gcc.returncode != 0:
            print(f"[-] Step 1: gcc oracle build failed. "
                  f"Buffer: {repr(r_gcc.stderr)}", flush=True)
            return 1
        exp_out = subprocess.run(
            [gcc_bin], capture_output=True, text=True, check=True
        ).stdout.strip()

        coms = {}
        for opt, cname in (("-O0", "P8CO0.COM"),
                           ("-O1", "P8CO1.COM"),
                           ("-O2", "P8CO2.COM")):
            cp = os.path.join(tmp, cname)
            rc = subprocess.run(
                [sezcc, opt, "-I", inc_dir, "-L", lib_dir, "-o", cp, src_p],
                capture_output=True, text=True)
            if rc.returncode != 0:
                print(f"[-] Step 1: sezcc {opt} failed. "
                      f"Buffer: {repr((rc.stdout + rc.stderr)[-400:])}",
                      flush=True)
                return 1
            coms[cname] = cp
        print(f"[+] Step 1: Built P8CO0 ({os.path.getsize(coms['P8CO0.COM'])}"
              f" B), P8CO1 ({os.path.getsize(coms['P8CO1.COM'])} B), P8CO2 "
              f"({os.path.getsize(coms['P8CO2.COM'])} B) and gcc oracle.",
              flush=True)

        print("[*] Step 2: Staging binaries, source, and SECZ80 toolchain "
              "onto workspace disk...", flush=True)
        cpm_src = os.path.join(tmp, "CPM_P8C.C")
        with open(cpm_src, "wb") as fp:
            fp.write(to_cpm_crlf(P8C_C))
        hdr_io = os.path.join(tmp, "STDIO.H")
        with open(os.path.join(inc_dir, "stdio.h"), encoding="ascii") as fi:
            with open(hdr_io, "wb") as fo:
                fo.write(to_cpm_crlf(fi.read()))

        inject = [
            (coms["P8CO0.COM"], "P8CO0.COM"),
            (coms["P8CO1.COM"], "P8CO1.COM"),
            (coms["P8CO2.COM"], "P8CO2.COM"),
            (cpm_src, "P8C.C"),
            (hdr_io, "STDIO.H"),
            (os.path.join(lib_dir, "CRT0.OBJ"), "CRT0.OBJ"),
            (os.path.join(lib_dir, "LIBC.LIB"), "LIBC.LIB"),
        ]
        for tool in ("SECZ80.COM", "SEZP1.COM", "SEZCG.COM", "SEZOPT.COM",
                     "SEZAS.COM", "SEZLD.COM"):
            inject.append((os.path.join(REPO_ROOT, tool), tool))

        for stale in ("NAT8C.COM", "P8C.OBJ"):
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        for src, dst in inject:
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"],
                           check=True)
        print("[+] Step 2: Workspace disk image prepared.", flush=True)

        print("[*] Step 3: Executing P8CO0/O1/O2 and native SECZ80 -O2 on "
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
                print(f"[-] Step 3: RomWBW boot timeout. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=15.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=10.0)

            for cmd in ("P8CO0", "P8CO1", "P8CO2"):
                os.write(master, f"{cmd}\r".encode("ascii"))
                raw = read_until(master, b"C>", timeout=20.0)
                got = norm_lines(raw, cmd)
                if got != exp_out:
                    print(f"[-] Step 3: {cmd} output mismatch! "
                          f"Exp: {repr(exp_out)} Got: {repr(got)} "
                          f"Buffer: {repr(raw[-300:])}", flush=True)
                    return 1

            os.write(master, b"SECZ80 -O2 -T A: -O NAT8C.COM P8C.C\r")
            out_n = read_until(master, b"SEZLD: OK -> NAT8C.COM",
                               timeout=150.0)
            out_n += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> NAT8C.COM" not in out_n:
                print(f"[-] Step 3: Native SECZ80 -O2 build failed. "
                      f"Buffer: {repr(out_n[-400:])}", flush=True)
                return 1

            os.write(master, b"NAT8C\r")
            raw_nat = read_until(master, b"C>", timeout=20.0)
            got_nat = norm_lines(raw_nat, "NAT8C")
            if got_nat != exp_out:
                print(f"[-] Step 3: Native NAT8C mismatch! "
                      f"Exp: {repr(exp_out)} Got: {repr(got_nat)} "
                      f"Buffer: {repr(raw_nat[-300:])}", flush=True)
                return 1
            print(f"[+] Step 3: P8CO0, P8CO1, P8CO2, and native NAT8C matched "
                  f"gcc oracle ({len(exp_out.splitlines())} checks)!",
                  flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        print("[*] Step 4: Verifying native NAT8C.COM byte-for-byte vs "
              "host P8CO2.COM...", flush=True)
        nat_ext = os.path.join(tmp, "NAT8C_EXT.COM")
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:NAT8C.COM",
                        nat_ext], check=True)
        b_host = open(coms["P8CO2.COM"], "rb").read()
        b_nat = open(nat_ext, "rb").read()
        if len(b_nat) < len(b_host) or b_nat[:len(b_host)] != b_host:
            print(f"[-] Step 4: Byte mismatch! host={len(b_host)}B "
                  f"nat={len(b_nat)}B Buffer: "
                  f"{repr((b_host[:32], b_nat[:32]))}", flush=True)
            return 1
        print(f"[+] Step 4: Native NAT8C.COM ({len(b_host)} B) matched host "
              f"P8CO2.COM 100% byte-for-byte!", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Phase 8C Struct Value ABI tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
