#!/usr/bin/env python3
"""
tests/test_secz80_phase10_opt.py - SECZ80 Phase 10 Codegen & Optimizer Suite

Validates on host Linux (sezcc -O0/-O1/-O2) and native RomWBW Z80 CP/M:
1. CCP headroom audit (>= 256 B) on SEZCG.COM and SEZOPT.COM.
2. Differential correctness vs host gcc oracle across -O0, -O1, -O2:
   - Factored shift-add constant multiplies (*11, *13, *14, *15, *20, *24,
     *40, *48, *80, *120, *128, *256) inlined without __cz_mul16.
   - Dual IY+BC register allocation in functions with 32-bit long locals.
   - Single-branch signed/unsigned <= and > constant compares including
     <= -1 / > -1 (BIT 7, H) and 32767 / 65535U boundary cases.
   - -O2 peepholes: LD (IX+d), imm8; EX DE, HL / PUSH HL -> PUSH DE;
     live-DE immediate pointer/struct stores (Dhrystone pattern); and
     stde16 EX DE, HL / LD (HL), E / INC HL / LD (HL), D folding.
3. Native CP/M SECZ80 -O2 compilation on RomWBW and 100% byte-for-byte
   parity between native NAT10.COM and host P10O2.COM.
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

P10_C = r'''
#include <stdio.h>

static unsigned char g_flags[130];
static int g_arr[16];

struct Node {
    struct Node *next;
    int a;
    int b;
    int c;
};

static struct Node g_n1, g_n2;

static int test_mul_const(int x)
{
    int s = 0;
    s += x * 11;
    s += x * 13;
    s += x * 14;
    s += x * 15;
    s += x * 20;
    s += x * 24;
    s += x * 40;
    s += x * 48;
    s += x * 80;
    s += x * 120;
    s += x * 128;
    s += x * 256;
    return s;
}

static long test_bc_long(int lim)
{
    int i, k, prime;
    long acc = 0L;
    for (i = 0; i <= lim; i++) g_flags[i] = 1;
    for (i = 0; i <= lim; i++) {
        if (g_flags[i]) {
            prime = i + i + 3;
            k = i + prime;
            while (k <= lim) {
                g_flags[k] = 0;
                k += prime;
            }
            acc += (long)prime;
        }
    }
    return acc;
}

static int test_cmp_signed(void)
{
    static int svals[8] = { -32768, -2, -1, 0, 1, 100, 32766, 32767 };
    int i, m = 0;
    for (i = 0; i < 8; i++) {
        int x = svals[i];
        if (x < 0) m += 1;
        if (x >= 0) m += 2;
        if (x <= -1) m += 1;
        if (x > -1) m += 2;
        if (x <= 0) m += 4;
        if (x > 0) m += 8;
        if (x <= 32767) m += 16;
        if (x > 32767) m += 32;
        if (x <= -32768) m += 64;
        if (x > -32768) m += 128;
    }
    return m;
}

static int test_cmp_unsigned(void)
{
    static unsigned int uvals[6] = { 0U, 1U, 100U, 32768U, 65534U, 65535U };
    int i, m = 0;
    for (i = 0; i < 6; i++) {
        unsigned int u = uvals[i];
        if (u <= 0U) m += 256;
        if (u > 0U) m += 512;
        if (u <= 65535U) m += 1024;
        if (u > 65535U) m += 2048;
    }
    return m;
}

static int test_ptr_stores(struct Node *p, int idx, int val)
{
    int local_z = 1;
    int sum = 0;
    if (idx > 0) local_z = 0x0443;
    p->a = 0x1234;
    p->b = 40;
    p->next->a = 5;
    p->next->b = 0x1678;
    p->next->c = val;
    g_arr[idx] = val + 3;
    g_arr[idx + 1] = 0x0222;
    sum = local_z + p->a + p->b + p->next->a + p->next->b + p->next->c;
    sum += g_arr[idx] + g_arr[idx + 1];
    return sum;
}

int main(void)
{
    int m1 = test_mul_const(3);
    int m2 = test_mul_const(-5);
    long bl = test_bc_long(120);
    int cb = test_cmp_signed() + test_cmp_unsigned();
    int ps;
    g_n1.next = &g_n2;
    g_n2.next = &g_n1;
    ps = test_ptr_stores(&g_n1, 4, 77);
    printf("P10 %d %d %ld %d %d\n", m1, m2, bl, cb, ps);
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


def extract_func_asm(asm_txt: str, label: str) -> str:
    marker = f"{label}:\n"
    pos = asm_txt.find(marker)
    if pos < 0:
        return ""
    rest = asm_txt[pos + len(marker):]
    lines = []
    for ln in rest.splitlines():
        if ln and not ln.startswith("\t") and not ln.startswith(" ") \
                and not ln.startswith("_L") and not ln.startswith(";"):
            break
        lines.append(ln)
    return "\n".join(lines)


def main() -> int:
    t0 = time.monotonic()
    print("[*] Step 1: Auditing SEZCG.COM and SEZOPT.COM CCP headroom "
          "(>= 256 B)...", flush=True)
    hrs = {}
    for name in ("SEZCG.COM", "SEZOPT.COM"):
        path = os.path.join(REPO_ROOT, name)
        res = check_ccp.audit_ccp_headroom(path)
        if res["status"] != "PASS" or res["ccp_headroom"] < 256:
            print(f"[-] Step 1: {name} headroom failed: {res['status']} "
                  f"(+{res['ccp_headroom']} B).", flush=True)
            return 1
        hrs[name] = res["ccp_headroom"]
    print(f"[+] Step 1: SEZCG.COM (+{hrs['SEZCG.COM']} B) and SEZOPT.COM "
          f"(+{hrs['SEZOPT.COM']} B) exceed 256 B CCP gate.", flush=True)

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

    with tempfile.TemporaryDirectory(prefix="cz80_p10_") as tmp:
        print("[*] Step 2: Compiling P10.C with gcc oracle and sezcc "
              "(-O0/-O1/-O2) and auditing -O2 assembly...", flush=True)
        src_p = os.path.join(tmp, "P10.C")
        gcc_bin = os.path.join(tmp, "p10_gcc")
        com0 = os.path.join(tmp, "P10O0.COM")
        com1 = os.path.join(tmp, "P10O1.COM")
        com2 = os.path.join(tmp, "P10O2.COM")
        asm2 = os.path.join(tmp, "P10.asm")
        with open(src_p, "w", encoding="ascii") as fp:
            fp.write(P10_C)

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

        for opt, out_c, extra in (("-O0", com0, []),
                                  ("-O1", com1, []),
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
        mul_fn = extract_func_asm(asm_txt, "_test_mul_const")
        if not mul_fn or "__cz_mul16" in mul_fn:
            print(f"[-] Step 2: Factored multiply not inlined in "
                  f"_test_mul_const. Buffer: {repr(mul_fn[-300:])}",
                  flush=True)
            return 1
        bcl_fn = extract_func_asm(asm_txt, "_test_bc_long")
        if "\tINC\tBC" not in bcl_fn or "\tPOP\tIY" not in bcl_fn:
            print(f"[-] Step 2: Dual IY+BC regalloc missing in _test_bc_long. "
                  f"Buffer: {repr(bcl_fn[:350])}", flush=True)
            return 1
        cmp_fn = extract_func_asm(asm_txt, "_test_cmp_signed")
        if "\tBIT\t7, H" not in cmp_fn or "\tLD\tDE, 08001H" not in cmp_fn:
            print(f"[-] Step 2: Single-branch compare fold missing in "
                  f"_test_cmp_signed. Buffer: {repr(cmp_fn[:350])}",
                  flush=True)
            return 1
        ptr_fn = extract_func_asm(asm_txt, "_test_ptr_stores")
        for pat in ("\tLD\t(IX-", "043H", "\tLD\t(HL), 034H", "\tLD\t(HL), E"):
            if pat not in ptr_fn:
                print(f"[-] Step 2: Expected Phase 10 pattern {repr(pat)} "
                      f"missing in _test_ptr_stores. "
                      f"Buffer: {repr(ptr_fn[:350])}", flush=True)
                return 1
        print(f"[+] Step 2: gcc oracle ({exp_out}); P10O0="
              f"{os.path.getsize(com0)}B, P10O1={os.path.getsize(com1)}B, "
              f"P10O2={os.path.getsize(com2)}B; Phase 10 asm verified.",
              flush=True)

        print("[*] Step 3: Staging binaries, source, and SECZ80 toolchain "
              "onto workspace disk...", flush=True)
        cpm_src = os.path.join(tmp, "CPM_P10.C")
        with open(cpm_src, "wb") as fp:
            fp.write(to_cpm_crlf(P10_C))
        inject = [
            (com0, "P10O0.COM"),
            (com1, "P10O1.COM"),
            (com2, "P10O2.COM"),
            (cpm_src, "P10.C"),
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

        for stale in ("NAT10.COM", "P10.OBJ"):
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

        print("[*] Step 4: Executing P10O0, P10O1, P10O2, and native "
              "SECZ80 -O2 build on RomWBW...", flush=True)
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

            for cmd in ("P10O0", "P10O1", "P10O2"):
                os.write(master, f"{cmd}\r".encode("ascii"))
                raw = read_until(master, b"C>", timeout=20.0)
                got = norm_lines(raw, cmd)
                if got != exp_out:
                    print(f"[-] Step 4: {cmd} mismatch! Expected={exp_out} "
                          f"Got={repr(got)} Buffer: {repr(raw[-300:])}",
                          flush=True)
                    return 1

            os.write(master, b"SECZ80 -O2 -T A: -O NAT10.COM P10.C\r")
            out_n = read_until(master, b"SEZLD: OK -> NAT10.COM",
                               timeout=120.0)
            out_n += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> NAT10.COM" not in out_n:
                print(f"[-] Step 4: Native SECZ80 -O2 build failed. "
                      f"Buffer: {repr(out_n[-400:])}", flush=True)
                return 1

            os.write(master, b"NAT10\r")
            raw_nat = read_until(master, b"C>", timeout=20.0)
            got_nat = norm_lines(raw_nat, "NAT10")
            if got_nat != exp_out:
                print(f"[-] Step 4: Native NAT10 mismatch! "
                      f"Got={repr(got_nat)} Buffer: {repr(raw_nat[-300:])}",
                      flush=True)
                return 1
            print(f"[+] Step 4: P10O0, P10O1, P10O2, and native NAT10 all "
                  f"matched oracle ({exp_out})!", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        print("[*] Step 5: Verifying native NAT10.COM byte-for-byte vs "
              "host P10O2.COM...", flush=True)
        nat_ext = os.path.join(tmp, "NAT10_EXT.COM")
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:NAT10.COM",
                        nat_ext], check=True)
        with open(com2, "rb") as fh, open(nat_ext, "rb") as fn:
            b_host = fh.read()
            b_nat = fn.read()
        if len(b_nat) < len(b_host) or b_nat[:len(b_host)] != b_host:
            print(f"[-] Step 5: Byte mismatch! host={len(b_host)}B "
                  f"nat={len(b_nat)}B", flush=True)
            return 1
        print(f"[+] Step 5: Native NAT10.COM ({len(b_host)} B) matched "
              f"host P10O2.COM 100% byte-for-byte!", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Phase 10 Codegen & Optimizer tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
