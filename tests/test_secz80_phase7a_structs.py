#!/usr/bin/env python3
"""
tests/test_secz80_phase7a_structs.py - SECZ80 Phase 7A Struct Extensions Suite

Validates on host Linux (sezcc -O0 / -O1) and native RomWBW Z80 CP/M:
1. CCP headroom audit (>= 256 B) on SEZP1.COM and SEZCG.COM.
2. Whole-struct and whole-union value assignment: global, local, pointer
   (*p1 = *p2), array element, nested sub-struct, chained (a = b = c),
   ternary (c ? a : b), local copy init (Struct x = y), self-assign, and
   BC register-variable preservation across LDIR copies.
3. Inline named nested struct/union declarations (unmodified Dhrystone
   Rec_Type layout + *Ptr_Val_Par = *Ptr_Glob).
4. Anonymous nested struct/union declarations (multi-level nesting, direct
   member promotion, static/local brace initialization, and struct copy).
5. Native CP/M SECZ80.COM compilation and 100% byte-for-byte parity vs host.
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

P7A_C = r'''
#include <stdio.h>
#include <string.h>

typedef struct {
    int x;
    int y;
    char tag[6];
} Point;

typedef union {
    long lv;
    unsigned char b[4];
} Word4;

typedef struct {
    int id;
    Point pt;
    int flags;
} Node;

/* Unmodified Dhrystone-style nested inline union/struct record */
typedef enum { Ident_1, Ident_2, Ident_3 } EnumT;
typedef struct record {
    struct record *Ptr_Comp;
    EnumT Discr;
    union {
        struct {
            EnumT Enum_Comp;
            int Int_Comp;
            char Str_Comp[16];
        } var_1;
        struct {
            EnumT E_Comp_2;
            char Str_2_Comp[16];
        } var_2;
        struct {
            char Ch_1_Comp;
            char Ch_2_Comp;
        } var_3;
    } variant;
} Rec_Type, *Rec_Pointer;

/* Multi-level anonymous nested union & struct */
typedef struct {
    short hdr;
    union {
        unsigned char raw[4];
        struct {
            unsigned char b0;
            unsigned char b1;
            unsigned short hi_w;
        };
    };
    short crc;
} Packet;

static Point g_p1 = { 10, 20, "ALPHA" };
static Point g_p2;
static Point g_arr[3] = {
    { 1, 2, "ONE" },
    { 3, 4, "TWO" },
    { 5, 6, "THREE" }
};
static Word4 g_u1 = { 0x12345678L };
static Word4 g_u2;
static Rec_Type g_rec_a, g_rec_b;
static Packet g_pkt_init = { 77, { 1, 2, 3, 4 }, 999 };

static int test_basic_copy(void)
{
    int ok = 1;
    Point copy = g_p1;

    g_p2 = g_p1;
    if (g_p2.x != 10 || g_p2.y != 20 || strcmp(g_p2.tag, "ALPHA") != 0) ok = 0;
    if (copy.x != 10 || copy.y != 20 || strcmp(copy.tag, "ALPHA") != 0) ok = 0;
    return ok;
}

static int test_chain_union(void)
{
    int ok = 1;
    Point a, b, c;
    Word4 lu = g_u1;

    /* Chained struct assignment & member access on result */
    a = b = g_arr[2];
    if (a.x != 5 || b.y != 6 || strcmp(a.tag, "THREE") != 0) ok = 0;
    if ((c = g_arr[1]).x != 3 || c.y != 4) ok = 0;

    /* Ternary struct rvalue & self-assign */
    b = (a.x == 5 ? g_arr[0] : g_arr[2]);
    if (b.x != 1 || strcmp(b.tag, "ONE") != 0) ok = 0;
    b = b;
    if (b.x != 1 || b.y != 2) ok = 0;

    /* Whole-union copy */
    g_u2 = lu;
    if (g_u2.b[0] != 0x78 || g_u2.b[3] != 0x12) ok = 0;
    return ok;
}

static int test_ptr_and_reg(void)
{
    int ok = 1;
    register int i;
    int acc = 0;
    Node n1 = { 100, { 11, 22, "SUB1" }, 7 };
    Node n2;
    Node *pn1 = &n1;
    Node *pn2 = &n2;

    /* Register var BC must survive LDIR inside loop */
    for (i = 0; i < 4; i++) {
        *pn2 = *pn1;
        acc += i + pn2->pt.x;
    }
    if (acc != 6 + 44) ok = 0;
    if (n2.id != 100 || n2.pt.y != 22 || n2.flags != 7) ok = 0;
    if (strcmp(n2.pt.tag, "SUB1") != 0) ok = 0;

    /* Nested sub-struct copy & array element copy */
    n2.pt = g_arr[1];
    if (n2.pt.x != 3 || n2.pt.y != 4 || strcmp(n2.pt.tag, "TWO") != 0) ok = 0;
    g_arr[0] = g_arr[2];
    if (g_arr[0].x != 5 || strcmp(g_arr[0].tag, "THREE") != 0) ok = 0;
    return ok;
}

static int test_dhry_record(void)
{
    int ok = 1;
    Rec_Pointer p1 = &g_rec_a;
    Rec_Pointer p2 = &g_rec_b;

    p1->Ptr_Comp = p2;
    p1->Discr = Ident_1;
    p1->variant.var_1.Enum_Comp = Ident_3;
    p1->variant.var_1.Int_Comp = 42;
    strcpy(p1->variant.var_1.Str_Comp, "DHRY_STRUCT");

    /* Exact Dhrystone Proc_1 struct assignment */
    *p2 = *p1;
    if (p2->Ptr_Comp != p2 || p2->Discr != Ident_1) ok = 0;
    if (p2->variant.var_1.Enum_Comp != Ident_3) ok = 0;
    if (p2->variant.var_1.Int_Comp != 42) ok = 0;
    if (strcmp(p2->variant.var_1.Str_Comp, "DHRY_STRUCT") != 0) ok = 0;

    /* Alternate union branch */
    p2->variant.var_3.Ch_1_Comp = 'A';
    p2->variant.var_3.Ch_2_Comp = 'Z';
    if (p2->variant.var_3.Ch_1_Comp != 'A' ||
        p2->variant.var_3.Ch_2_Comp != 'Z') ok = 0;
    return ok;
}

static int test_anon_nested(void)
{
    int ok = 1;
    Packet lp = { 55, { 0x44, 0x33, 0x22, 0x11 }, 888 };
    Packet dst;

    if (g_pkt_init.hdr != 77 || g_pkt_init.crc != 999) ok = 0;
    if (g_pkt_init.b0 != 1 || g_pkt_init.b1 != 2 ||
        g_pkt_init.hi_w != 0x0403) ok = 0;

    if (lp.hdr != 55 || lp.crc != 888) ok = 0;
    if (lp.b0 != 0x44 || lp.b1 != 0x33 || lp.hi_w != 0x1122) ok = 0;

    lp.b0 = 0xAA;
    lp.hi_w = 0x5566;
    dst = lp;
    if (dst.hdr != 55 || dst.b0 != 0xAA || dst.b1 != 0x33 ||
        dst.hi_w != 0x5566 || dst.raw[0] != 0xAA || dst.crc != 888) ok = 0;
    return ok;
}

int main(void)
{
    int ok = test_basic_copy() && test_chain_union() && test_ptr_and_reg() &&
             test_dhry_record() && test_anon_nested();
    puts(ok ? "P7A_ALL_PASS" : "P7A_FAIL");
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
    print("[*] Step 1: Auditing SEZP1.COM and SEZCG.COM CCP headroom "
          "(>= 256 B)...", flush=True)
    for name in ("SEZP1.COM", "SEZCG.COM"):
        path = os.path.join(REPO_ROOT, name)
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing binary {path}.", flush=True)
            return 1
        res = check_ccp.audit_ccp_headroom(path)
        if res["status"] != "PASS" or res["ccp_headroom"] < 256:
            print(f"[-] Step 1: {name} headroom failed: {res['status']} "
                  f"(+{res['ccp_headroom']} B).", flush=True)
            return 1
    p1_hr = check_ccp.audit_ccp_headroom(
        os.path.join(REPO_ROOT, "SEZP1.COM"))["ccp_headroom"]
    cg_hr = check_ccp.audit_ccp_headroom(
        os.path.join(REPO_ROOT, "SEZCG.COM"))["ccp_headroom"]
    print(f"[+] Step 1: SEZP1.COM (+{p1_hr} B) and SEZCG.COM (+{cg_hr} B) "
          f"exceed 256 B CCP gate.", flush=True)

    sezcc = os.path.join(REPO_ROOT, "sezcc")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    crt0_obj = os.path.join(lib_dir, "CRT0.OBJ")
    libc_lib = os.path.join(lib_dir, "LIBC.LIB")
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

    with tempfile.TemporaryDirectory(prefix="cz80_p7a_") as tmp:
        print("[*] Step 2: Compiling P7A.C with host gcc oracle and sezcc "
              "(-O0 / -O1)...", flush=True)
        src_p = os.path.join(tmp, "P7A.C")
        gcc_bin = os.path.join(tmp, "p7a_gcc")
        com0 = os.path.join(tmp, "P7AO0.COM")
        com1 = os.path.join(tmp, "P7AO1.COM")
        with open(src_p, "w", encoding="ascii") as fp:
            fp.write(P7A_C)

        r_gcc = subprocess.run(
            ["cc", "-x", "c", "-std=c11", "-Wall", "-Wextra",
             "-o", gcc_bin, src_p], capture_output=True, text=True)
        if r_gcc.returncode != 0:
            print(f"[-] Step 2: gcc oracle failed. "
                  f"Buffer: {repr(r_gcc.stderr)}", flush=True)
            return 1
        exp_out = subprocess.run(
            [gcc_bin], capture_output=True, text=True, check=True
        ).stdout.strip()
        if exp_out != "P7A_ALL_PASS":
            print(f"[-] Step 2: gcc oracle unexpected output. "
                  f"Buffer: {repr(exp_out)}", flush=True)
            return 1

        for opt, out_c in (("-O0", com0), ("-O1", com1)):
            r = subprocess.run(
                [sezcc, opt, "-I", inc_dir, "-L", lib_dir, "-o", out_c,
                 src_p], capture_output=True, text=True)
            if r.returncode != 0:
                print(f"[-] Step 2: sezcc {opt} failed. "
                      f"Buffer: {repr((r.stdout + r.stderr)[-400:])}",
                      flush=True)
                return 1
        print(f"[+] Step 2: gcc oracle PASS; P7AO0={os.path.getsize(com0)}B, "
              f"P7AO1={os.path.getsize(com1)}B.", flush=True)

        print("[*] Step 3: Injecting binaries, source, and SECZ80 toolchain "
              "onto workspace disk...", flush=True)
        cpm_src = os.path.join(tmp, "CPM_P7A.C")
        with open(cpm_src, "wb") as fp:
            fp.write(to_cpm_crlf(P7A_C))
        inject = [
            (com0, "P7AO0.COM"),
            (com1, "P7AO1.COM"),
            (cpm_src, "P7A.C"),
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

        for stale in ("NAT7A.COM", "P7A.OBJ"):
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

        print("[*] Step 4: Executing P7AO0, P7AO1, and native SECZ80.COM "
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

            for cmd in ("P7AO0", "P7AO1"):
                os.write(master, f"{cmd}\r".encode("ascii"))
                raw = read_until(master, b"C>", timeout=20.0)
                got = norm_lines(raw, cmd)
                if got != exp_out:
                    print(f"[-] Step 4: {cmd} mismatch! Expected={exp_out} "
                          f"Got={repr(got)} Buffer: {repr(raw[-300:])}",
                          flush=True)
                    return 1

            os.write(master, b"SECZ80 -O1 -T A: -O NAT7A.COM P7A.C\r")
            out_n = read_until(master, b"SEZLD: OK -> NAT7A.COM",
                               timeout=120.0)
            out_n += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> NAT7A.COM" not in out_n:
                print(f"[-] Step 4: Native SECZ80.COM build failed. "
                      f"Buffer: {repr(out_n[-400:])}", flush=True)
                return 1

            os.write(master, b"NAT7A\r")
            raw_nat = read_until(master, b"C>", timeout=20.0)
            got_nat = norm_lines(raw_nat, "NAT7A")
            if got_nat != exp_out:
                print(f"[-] Step 4: Native NAT7A mismatch! "
                      f"Got={repr(got_nat)} Buffer: {repr(raw_nat[-300:])}",
                      flush=True)
                return 1
            print("[+] Step 4: P7AO0, P7AO1, and native NAT7A all printed "
                  "P7A_ALL_PASS on RomWBW!", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        print("[*] Step 5: Verifying native NAT7A.COM byte-for-byte vs "
              "host P7AO1.COM...", flush=True)
        nat_ext = os.path.join(tmp, "NAT7A_EXT.COM")
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:NAT7A.COM",
                        nat_ext], check=True)
        with open(com1, "rb") as fh, open(nat_ext, "rb") as fn:
            b_host = fh.read()
            b_nat = fn.read()
        if len(b_nat) < len(b_host) or b_nat[:len(b_host)] != b_host:
            print(f"[-] Step 5: Byte mismatch! host={len(b_host)}B "
                  f"nat={len(b_nat)}B", flush=True)
            return 1
        print(f"[+] Step 5: Native NAT7A.COM ({len(b_host)} B) matched "
              f"host P7AO1.COM 100% byte-for-byte!", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Phase 7A Struct tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
