#!/usr/bin/env python3
"""SECZ80 Phase 4 Regression & Verification Suite (Host + RomWBW CP/M).

Verifies:
1. Calling conventions: 16/32-bit __fastcall, 16/32-bit __callee, register
   locals in BC & IY (surviving LIBC/BDOS calls), and leaf IX frame elision.
2. Optimizing codegen & SEZOPT: 8-bit A/E/L paths with ANSI C promotion,
   strength reduction (including signed negative /2 and /4), dense switch
   jump tables, tail-call optimization, and common-tail cross-jumping.
3. Z180 mode (-mz180): exact MLT, TST, IN0, OUT0, and OTIMR opcode emission.
4. Section-level linker GC (--gc-sections vs --no-gc-sections) stripping dead
   user functions and unreferenced library pulls, plus sorted .MAP breakdown.
5. 100% host vs native CP/M SECZ80.COM byte-identical .COM output & execution.
"""

import os
import pty
import re
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import tty

P4CALL_C = r'''#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>

static int __fastcall leaf_sq(int x)
{
    return x * x;
}

static long __fastcall fc_add_l(long v)
{
    return v + 100000L;
}

static __callee int cal_mix(int a, int b, int c)
{
    return a * 3 + b * 2 - c;
}

static __callee long cal_sum32(long a, long b)
{
    return a + b;
}

static int loop_reg_calls(int n)
{
    register int i;
    int sum = 0;
    char tmp[16];
    for (i = 0; i < n; i++) {
        strcpy(tmp, "Ab12");
        if (strcmp(tmp, "Ab12") == 0) {
            sum += (int)strlen(tmp) + i;
        }
    }
    return sum;
}

static int leaf_two_regs(int n)
{
    register int i;
    register int acc = 0;
    for (i = 1; i <= n; i++) {
        acc += i;
    }
    return acc;
}

int main(void)
{
    int i, csum = 0;
    long l1, l2;
    char b1[24], b2[24];

    for (i = 0; i < 40; i++) {
        csum += cal_mix(i, 5, 2);
    }
    l1 = fc_add_l(23456L);
    l2 = cal_sum32(100000L, -34567L);

    strcpy(b1, "Hello");
    strcat(b1, "-Z80");
    memcpy(b2, b1, strlen(b1) + 1);
    memset(b2, 'X', 2);

    printf("CALL=%d,%d,%ld,%ld,%d,%d,%d,%c%c,%d,%ld\n",
           leaf_sq(9), csum, l1, l2,
           loop_reg_calls(10), leaf_two_regs(20),
           memcmp(b2, "XXllo", 5) == 0 && strchr(b1, '-') != NULL,
           (char)tolower('Q'), (char)toupper('m'),
           abs(-42) + atoi("108") + (isalpha('A') ? 1 : 0) +
           (isdigit('7') ? 2 : 0) + (isxdigit('f') ? 4 : 0),
           labs(-70000L) + atol("123456"));
    return 0;
}
'''

