#!/usr/bin/env python3
"""
tests/test_secz80_phase7b_o2.py - SECZ80 Phase 7B -O2 Speed Optimizer Suite

Validates on host Linux (sezcc -O1 vs -O2) and native RomWBW Z80 CP/M:
1. CCP headroom audit (>= 256 B) on SEZOPT.COM and SECZ80.COM.
2. Correctness of all -O2 transforms vs host gcc oracle:
   - Inlined (IX+d) local loads/stores, inlined __cz_scmp_k + single-branch
     signed <= / > folding, and direct LD (HL), imm8 / LD (IY+0..1), imm16.
   - PUSH BC / CALL __cz_mul16 / POP BC register-preserving multiply spills
     and 8-bit / 16-bit signed & unsigned __cz_mul16 fast-path edge cases.
   - for-loop step-block rotation (including nested loops, continue, break).
   - Direct assembly verification of -O2 codegen transforms in .asm output.
3. Native CP/M SECZ80 -O2 compilation on RomWBW and 100% byte-for-byte
   parity between native NAT7B.COM and host P7BO2.COM.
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

P7B_C = r'''
#include <stdio.h>

static unsigned char g_flags[260];
static int g_mat_a[6][6];
static int g_mat_b[6][6];

static int test_sieve_o2(void)
{
    int i, k, prime, count = 0;
    for (i = 0; i <= 255; i++) g_flags[i] = 1;
    for (i = 0; i <= 255; i++) {
        if (g_flags[i]) {
            prime = i + i + 3;
            k = i + prime;
            while (k <= 255) {
                g_flags[k] = 0;
                k += prime;
            }
            count++;
        }
    }
    return count;
}

static int test_mul_edge(int a, int b)
{
    return a * b;
}

static int test_mul_edges(void)
{
    int ok = 1;
    /* Verify 8-bit fast path (LHS<256, RHS<256) and 16-bit full path */
    if (test_mul_edge(0, 1234) != 0) ok = 0;
    if (test_mul_edge(1234, 0) != 0) ok = 0;
    if (test_mul_edge(1, 321) != 321) ok = 0;
    if (test_mul_edge(13, 19) != 247) ok = 0;
    if (test_mul_edge(255, 100) != 25500) ok = 0;
    if (test_mul_edge(300, 17) != 5100) ok = 0;
    if (test_mul_edge(17, 300) != 5100) ok = 0;
    if (test_mul_edge(300, 109) != 32700) ok = 0;
    if (test_mul_edge(-7, 13) != -91) ok = 0;
    if (test_mul_edge(13, -7) != -91) ok = 0;
    if (test_mul_edge(-300, 41) != -12300) ok = 0;
    return ok;
}

static int test_mul_matrix(void)
{
    register int i, j;
    int sum = 0;

    /* Leaf function: i in IY, j in BC -> PUSH BC / CALL __cz_mul16 / POP BC */
    for (i = 0; i < 6; i++) {
        for (j = 0; j < 6; j++) {
            g_mat_a[i][j] = (i * 7 + j * 11 + 1) & 15;
            g_mat_b[i][j] = (i * 5 - j * 13 + 3) & 15;
        }
    }
    for (i = 0; i < 6; i++) {
        for (j = 0; j < 6; j++) {
            sum += g_mat_a[i][j] * g_mat_b[j][i];
        }
    }
    return sum;
}

static int test_for_continue(int n)
{
    int i, acc = 0;
    for (i = 0; i <= n; i++) {
        if ((i & 1) == 0) continue;
        if (i > 15) break;
        acc += i * 3;
    }
    return acc;
}

static void store_ptr(int *p, int mode)
{
    if (mode == 0) *p = 0x1234;
    else *p = 0x5678;
}

int main(void)
{
    int sv = test_sieve_o2();
    int me = test_mul_edges();
    int mm = test_mul_matrix();
    int fc = test_for_continue(20);
    int v1 = 0, v2 = 0;
    store_ptr(&v1, 0);
    store_ptr(&v2, 1);
    printf("P7B %d %d %d %d %x %x\n", sv, me, mm, fc, v1, v2);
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
    print("[*] Step 1: Auditing SEZOPT.COM and SECZ80.COM CCP headroom "
          "(>= 256 B)...", flush=True)
    for name in ("SEZOPT.COM", "SECZ80.COM"):
        path = os.path.join(REPO_ROOT, name)
        res = check_ccp.audit_ccp_headroom(path)
        if res["status"] != "PASS" or res["ccp_headroom"] < 256:
            print(f"[-] Step 1: {name} headroom failed: {res['status']} "
                  f"(+{res['ccp_headroom']} B).", flush=True)
            return 1
    opt_hr = check_ccp.audit_ccp_headroom(
        os.path.join(REPO_ROOT, "SEZOPT.COM"))["ccp_headroom"]
    drv_hr = check_ccp.audit_ccp_headroom(
        os.path.join(REPO_ROOT, "SECZ80.COM"))["ccp_headroom"]
    print(f"[+] Step 1: SEZOPT.COM (+{opt_hr} B) and SECZ80.COM (+{drv_hr} B) "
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

    with tempfile.TemporaryDirectory(prefix="cz80_p7b_") as tmp:
        print("[*] Step 2: Compiling P7B.C with gcc oracle and sezcc "
              "(-O1 / -O2) and auditing -O2 assembly...", flush=True)
        src_p = os.path.join(tmp, "P7B.C")
        gcc_bin = os.path.join(tmp, "p7b_gcc")
        com1 = os.path.join(tmp, "P7BO1.COM")
        com2 = os.path.join(tmp, "P7BO2.COM")
        asm2 = os.path.join(tmp, "P7B.asm")
        with open(src_p, "w", encoding="ascii") as fp:
            fp.write(P7B_C)

        r_gcc = subprocess.run(
            ["cc", "-x", "c", "-std=c89", "-Wall", "-Wextra",
             "-o", gcc_bin, src_p], capture_output=True, text=True)
        if r_gcc.returncode != 0:
            print(f"[-] Step 2: gcc oracle failed. "
                  f"Buffer: {repr(r_gcc.stderr)}", flush=True)
            return 1
        exp_out = subprocess.run(
            [gcc_bin], capture_output=True, text=True, check=True
        ).stdout.strip()

        for opt, out_c, extra in (("-O1", com1, []),
                                  ("-O2", com2, ["-k"])):
            r = subprocess.run(
                [sezcc, opt] + extra + ["-I", inc_dir, "-L", lib_dir,
                                        "-o", out_c, src_p],
                capture_output=True, text=True)
            if r.returncode != 0:
                print(f"[-] Step 2: sezcc {opt} failed. "
                      f"Buffer: {repr((r.stdout + r.stderr)[-400:])}",
                      flush=True)
                return 1

        asm_txt = open(asm2, "r", encoding="ascii").read()
        for bad in ("\tCALL\t__cz_ldix\n", "\tCALL\t__cz_stix\n",
                    "\tCALL\t__cz_scmp_k\n", "\tCALL\t__cz_ent_ix"):
            if bad in asm_txt:
                print(f"[-] Step 2: -O2 failed to inline {repr(bad)}.",
                      flush=True)
                return 1
        for good in ("\tLD\t(HL), 000H", "\tPUSH\tBC\n\tCALL\t__cz_mul16"):
            if good not in asm_txt:
                print(f"[-] Step 2: Expected -O2 pattern missing: "
                      f"{repr(good)}.", flush=True)
                return 1
        print(f"[+] Step 2: gcc oracle ({exp_out}); P7BO1="
              f"{os.path.getsize(com1)}B, P7BO2={os.path.getsize(com2)}B; "
              f"-O2 assembly transforms verified.", flush=True)

        print("[*] Step 3: Staging binaries, source, and SECZ80 toolchain "
              "onto workspace disk...", flush=True)
        cpm_src = os.path.join(tmp, "CPM_P7B.C")
        with open(cpm_src, "wb") as fp:
            fp.write(to_cpm_crlf(P7B_C))
        inject = [
            (com1, "P7BO1.COM"),
            (com2, "P7BO2.COM"),
            (cpm_src, "P7B.C"),
            (crt0_obj, "CRT0.OBJ"),
            (libc_lib, "LIBC.LIB"),
        ]
        hp = os.path.join(tmp, "STDIO.H")
        with open(os.path.join(inc_dir, "stdio.h"), "r", encoding="ascii") as f:
            with open(hp, "wb") as fo:
                fo.write(to_cpm_crlf(f.read()))
        inject.append((hp, "STDIO.H"))
        for tool in ("SECZ80.COM", "SEZP1.COM", "SEZCG.COM", "SEZOPT.COM",
                     "SEZAS.COM", "SEZLD.COM"):
            inject.append((os.path.join(REPO_ROOT, tool), tool))

        for stale in ("NAT7B.COM", "P7B.OBJ"):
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

        print("[*] Step 4: Executing P7BO1, P7BO2, and native SECZ80 -O2 "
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

            for cmd in ("P7BO1", "P7BO2"):
                os.write(master, f"{cmd}\r".encode("ascii"))
                raw = read_until(master, b"C>", timeout=20.0)
                got = norm_lines(raw, cmd)
                if got != exp_out:
                    print(f"[-] Step 4: {cmd} mismatch! Expected={exp_out} "
                          f"Got={repr(got)} Buffer: {repr(raw[-300:])}",
                          flush=True)
                    return 1

            os.write(master, b"SECZ80 -O2 -T A: -O NAT7B.COM P7B.C\r")
            out_n = read_until(master, b"SEZLD: OK -> NAT7B.COM",
                               timeout=120.0)
            out_n += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> NAT7B.COM" not in out_n:
                print(f"[-] Step 4: Native SECZ80 -O2 build failed. "
                      f"Buffer: {repr(out_n[-400:])}", flush=True)
                return 1

            os.write(master, b"NAT7B\r")
            raw_nat = read_until(master, b"C>", timeout=20.0)
            got_nat = norm_lines(raw_nat, "NAT7B")
            if got_nat != exp_out:
                print(f"[-] Step 4: Native NAT7B mismatch! "
                      f"Got={repr(got_nat)} Buffer: {repr(raw_nat[-300:])}",
                      flush=True)
                return 1
            print(f"[+] Step 4: P7BO1, P7BO2, and native NAT7B all matched "
                  f"oracle ({exp_out})!", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        print("[*] Step 5: Verifying native NAT7B.COM byte-for-byte vs "
              "host P7BO2.COM...", flush=True)
        nat_ext = os.path.join(tmp, "NAT7B_EXT.COM")
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:NAT7B.COM",
                        nat_ext], check=True)
        with open(com2, "rb") as fh, open(nat_ext, "rb") as fn:
            b_host = fh.read()
            b_nat = fn.read()
        if len(b_nat) < len(b_host) or b_nat[:len(b_host)] != b_host:
            print(f"[-] Step 5: Byte mismatch! host={len(b_host)}B "
                  f"nat={len(b_nat)}B", flush=True)
            return 1
        print(f"[+] Step 5: Native NAT7B.COM ({len(b_host)} B) matched "
              f"host P7BO2.COM 100% byte-for-byte!", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Phase 7B -O2 Speed Optimizer tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
