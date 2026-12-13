#!/usr/bin/env python3
"""
tests/test_secz80_bug_2_1_97.py - Phase 1 SEZP1/SEZCG & Bug 2.1.97 Test Suite

Validates:
1. check_ccp.py >= 256 B CCP headroom on both SEZP1.COM and SEZCG.COM.
2. Bug 2.1.97: Global/static array & nested struct brace initializers,
   zero-padded partial initializers, char[] string initializers, pointer
   arrays, and general sizeof(expr) / sizeof expr (including side-effect-free
   evaluation and sizeof in constant expressions).
3. Phase 1 C89 additions: function-local static arrays/structs, 2D arrays
   (a[R][C], a[][C] params, (*p)[C]), struct bitfields (signed/unsigned,
   anonymous padding, RMW/++/--/+=), and nested typedef declarators
   (multi-declarator, array typedefs, Vec[R], Vec *, fnptr typedefs).
4. Differential parity against host gcc (-O0 and -O1) plus 100% native
   CP/M compilation via SECZ80.COM (SEZP1 -> SEZCG -> SEZOPT -> SEZAS ->
   SEZLD) and byte-for-byte match against host sezcc -O1.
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
sys.path.insert(0, REPO_ROOT)
import check_ccp  # noqa: E402

BUG97_C = r'''#include <stdio.h>
#include <string.h>

typedef struct Pt {
    int x;
    int y;
} Pt, *PPt;

typedef struct Rect {
    Pt tl;
    Pt br;
    char tag[4];
} Rect;

typedef union U16 {
    unsigned int u;
    unsigned char b[2];
} U16;

typedef struct Bits {
    unsigned int a : 3;
    unsigned int : 2;
    unsigned int b : 5;
    int c : 6;
    unsigned int d : 4;
} Bits;

typedef int Vec3[3];
typedef Vec3 *PVec3;
typedef int (*BinOp)(int, int);
typedef int *IntPtr;
typedef IntPtr *IntPtrPtr;

static int op_add(int a, int b) { return a + b; }
static int op_mul(int a, int b) { return a * b; }

/* Bug 2.1.97: Global brace initializers (arrays, strings, ptrs, structs) */
int g_tbl[3] = { 10, 20, 30 };
int g_auto[] = { 1, 2, 3, 4 };
int g_cnt = sizeof(g_auto) / sizeof(g_auto[0]);
int g_pad[5] = { 7, 8, };
char g_lut[] = { 5, 10, 15 };
long g_big[] = { 100000L, -50000L };
char g_msg[] = "Hello";
char g_fix[8] = "Hi";
char g_exact[3] = "ABC";
const char *g_strs[] = { "one", "two", "three" };
int *g_ptrs[] = { &g_tbl[0], &g_tbl[2], 0 };

Rect g_rect = { { 1, 2 }, { 30, 40 }, "BOX" };
Rect g_flat = { 5, 6, 7, 8, "FLT" };
Pt g_pts[] = { { 10, 20 }, { 30, 40 }, { 50 } };
U16 g_u = { 0x1234 };

/* Multi-dimensional arrays */
int g_mat[][3] = { { 1, 2, 3 }, { 4, 5, 6 } };
int g_mat2[2][3] = { 10, 20, 30, 40 };
char g_names[3][6] = { "cat", "dog", "bird" };

/* Bitfields */
Bits g_bf = { 5, 19, -7, 11 };

/* Nested typedefs */
Vec3 g_vec = { 2, 4, 6 };
Vec3 g_grid[2] = { { 11, 12, 13 }, { 21, 22, 23 } };
BinOp g_ops[] = { op_add, op_mul };

static int sum_mat(int m[][3], int rows)
{
    int r, c, s = 0;
    for (r = 0; r < rows; r++) {
        for (c = 0; c < 3; c++) s += m[r][c];
    }
    return s;
}

static int apply_op(BinOp fn, int a, int b)
{
    return fn(a, b);
}

static int loc_static_a(void)
{
    static int tbl[] = { 10, 20, 30 };
    static Pt p = { 3, 4 };
    static const char s[] = "STAT";
    tbl[1] += 5;
    p.x += 1;
    return tbl[1] + p.x + (int)sizeof(s) + (int)sizeof(tbl);
}

static int loc_static_b(void)
{
    static int tbl[] = { 1, 2 };
    tbl[0] += 10;
    return tbl[0] + tbl[1];
}

static int test_glob_arr(void)
{
    int ok = 1;

    /* 1a. Global numeric arrays & padding */
    if (g_tbl[0] != 10 || g_tbl[2] != 30) ok = 0;
    if (g_cnt != 4 || g_auto[3] != 4) ok = 0;
    if (g_pad[0] != 7 || g_pad[1] != 8 || g_pad[2] != 0 || g_pad[4] != 0) {
        ok = 0;
    }
    if (g_lut[0] != 5 || g_lut[2] != 15) ok = 0;
    if (g_big[0] != 100000L || g_big[1] != -50000L) ok = 0;
    return ok;
}

static int test_glob_str(void)
{
    int ok = 1;

    /* 1b. Global char[], string arrays, pointer arrays */
    if (strcmp(g_msg, "Hello") != 0 || sizeof(g_msg) != 6) ok = 0;
    if (strcmp(g_fix, "Hi") != 0 || g_fix[7] != 0 || sizeof(g_fix) != 8) {
        ok = 0;
    }
    if (g_exact[0] != 'A' || g_exact[2] != 'C' || sizeof(g_exact) != 3) {
        ok = 0;
    }
    if (strcmp(g_strs[0], "one") != 0 || strcmp(g_strs[2], "three") != 0) {
        ok = 0;
    }
    if (*g_ptrs[0] != 10 || *g_ptrs[1] != 30 || g_ptrs[2] != 0) ok = 0;
    return ok;
}

static int test_glob_agg(void)
{
    int ok = 1;
    PPt pp = &g_pts[1];

    /* 2. Global nested structs, flat init, array of structs, union */
    if (g_rect.tl.x != 1 || g_rect.tl.y != 2 || g_rect.br.x != 30 ||
        g_rect.br.y != 40 || strcmp(g_rect.tag, "BOX") != 0) ok = 0;
    if (g_flat.tl.x != 5 || g_flat.br.y != 8 ||
        strcmp(g_flat.tag, "FLT") != 0) ok = 0;
    if (g_pts[0].y != 20 || pp->x != 30 || g_pts[2].x != 50 ||
        g_pts[2].y != 0) ok = 0;
    if (g_u.b[0] != 0x34 || g_u.b[1] != 0x12) ok = 0;
    return ok;
}

static int test_sizeof(void)
{
    int ok = 1;
    int side = 0;
    int *p = g_tbl;
    int x = 42;
    unsigned int sz1, sz2;

    /* 3. General sizeof(expr) & sizeof expr (side-effect-free) */
    sz1 = (unsigned int)sizeof(++side);
    sz2 = (unsigned int)sizeof g_tbl;
    if (side != 0 || sz1 != (unsigned int)sizeof(int)) ok = 0;
    if (sz2 != 3 * (unsigned int)sizeof(int)) ok = 0;
    if (sizeof(g_tbl[0]) != sizeof(int)) ok = 0;
    if (sizeof(*p) != sizeof(int)) ok = 0;
    if (sizeof *p != sizeof(int)) ok = 0;
    if (sizeof g_tbl[0] != sizeof(int)) ok = 0;
    if (sizeof(g_rect.tag) != 4 || sizeof(g_rect.tag[0]) != 1) ok = 0;
    if (sizeof(g_rect.tl) != sizeof(Pt)) ok = 0;
    if (sizeof("Hello") != 6 || sizeof "AB" != 3) ok = 0;
    if (sizeof(1L + 2) != sizeof(long)) ok = 0;
    if (sizeof((char)x) != 1) ok = 0;
    if (sizeof(int[4]) != 4 * sizeof(int)) ok = 0;
    if (sizeof(int[2][3]) != 6 * sizeof(int)) ok = 0;
    return ok;
}

static int test_mat(void)
{
    int ok = 1;
    int (*rp)[3] = g_mat;

    /* 4. Multi-dimensional arrays */
    if (sum_mat(g_mat, 2) != 21) ok = 0;
    if (g_mat2[0][2] != 30 || g_mat2[1][0] != 40 || g_mat2[1][1] != 0) ok = 0;
    if (rp[1][2] != 6) ok = 0;
    if (strcmp(g_names[0], "cat") != 0 || strcmp(g_names[2], "bird") != 0) {
        ok = 0;
    }
    if (sizeof(g_mat) != 6 * sizeof(int)) ok = 0;
    if (sizeof(g_mat[0]) != 3 * sizeof(int)) ok = 0;
    if (sizeof(g_mat[0][0]) != sizeof(int)) ok = 0;
    return ok;
}

static int test_bf1(void)
{
    int ok = 1;
    Bits *bfp = &g_bf;

    /* 5a. Bitfields: initial values, signed extension, truncation */
    if (g_bf.a != 5 || g_bf.b != 19 || g_bf.c != -7 || g_bf.d != 11) ok = 0;
    g_bf.a = 15;
    if (g_bf.a != 7 || g_bf.b != 19 || g_bf.c != -7) ok = 0;
    bfp->b += 3;
    bfp->c = -12;
    return ok;
}

static int test_bf2(void)
{
    int ok = 1;
    Bits *bfp = &g_bf;

    /* 5b. Bitfields: ->, ++, and signed increment */
    bfp->d++;
    if (g_bf.a != 7 || g_bf.b != 22 || g_bf.c != -12 || g_bf.d != 12) ok = 0;
    if (++g_bf.c != -11 || g_bf.c != -11) ok = 0;
    return ok;
}

static int test_td(void)
{
    int ok = 1;
    PVec3 pv = g_grid;
    int x = 42;
    IntPtr px = &x;
    IntPtrPtr ppx = &px;

    /* 6. Nested typedefs */
    if (sizeof(Vec3) != 3 * sizeof(int)) ok = 0;
    if (sizeof(g_grid) != 6 * sizeof(int)) ok = 0;
    if (g_vec[2] != 6 || g_grid[1][2] != 23 || pv[1][1] != 22) ok = 0;
    if (apply_op(g_ops[0], 3, 4) != 7 || apply_op(g_ops[1], 3, 4) != 12) {
        ok = 0;
    }
    if (**ppx != 42) ok = 0;
    return ok;
}

static int test_locals(void)
{
    int ok = 1;
    int l_arr[4] = { 100, 200 };
    int l_mat[2][2] = { { 9, 8 }, { 7, 6 } };
    Pt l_pt = { 33, 44 };

    /* 7. Function-local static arrays/structs & local aggregate inits */
    if (loc_static_a() != 25 + 4 + 5 + 3 * (int)sizeof(int)) ok = 0;
    if (loc_static_a() != 30 + 5 + 5 + 3 * (int)sizeof(int)) ok = 0;
    if (loc_static_b() != 13 || loc_static_b() != 23) ok = 0;
    if (l_arr[0] != 100 || l_arr[1] != 200 || l_arr[2] != 0 || l_arr[3] != 0) {
        ok = 0;
    }
    if (l_mat[0][0] != 9 || l_mat[1][1] != 6) ok = 0;
    if (l_pt.x != 33 || l_pt.y != 44) ok = 0;
    return ok;
}

int main(void)
{
    int ok = test_glob_arr() && test_glob_str() && test_glob_agg() &&
             test_sizeof() && test_mat() && test_bf1() &&
             test_bf2() && test_td() && test_locals();
    puts(ok ? "BUG97_ALL_PASS" : "BUG97_FAIL");
    return 0;
}
'''


def read_until(fd: int, marker: bytes, timeout: float = 30.0) -> bytes:
    buf = b""
    dl = time.monotonic() + timeout
    while time.monotonic() < dl:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                ch = os.read(fd, 4096)
                if not ch:
                    break
                buf += ch
                if marker in buf:
                    break
            except OSError:
                break
    return buf


def norm_lines(raw: bytes, echo_cmd: str) -> str:
    txt = raw.decode("latin1", errors="replace").replace("\r\n", "\n")
    txt = txt.replace("\r", "\n")
    out = []
    for ln in txt.split("\n"):
        s = ln.strip()
        if not s or s.upper() == echo_cmd.upper():
            continue
        if s.endswith(">") and len(s) <= 4:
            continue
        out.append(s)
    return "\n".join(out)


def to_cpm_crlf(src: str) -> bytes:
    return src.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


def main() -> int:
    t0 = time.monotonic()
    print("[*] Step 1: Auditing SEZP1.COM and SEZCG.COM CCP headroom "
          "(>= 256 B)...", flush=True)
    for name in ("SEZP1.COM", "SEZCG.COM"):
        path = os.path.join(REPO_ROOT, name)
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing binary {path}.", flush=True)
            return 1
        res = check_ccp.audit_ccp_headroom(path)
        if res["status"] != "PASS" or res["ccp_headroom"] < 256:
            print(f"[-] Step 1: {name} headroom check failed: "
                  f"{res['status']} (+{res['ccp_headroom']} B).", flush=True)
            return 1
    p1_hr = check_ccp.audit_ccp_headroom(
        os.path.join(REPO_ROOT, "SEZP1.COM"))["ccp_headroom"]
    cg_hr = check_ccp.audit_ccp_headroom(
        os.path.join(REPO_ROOT, "SEZCG.COM"))["ccp_headroom"]
    print(f"[+] Step 1: SEZP1.COM (+{p1_hr} B) and SEZCG.COM (+{cg_hr} B) "
          f"both exceed 256 B CCP headroom gate.", flush=True)

    secz80 = os.path.join(REPO_ROOT, "sezcc")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    crt0_obj = os.path.join(lib_dir, "CRT0.OBJ")
    libc_lib = os.path.join(lib_dir, "LIBC.LIB")
    emu = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "rc2014_emu", "rc2014"))
    rom = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "romwbw_src", "Binary",
        "RC2014_std.rom"))
    golden = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "romwbw_src", "Binary",
        "hd1k_combo.img"))
    cpmcp = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "romwbw_src", "Tools",
        "Linux", "cpmcp"))
    cpmrm = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "romwbw_src", "Tools",
        "Linux", "cpmrm"))
    img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    if not os.path.isfile(img):
        os.makedirs(os.path.dirname(img), exist_ok=True)
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)

    with tempfile.TemporaryDirectory(prefix="cz80_b97_") as tmp:
        print("[*] Step 2: Compiling BUG97.C with host gcc oracle and "
              "sezcc (-O0 / -O1)...", flush=True)
        src_p = os.path.join(tmp, "BUG97.C")
        gcc_bin = os.path.join(tmp, "bug97_gcc")
        com0 = os.path.join(tmp, "B97O0.COM")
        com1 = os.path.join(tmp, "B97O1.COM")
        with open(src_p, "w", encoding="ascii") as fp:
            fp.write(BUG97_C)

        r_gcc = subprocess.run(
            ["cc", "-x", "c", "-std=c89", "-fsigned-char", "-Wall", "-Wextra",
             "-o", gcc_bin, src_p], capture_output=True, text=True)
        if r_gcc.returncode != 0:
            print(f"[-] Step 2: gcc oracle failed. "
                  f"Buffer: {repr(r_gcc.stderr)}", flush=True)
            return 1
        exp_out = subprocess.run(
            [gcc_bin], capture_output=True, text=True, check=True
        ).stdout.strip()
        if exp_out != "BUG97_ALL_PASS":
            print(f"[-] Step 2: gcc oracle output unexpected: "
                  f"Buffer: {repr(exp_out)}", flush=True)
            return 1

        for opt, out_c in (("-O0", com0), ("-O1", com1)):
            r = subprocess.run(
                [secz80, opt, "-I", inc_dir, "-L", lib_dir, "-o", out_c,
                 src_p], capture_output=True, text=True)
            if r.returncode != 0:
                print(f"[-] Step 2: sezcc {opt} failed. "
                      f"Buffer: {repr((r.stdout + r.stderr)[-400:])}",
                      flush=True)
                return 1
        print(f"[+] Step 2: gcc oracle PASS; B97O0={os.path.getsize(com0)}B, "
              f"B97O1={os.path.getsize(com1)}B.", flush=True)

        print("[*] Step 3: Injecting binaries, sources, and SECZ80 toolchain "
              "onto workspace disk...", flush=True)
        cpm_src = os.path.join(tmp, "CPM_BUG97.C")
        with open(cpm_src, "wb") as fp:
            fp.write(to_cpm_crlf(BUG97_C))
        inject = [
            (com0, "B97O0.COM"),
            (com1, "B97O1.COM"),
            (cpm_src, "BUG97.C"),
            (crt0_obj, "CRT0.OBJ"),
            (libc_lib, "LIBC.LIB"),
        ]
        for hdr in ("stdio.h", "string.h"):
            hp = os.path.join(tmp, hdr.upper())
            with open(os.path.join(inc_dir, hdr), "r", encoding="ascii") as fi:
                with open(hp, "wb") as fo:
                    fo.write(to_cpm_crlf(fi.read()))
            inject.append((hp, hdr.upper()))
        for tool in ("SECZ80.COM", "SEZP1.COM", "SEZCG.COM", "SEZOPT.COM",
                     "SEZAS.COM", "SEZLD.COM"):
            inject.append((os.path.join(REPO_ROOT, tool), tool))

        for stale in ("NAT97.COM", "BUG97.OBJ"):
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

        print("[*] Step 4: Executing B97O0, B97O1, and native SECZ80.COM "
              "build on RomWBW...", flush=True)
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

            for cmd in ("B97O0", "B97O1"):
                os.write(master, f"{cmd}\r".encode("ascii"))
                raw = read_until(master, b"C>", timeout=20.0)
                got = norm_lines(raw, cmd)
                if got != exp_out:
                    print(f"[-] Step 4: {cmd} mismatch! Expected={exp_out} "
                          f"Got={repr(got)} Buffer: {repr(raw[-300:])}",
                          flush=True)
                    return 1

            os.write(master, b"SECZ80 -O1 -T A: -O NAT97.COM BUG97.C\r")
            out_n = read_until(master, b"SEZLD: OK -> NAT97.COM",
                               timeout=120.0)
            out_n += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> NAT97.COM" not in out_n:
                print(f"[-] Step 4: Native SECZ80.COM build failed. "
                      f"Buffer: {repr(out_n[-400:])}", flush=True)
                return 1

            os.write(master, b"NAT97\r")
            raw_nat = read_until(master, b"C>", timeout=20.0)
            got_nat = norm_lines(raw_nat, "NAT97")
            if got_nat != exp_out:
                print(f"[-] Step 4: Native NAT97 mismatch! "
                      f"Got={repr(got_nat)} Buffer: {repr(raw_nat[-300:])}",
                      flush=True)
                return 1
            print("[+] Step 4: B97O0, B97O1, and native NAT97 all printed "
                  "BUG97_ALL_PASS on RomWBW!", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        print("[*] Step 5: Verifying native NAT97.COM byte-for-byte vs "
              "host B97O1.COM...", flush=True)
        nat_ext = os.path.join(tmp, "NAT97_EXT.COM")
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:NAT97.COM",
                        nat_ext], check=True)
        with open(com1, "rb") as fh, open(nat_ext, "rb") as fn:
            b_host = fh.read()
            b_nat = fn.read()
        if len(b_nat) < len(b_host) or b_nat[:len(b_host)] != b_host:
            print(f"[-] Step 5: Byte mismatch! host={len(b_host)}B "
                  f"nat={len(b_nat)}B", flush=True)
            return 1
        print(f"[+] Step 5: Native NAT97.COM ({len(b_host)} B) matched "
              f"host B97O1.COM 100% byte-for-byte!", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Bug 2.1.97 & Phase 1 C89 tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