P4OPT_C = r'''#include <stdio.h>

static int sw_dense(int x)
{
    switch (x) {
    case 0: return 11;
    case 1: return 22;
    case 2: return 33;
    case 3: return 44;
    case 4: return 55;
    case 5: return 66;
    case 6: return 77;
    case 7: return 88;
    default: return -1;
    }
}

static int sw_neg(int x)
{
    switch (x) {
    case -3: return 30;
    case -2: return 20;
    case -1: return 10;
    case 0:  return 0;
    case 1:  return 100;
    case 2:  return 200;
    default: return 999;
    }
}

static int strength_test(int a, unsigned int u)
{
    int r = 0;
    r += a * 0 + a * 1 + a * 2 + a * 3 + a * 4 + a * 5;
    r += a * 6 + a * 7 + a * 8 + a * 9 + a * 10 + a * 12;
    r += (int)(u * 128U) + (int)((u & 7U) * 256U);
    r += (int)(u / 2U) + (int)(u / 4U) + (int)(u / 8U) + (int)(u / 16U);
    r += (int)(u / 128U) + (int)(u / 256U);
    r += (int)(u % 2U) + (int)(u % 8U) + (int)(u % 16U) + (int)(u % 256U);
    r += (a << 3) + (int)(u >> 2) + (int)(u >> 8);
    return r;
}

static int sdiv_test(int x)
{
    return (x / 2) * 10 + (x / 4);
}

static int u8_test(unsigned char a, unsigned char b)
{
    int res = a + b;
    unsigned char c = (unsigned char)(a & b);
    unsigned char d = (unsigned char)(a | b);
    unsigned char e = (unsigned char)(a ^ b);
    if (a > b) res += 1000;
    if (b < 120) res += 50;
    if (c == 64) res += 7;
    return res + (int)c + (int)d + (int)e;
}

static int g_tc_n;
static int g_tc_acc;

static int tail_step(void)
{
    if (g_tc_n <= 0) return g_tc_acc;
    g_tc_acc += g_tc_n;
    g_tc_n--;
    return tail_step();
}

static int cj_test(int k, int v)
{
    int r = 0;
    if (k == 1) {
        r = v + 10;
        r = r + 3;
        return r;
    }
    if (k == 2) {
        r = v + 10;
        r = r + 3;
        return r;
    }
    return v;
}

int main(void)
{
    int sw1 = sw_dense(0) + sw_dense(5) + sw_dense(7) + sw_dense(9);
    int sw2 = sw_neg(-3) + sw_neg(0) + sw_neg(2) + sw_neg(-5);
    int st = strength_test(3, 515U);
    int sd = sdiv_test(-7) * 2 + sdiv_test(-5) +
             sdiv_test(-1) + sdiv_test(7);
    int u8 = u8_test(200, 100);
    int cj = cj_test(1, 5) + cj_test(2, 5) + cj_test(3, 5);
    g_tc_n = 100;
    g_tc_acc = 0;
    printf("OPT=%d,%d,%d,%d,%d,%d,%d\n",
           sw1, sw2, st, sd, u8, tail_step(), cj);
    return 0;
}
'''

P4Z180_C = r'''#include <z180.h>

unsigned char g_zbuf[4] = { 1, 2, 3, 4 };

int z180_ops(int x, unsigned char a, unsigned char b)
{
    int r = x * 13 + (int)(a * b);
    int p = inp(0x40);
    if (x & 0x0F) {
        outp(0x41, (unsigned char)p);
    }
    z180_otimr(0x42, g_zbuf, 4);
    return r + p;
}

int main(void)
{
    return z180_ops(5, 6, 7);
}
'''

P4GC_C = r'''#include <stdio.h>
#include <stdlib.h>
#include <math.h>

static int cmp_int(const void *a, const void *b)
{
    return *(const int *)a - *(const int *)b;
}

int dead_helper_1(int n)
{
    int arr[4];
    arr[0] = n; arr[1] = 3; arr[2] = 1; arr[3] = 2;
    qsort(arr, 4, sizeof(int), cmp_int);
    return arr[0] + arr[3];
}

double dead_helper_2(double x)
{
    return sin(x) + cos(x) + (double)dead_helper_1(9);
}

int live_helper(int x)
{
    return x * 5 + 7;
}

int main(void)
{
    printf("GC=%d\n", live_helper(11));
    return 0;
}
'''


def read_until(fd, needle, timeout=15.0):
    buf = bytearray()
    end = time.time() + timeout
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if fd in r:
            try:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf.extend(chunk)
                if needle in buf:
                    return bytes(buf)
            except OSError:
                break
    return bytes(buf)


def find_tool(repo, rel_tools):
    cand1 = os.path.join(repo, rel_tools)
    if os.path.exists(cand1):
        return cand1
    parent_tools = os.path.join(os.path.dirname(os.path.dirname(repo)),
                                rel_tools)
    if os.path.exists(parent_tools):
        return parent_tools
    return cand1


def extract_tag_line(raw_bytes, prefix):
    txt = raw_bytes.decode("latin1", "replace")
    for ln in txt.splitlines():
        s = ln.strip()
        if s.startswith(prefix):
            return s
    return None


def main():
    t_start = time.monotonic()
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sezcc = os.path.join(repo, "sezcc")
    sezld = os.path.join(repo, "sezld")
    inc_dir = os.path.join(repo, "tools", "secz80", "include")
    lib_dir = os.path.join(repo, "tools", "secz80", "lib")
    emu = find_tool(repo, os.path.join("tools", "rc2014_emu", "rc2014"))
    rom = find_tool(repo, os.path.join("tools", "romwbw_src", "Binary",
                                       "RCZ80_std.rom"))
    golden = find_tool(repo, os.path.join("tools", "romwbw_src", "Binary",
                                          "hd1k_combo.img"))
    cpmcp = find_tool(repo, os.path.join("tools", "romwbw_src", "Tools",
                                         "Linux", "cpmcp"))
    cpmrm = find_tool(repo, os.path.join("tools", "romwbw_src", "Tools",
                                         "Linux", "cpmrm"))
    img = os.path.join(repo, "disks", "hd1k_combo.img")

    if not os.path.exists(img):
        os.makedirs(os.path.dirname(img), exist_ok=True)
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)

    tmp = tempfile.mkdtemp(prefix="secz80_p4_")
    try:
        # Step 1: Compile P4CALL & P4OPT and verify codegen asm properties
        print("[*] Step 1: Compiling P4CALL and P4OPT and auditing "
              "register/leaf/switch/tail/cross-jump codegen...", flush=True)
        sources = {
            "P4CALL": P4CALL_C,
            "P4OPT": P4OPT_C,
            "P4Z180": P4Z180_C,
            "P4GC": P4GC_C,
        }
        paths = {}
        for nm, src in sources.items():
            cp = os.path.join(tmp, f"{nm}.C")
            with open(cp, "w", encoding="utf-8") as fh:
                fh.write(src)
            paths[nm] = cp

        for nm in ("P4CALL", "P4OPT"):
            asm_p = os.path.join(tmp, f"{nm}.ASM")
            com_p = os.path.join(tmp, f"{nm}.COM")
            subprocess.run(
                [sezcc, "-O1", "-S", "-I", inc_dir, "-o", asm_p, paths[nm]],
                check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            subprocess.run(
                [sezcc, "-O1", "-m", "-I", inc_dir, "-L", lib_dir,
                 "-o", com_p, paths[nm]],
                check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            paths[f"{nm}_ASM"] = asm_p
            paths[f"{nm}_COM"] = com_p

        with open(paths["P4CALL_ASM"], "r", encoding="utf-8") as fh:
            call_asm = fh.read()
        m_sq = re.search(r"_leaf_sq:\n(.*?)\n\t\.SECTION", call_asm, re.S)
        if not m_sq or "PUSH\tIX" in m_sq.group(1):
            print(f"[-] Step 1: leaf_sq failed IX frame elision. "
                  f"Buffer: {repr(call_asm[:400])}", flush=True)
            return 1
        if "INC\tBC" not in call_asm or "INC\tIY" not in call_asm:
            print(f"[-] Step 1: Missing BC/IY register allocation in P4CALL. "
                  f"Buffer: {repr(call_asm[:600])}", flush=True)
            return 1

        with open(paths["P4OPT_ASM"], "r", encoding="utf-8") as fh:
            opt_asm = fh.read()
        for pat, desc in (
            ("\tJP\t(HL)\n", "dense switch jump table"),
            ("\tDW\t_L", "switch jump table DW entries"),
            ("\tJP\t_tail_step\n", "tail-call optimization"),
            ("_Lcj", "common-tail cross-jumping"),
        ):
            if pat not in opt_asm:
                print(f"[-] Step 1: Missing {desc} ({pat!r}) in P4OPT.ASM. "
                      f"Buffer: {repr(opt_asm[:600])}", flush=True)
                return 1
        m_st = re.search(r"_strength_test:\n(.*?)\n\t\.SECTION", opt_asm, re.S)
        if not m_st or "__cz_mul16" in m_st.group(1) or \
           "__cz_udiv16" in m_st.group(1):
            print(f"[-] Step 1: Strength reduction left runtime mul/div call. "
                  f"Buffer: {repr(m_st.group(1)[:400] if m_st else '')}",
                  flush=True)
            return 1
        print("[+] Step 1: Leaf IX elision, BC/IY alloc, jump tables, "
              "strength reduction, TCO, and cross-jumping verified.",
              flush=True)

        # Step 2: Verify Z180 (-mz180) MLT, TST, IN0, OUT0, OTIMR encoding
        print("[*] Step 2: Verifying -mz180 codegen and exact Z180 opcode "
              "bytes in SEZAS .OBJ...", flush=True)
        z180_asm_p = os.path.join(tmp, "P4Z180.ASM")
        z180_obj_p = os.path.join(tmp, "P4Z180.OBJ")
        subprocess.run(
            [sezcc, "-O1", "-mz180", "-S", "-I", inc_dir,
             "-o", z180_asm_p, paths["P4Z180"]],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        subprocess.run(
            [sezcc, "-O1", "-mz180", "-c", "-I", inc_dir,
             "-o", z180_obj_p, paths["P4Z180"]],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        with open(z180_asm_p, "r", encoding="utf-8") as fh:
            z180_asm = fh.read()
        for mn in ("MLT\t", "TST\t00FH", "IN0\tL, (040H)",
                   "OUT0\t(041H), A", "OTIMR"):
            if mn not in z180_asm:
                print(f"[-] Step 2: Missing Z180 mnemonic {mn!r}. "
                      f"Buffer: {repr(z180_asm[:600])}", flush=True)
                return 1
        with open(z180_obj_p, "rb") as fh:
            obj_raw = fh.read()
        flags, csz = struct.unpack("<HH", obj_raw[4:8])
        code_bytes = obj_raw[16 : 16 + csz]
        if not (flags & 0x0001):
            print(f"[-] Step 2: CZ_FLG_Z180 missing in flags={flags:#x}.",
                  flush=True)
            return 1
        for seq, desc in (
            (b"\xED\x5C", "MLT DE"),
            (b"\xED\x6C", "MLT HL"),
            (b"\xED\x64\x0F", "TST 0FH"),
            (b"\xED\x28\x40", "IN0 L,(40H)"),
            (b"\xED\x39\x41", "OUT0 (41H),A"),
            (b"\xED\x93", "OTIMR"),
        ):
            if seq not in code_bytes:
                print(f"[-] Step 2: Missing Z180 {desc} ({seq.hex()}). "
                      f"Buffer: {code_bytes.hex()[:200]}", flush=True)
                return 1
        print("[+] Step 2: Z180 MLT, TST, IN0, OUT0, and OTIMR assembly and "
              "machine-code bytes verified.", flush=True)

        # Step 3: Verify --gc-sections vs --no-gc-sections and sorted .MAP
        print("[*] Step 3: Verifying SEZLD --gc-sections dead-function GC "
              "and sorted .MAP size breakdown...", flush=True)
        gc_obj = os.path.join(tmp, "P4GC.OBJ")
        gc_com = os.path.join(tmp, "P4GC.COM")
        nogc_com = os.path.join(tmp, "P4NOGC.COM")
        subprocess.run(
            [sezcc, "-O1", "-c", "-I", inc_dir, "-o", gc_obj, paths["P4GC"]],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        crt0 = os.path.join(lib_dir, "CRT0.OBJ")
        libc = os.path.join(lib_dir, "LIBC.LIB")
        subprocess.run(
            [sezld, "-m", "--gc-sections", "-o", gc_com, crt0, gc_obj, libc],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        subprocess.run(
            [sezld, "-m", "--no-gc-sections", "-o", nogc_com,
             crt0, gc_obj, libc],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        sz_gc = os.path.getsize(gc_com)
        sz_nogc = os.path.getsize(nogc_com)
        if sz_nogc - sz_gc < 1500:
            print(f"[-] Step 3: Expected >=1500B GC savings, got "
                  f"gc={sz_gc}B nogc={sz_nogc}B.", flush=True)
            return 1
        with open(os.path.join(tmp, "P4GC.MAP"), "r", encoding="utf-8") as fh:
            gc_map = fh.read()
        with open(os.path.join(tmp, "P4NOGC.MAP"), "r", encoding="utf-8") as fh:
            nogc_map = fh.read()
        for dead_sym in ("_dead_helper_1", "_dead_helper_2", "_qsort", "_sin"):
            if dead_sym in gc_map:
                print(f"[-] Step 3: Dead symbol {dead_sym} leaked into "
                      f"GC map. Buffer: {repr(gc_map[:500])}", flush=True)
                return 1
            if dead_sym not in nogc_map:
                print(f"[-] Step 3: Expected {dead_sym} in --no-gc-sections "
                      f"map. Buffer: {repr(nogc_map[:500])}", flush=True)
                return 1
        if "; GC " not in gc_map or "; SEC   ORG   SIZE" not in gc_map:
            print(f"[-] Step 3: Missing section/GC summary in P4GC.MAP. "
                  f"Buffer: {repr(gc_map[:400])}", flush=True)
            return 1
        addrs = []
        for ln in gc_map.splitlines():
            m = re.match(r"^([0-9A-F]{4}) (CODE|DATA|BSS |ABS ) +(\d+) (\S+)",
                         ln)
            if m:
                addrs.append(int(m.group(1), 16))
        if len(addrs) < 4 or addrs != sorted(addrs):
            print(f"[-] Step 3: P4GC.MAP symbols not sorted ascending: "
                  f"{addrs}", flush=True)
            return 1
        paths["P4GC_COM"] = gc_com
        print(f"[+] Step 3: --gc-sections stripped {sz_nogc - sz_gc} B "
              f"(gc={sz_gc}B vs nogc={sz_nogc}B) and sorted .MAP verified.",
              flush=True)

        # Step 4: Stage tools + binaries + source onto workspace CP/M disk
        print("[*] Step 4: Injecting SECZ80 Phase 4 tools, libs, and test "
              "binaries onto Drive C:...", flush=True)
        inject_list = [
            (os.path.join(repo, "SECZ80.COM"), "SECZ80.COM"),
            (os.path.join(repo, "SEZCPP.COM"), "SEZCPP.COM"),
            (os.path.join(repo, "SEZP1.COM"), "SEZP1.COM"),
            (os.path.join(repo, "SEZCG.COM"), "SEZCG.COM"),
            (os.path.join(repo, "SEZOPT.COM"), "SEZOPT.COM"),
            (os.path.join(repo, "SEZAS.COM"), "SEZAS.COM"),
            (os.path.join(repo, "SEZLD.COM"), "SEZLD.COM"),
            (os.path.join(lib_dir, "CRT0.OBJ"), "CRT0.OBJ"),
            (os.path.join(lib_dir, "LIBC.LIB"), "LIBC.LIB"),
            (os.path.join(lib_dir, "LIBFLOAT.LIB"), "LIBFLOAT.LIB"),
            (os.path.join(inc_dir, "stdio.h"), "STDIO.H"),
            (os.path.join(inc_dir, "stdlib.h"), "STDLIB.H"),
            (os.path.join(inc_dir, "string.h"), "STRING.H"),
            (os.path.join(inc_dir, "ctype.h"), "CTYPE.H"),
            (paths["P4CALL_COM"], "P4CALL.COM"),
            (paths["P4OPT_COM"], "P4OPT.COM"),
            (paths["P4GC_COM"], "P4GC.COM"),
            (paths["P4OPT"], "P4OPT.C"),
        ]
        for stale in ("NATP4.COM", "NATP4.MAP", "P4OPT.OBJ"):
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                           stderr=subprocess.DEVNULL)
        for src_p, dst_n in inject_list:
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst_n}"],
                           stderr=subprocess.DEVNULL)
            subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, src_p,
                            f"0:{dst_n}"], check=True)
        print("[+] Step 4: Workspace CP/M disk staged cleanly.", flush=True)

        # Step 5: Execute on RomWBW CP/M & verify native CP/M byte identity
        print("[*] Step 5: Running P4CALL, P4OPT, P4GC and native CP/M "
              "SECZ80 build on RomWBW emulator...", flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-f", "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            boot = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in boot:
                print(f"[-] Step 5: RomWBW boot failed. "
                      f"Buffer: {repr(boot[-300:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=15.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=10.0)

            expected = {
                "P4CALL": ("CALL=",
                           "CALL=81,2660,123456,65433,85,210,1,qM,157,193456"),
                "P4OPT":  ("OPT=",
                           "OPT=164,1229,2004,-52,1829,5050,41"),
                "P4GC":   ("GC=", "GC=62"),
            }
            for cmd, (pfx, exp_line) in expected.items():
                os.write(master, f"{cmd}\r".encode("ascii"))
                raw = read_until(master, b"C>", timeout=30.0)
                got = extract_tag_line(raw, pfx)
                if got != exp_line:
                    print(f"[-] Step 5: {cmd} mismatch: got={got!r}, "
                          f"exp={exp_line!r}. Buffer: {repr(raw[-300:])}",
                          flush=True)
                    return 1

            # Compile P4OPT.C natively inside RomWBW CP/M with -M
            os.write(master,
                     b"SECZ80 -O1 -M -T A: -O NATP4.COM P4OPT.C\r")
            out_nb = read_until(master, b"SEZLD: OK -> NATP4.COM",
                                timeout=180.0)
            out_nb += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> NATP4.COM" not in out_nb:
                print(f"[-] Step 5: Native CP/M build failed. "
                      f"Buffer: {repr(out_nb[-400:])}", flush=True)
                return 1
            os.write(master, b"NATP4\r")
            raw_nat = read_until(master, b"C>", timeout=20.0)
            got_nat = extract_tag_line(raw_nat, "OPT=")
            if got_nat != expected["P4OPT"][1]:
                print(f"[-] Step 5: NATP4 output mismatch: {got_nat!r}. "
                      f"Buffer: {repr(raw_nat[-300:])}", flush=True)
                return 1
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        # Extract NATP4.COM and compare byte-for-byte with host P4OPT.COM
        nat_com = os.path.join(tmp, "NATP4.COM")
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:NATP4.COM",
                        nat_com], check=True)
        with open(paths["P4OPT_COM"], "rb") as fh:
            host_b = fh.read()
        with open(nat_com, "rb") as fh:
            nat_b = fh.read()
        # CP/M files are 128-byte sector padded with 0x00 at tail
        if nat_b[: len(host_b)] != host_b or \
           any(b != 0 for b in nat_b[len(host_b) :]):
            print(f"[-] Step 5: Host ({len(host_b)}B) vs CP/M ({len(nat_b)}B) "
                  f"NATP4.COM byte mismatch!", flush=True)
            return 1
        print(f"[+] Step 5: All RomWBW executions PASSED and native CP/M "
              f"NATP4.COM matched host P4OPT.COM 100% byte-for-byte "
              f"({len(host_b)} B).", flush=True)

        elapsed = time.monotonic() - t_start
        print(f"[+] All SECZ80 Phase 4 optimization tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
