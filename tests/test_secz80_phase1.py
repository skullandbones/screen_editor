#!/usr/bin/env python3
"""
tests/test_secz80_phase1.py - SECZ80 Phase 1 Differential & Native CP/M Suite

Validates the two-pass C compiler (host sezp1+sezcg and native CP/M-80
SEZP1.COM+SEZCG.COM):
1. Compiles 3 comprehensive C89-subset test programs (32 test cases covering
   arithmetic, signed/unsigned div/mod, shifts, comparisons, short-circuit
   logic, ternary, compound ops, ++/--, casts, control flow, recursion,
   block locals, arrays, pointers, pointer scaling, large stack arrays >126B,
   preprocessor, inline #asm) with BOTH host gcc (oracle) and sezp1 -> sezcg
   -> sezas -> sezld (+ CRT0.OBJ + LIBC.LIB).
2. Executes every compiled .COM on the RomWBW CP/M emulator and asserts 100%
   identical stdout against host gcc ground truth.
3. Runs native SEZP1.COM -> SEZCG.COM inside RomWBW CP/M to compile TNAT.C ->
   TNAT.IR -> TNATOUT.ASM directly on Z80 CP/M, and verifies 100%
   byte-for-byte parity against host sezp1 + sezcg.
4. Verifies -mz180 codegen (hardware MLT DE / MLT HL instructions) and <cpm.h>
   bdos(12, 0) live CP/M version call.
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


HOST_SHIM_H = """\
#include <stdio.h>
#include <stdint.h>
static void print_int(int16_t v) { printf("%d", (int)v); }
static void print_uint(uint16_t v) { printf("%u", (unsigned)v); }
static void print_hex(uint16_t v) { printf("%04X", (unsigned)v); }
"""

T_ARITH_C = """\
#include <stdio.h>

static int side_eff = 0;

int bump(int v)
{
    side_eff = side_eff + 1;
    return v;
}

int main(void)
{
    int a, b, c;
    unsigned short ua, ub;
    char sc;
    unsigned char uc;
    int *p;

    /* 1. Basic arithmetic & precedence */
    a = 10 + 20 * 3 - 4;
    print_int(a); putchar(' ');
    b = (10 + 20) * (3 - 4);
    print_int(b); putchar('\\n');

    /* 2. Signed division & modulo */
    print_int(100 / 7); putchar(' ');
    print_int(100 % 7); putchar(' ');
    print_int(-7 / 2); putchar(' ');
    print_int(-7 % 2); putchar(' ');
    print_int(7 / -2); putchar(' ');
    print_int(7 % -2); putchar(' ');
    print_int(-100 / -7); putchar(' ');
    print_int(-100 % -7); putchar('\\n');

    /* 3. Unsigned division & modulo (incl. divisor >= 0x8000) */
    ua = 65000U;
    ub = 300U;
    print_uint(ua / ub); putchar(' ');
    print_uint(ua % ub); putchar(' ');
    ua = 65535U;
    ub = 32769U;
    print_uint(ua / ub); putchar(' ');
    print_uint(ua % ub); putchar('\\n');

    /* 4. Bitwise & shifts */
    ua = 0x1234U;
    ub = 0x0FF0U;
    print_hex(ua & ub); putchar(' ');
    print_hex(ua | ub); putchar(' ');
    print_hex(ua ^ ub); putchar(' ');
    print_hex((unsigned short)(~ua)); putchar(' ');
    print_hex(ua << 4); putchar(' ');
    print_hex(ua >> 4); putchar(' ');
    a = -16;
    print_int(a >> 2); putchar('\\n');

    /* 5. Signed & unsigned comparisons */
    a = -5; b = 3;
    print_int(a < b); print_int(a <= b);
    print_int(a > b); print_int(a >= b);
    print_int(a == b); print_int(a != b);
    print_int(!a); print_int(!0); putchar(' ');
    ua = 60000U; ub = 100U;
    print_int(ua > ub); print_int(ua < ub);
    print_int(ua >= 60000U); print_int(ua <= 59999U);
    putchar('\\n');

    /* 6. Short-circuit && and || */
    side_eff = 0;
    c = (0 && bump(1)) + (1 || bump(1));
    print_int(c); putchar(' ');
    print_int(side_eff); putchar(' ');
    c = (1 && bump(2)) + (0 || bump(0));
    print_int(c); putchar(' ');
    print_int(side_eff); putchar('\\n');

    /* 7. Ternary & compound assignments */
    a = (b > 0) ? (b == 3 ? 42 : 99) : -1;
    a += 8; a -= 5; a *= 2; a /= 3; a %= 20;
    a |= 0x20; a &= 0x3F; a ^= 0x05; a <<= 1; a >>= 1;
    print_int(a); putchar('\\n');

    /* 8. Prefix/postfix ++/-- on scalar & indirect pointer */
    a = 10;
    print_int(a++); putchar(' ');
    print_int(++a); putchar(' ');
    print_int(a--); putchar(' ');
    print_int(--a); putchar(' ');
    p = &a;
    print_int((*p)++); putchar(' ');
    print_int(++(*p)); putchar(' ');
    print_int(a); putchar('\\n');

    /* 9. Signed vs unsigned char extension & casts */
    sc = (char)200;
    uc = (unsigned char)200;
    print_int(sc); putchar(' ');
    print_int(uc); putchar(' ');
    print_int((unsigned char)(-1)); putchar('\\n');
    puts("ARITH_OK");
    return 0;
}
"""

T_CTRL_C = """\
#include <stdio.h>

int is_odd(int n);

int is_even(int n)
{
    if (n == 0) return 1;
    return is_odd(n - 1);
}

int is_odd(int n)
{
    if (n == 0) return 0;
    return is_even(n - 1);
}

int fact(int n)
{
    if (n <= 1) return 1;
    return n * fact(n - 1);
}

int fib(int n)
{
    if (n <= 1) return n;
    return fib(n - 1) + fib(n - 2);
}

int sum5(int a, int b, int c, int d, int e)
{
    return a * 1 + b * 2 + c * 3 + d * 4 + e * 5;
}

int main(void)
{
    int i, j, acc;

    /* 1. if/else chain + while + break/continue */
    acc = 0;
    i = 0;
    while (i < 20) {
        i++;
        if ((i % 3) == 0) continue;
        if (i > 12) break;
        if (i < 5) acc += i;
        else acc += i * 2;
    }
    print_int(acc); putchar('\\n');

    /* 2. do-while + continue/break */
    acc = 0;
    i = 0;
    do {
        i++;
        if (i == 4) continue;
        acc += i;
        if (i == 7) break;
    } while (i < 20);
    print_int(acc); putchar('\\n');

    /* 3. for loop with comma operator + nested loops + block locals */
    acc = 0;
    for (i = 0, j = 10; i < j; i++, j--) {
        int tmp = i * 10 + j;
        acc += tmp;
    }
    print_int(acc); putchar(' ');

    /* 4. Block-scoped local inside 120-iteration loop (SP leak test) */
    acc = 0;
    for (i = 0; i < 120; i++) {
        int local_x = i & 7;
        acc += local_x;
    }
    print_int(acc); putchar('\\n');

    /* 5. Recursion, mutual recursion, 5-arg call */
    print_int(fact(7)); putchar(' ');
    print_int(fib(10)); putchar(' ');
    print_int(is_even(14)); putchar(' ');
    print_int(is_odd(13)); putchar(' ');
    print_int(is_even(9)); putchar(' ');
    print_int(sum5(1, 2, 3, 4, 5)); putchar('\\n');

    /* 6. sizeof checks */
    print_int(sizeof(char)); putchar(' ');
    print_int(sizeof(short)); putchar('\\n');
    puts("CTRL_OK");
    return 0;
}
"""

T_PTR_C = """\
#include <stdio.h>

#define ARR_N 10
#define MAGIC_VAL 77
#define DROP_ME 1
#undef DROP_ME

int g_val = 123;
char g_ch = -5;
const char *g_msg = "GLOBAL_STR";
int g_arr[ARR_N];

int my_strlen(const char *s)
{
    const char *p = s;
    while (*p) {
        p++;
    }
    return (int)(p - s);
}

int my_strcmp(const char *a, const char *b)
{
    while (*a && (*a == *b)) {
        a++;
        b++;
    }
    return (int)((unsigned char)*a) - (int)((unsigned char)*b);
}

void sort_ints(int *arr, int n)
{
    int i, j, tmp;
    for (i = 0; i < n - 1; i++) {
        for (j = 0; j < n - 1 - i; j++) {
            if (arr[j] > arr[j + 1]) {
                tmp = arr[j];
                arr[j] = arr[j + 1];
                arr[j + 1] = tmp;
            }
        }
    }
}

int asm_test(void)
{
#ifdef __SECZ80__
    int r = 0;
#asm
        LD      HL, 04D2H
        LD      (IX-2), L
        LD      (IX-1), H
#endasm
    return r;
#else
    return 1234;
#endif
}

int main(void)
{
    int loc_arr[6];
    char big_buf[140];
    int *p1, *p2;
    int **pp;
    int i;

    /* 1. Globals & preprocessor */
    print_int(g_val); putchar(' ');
    print_int(g_ch); putchar(' ');
    puts(g_msg);
#ifdef MAGIC_VAL
    print_int(MAGIC_VAL);
#else
    print_int(0);
#endif
    putchar(' ');
#ifndef DROP_ME
    print_int(1);
#else
    print_int(0);
#endif
    putchar('\\n');

    /* 2. Pointer arithmetic scaling on int* and double pointer */
    for (i = 0; i < 6; i++) {
        loc_arr[i] = (i + 1) * 10;
    }
    p1 = loc_arr + 1;
    p2 = loc_arr + 5;
    pp = &p1;
    print_int((int)(p2 - p1)); putchar(' ');
    print_int(**pp); putchar(' ');
    *(*pp + 2) = 99;
    print_int(loc_arr[3]); putchar('\\n');

    /* 3. Large local array (>126 bytes IX offset fallback) */
    for (i = 0; i < 140; i++) {
        big_buf[i] = (char)((i * 3) & 0x7F);
    }
    print_int(big_buf[0]); putchar(' ');
    print_int(big_buf[70]); putchar(' ');
    print_int(big_buf[139]); putchar('\\n');

    /* 4. Global array sort (with negatives) */
    g_arr[0] = 42; g_arr[1] = -10; g_arr[2] = 7; g_arr[3] = 0;
    g_arr[4] = -100; g_arr[5] = 99; g_arr[6] = 7; g_arr[7] = -1;
    g_arr[8] = 15; g_arr[9] = 3;
    sort_ints(g_arr, ARR_N);
    for (i = 0; i < ARR_N; i++) {
        print_int(g_arr[i]);
        if (i + 1 < ARR_N) putchar(' ');
    }
    putchar('\\n');

    /* 5. Strings & inline #asm */
    print_int(my_strlen("Hello, SECZ80!")); putchar(' ');
    print_int(my_strcmp("abc", "abc") == 0); putchar(' ');
    print_int(my_strcmp("abc", "abd") < 0); putchar(' ');
    print_int(asm_test()); putchar('\\n');
    puts("PTR_OK");
    return 0;
}
"""

T_NATIVE_C = """\
#include <stdio.h>

int gcd(int a, int b)
{
    int t;
    while (b != 0) {
        t = a % b;
        a = b;
        b = t;
    }
    return a;
}

int main(void)
{
    print_int(gcd(1071, 462)); putchar(' ');
    print_int(gcd(270, 192)); putchar('\\n');
    puts("NATIVE_OK");
    return 0;
}
"""

T_CPM_C = """\
#include <stdio.h>
#include <cpm.h>

int main(void)
{
    int ver = bdos(BDOS_GETVER, 0);
    puts("CPM_VER:");
    print_hex((unsigned short)ver);
    putchar('\\n');
    return 0;
}
"""


def find_tools():
    workspace_root = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    if not os.path.isdir(os.path.join(workspace_root, "tools")):
        workspace_root = os.path.abspath(
            os.path.join(REPO_ROOT, "..", "screen_editor")
        )
    if not os.path.isdir(os.path.join(workspace_root, "tools")):
        workspace_root = "/home/ai_user/projects/experiment/src"
    tools_dir = os.path.join(workspace_root, "tools")
    emu = os.path.join(tools_dir, "rc2014_emu", "rc2014")
    rom = os.path.join(tools_dir, "romwbw_src", "Binary", "RC2014_std.rom")
    golden_img = os.path.join(
        tools_dir, "romwbw_src", "Binary", "hd1k_combo.img"
    )
    cpmcp = os.path.join(
        tools_dir, "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm = os.path.join(
        tools_dir, "romwbw_src", "Tools", "Linux", "cpmrm"
    )
    return emu, rom, golden_img, cpmcp, cpmrm


def read_until(fd, markers, timeout=15.0):
    if isinstance(markers, (bytes, bytearray)):
        markers = [markers]
    buf = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rem = deadline - time.time()
        r, _, _ = select.select([fd], [], [], min(0.2, max(0.01, rem)))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            for m in markers:
                if m in buf:
                    return buf
    return buf


def run_host_gcc(c_code, tmpdir, name):
    shim = os.path.join(tmpdir, "host_shim.h")
    with open(shim, "w") as fp:
        fp.write(HOST_SHIM_H)
    c_path = os.path.join(tmpdir, f"{name}.c")
    exe_path = os.path.join(tmpdir, f"{name}.exe")
    with open(c_path, "w") as fp:
        fp.write(c_code)
    subprocess.run(
        ["gcc", "-O2", "-fsigned-char", "-include", shim, c_path,
         "-o", exe_path],
        check=True,
    )
    res = subprocess.run([exe_path], capture_output=True, text=True, check=True)
    return res.stdout.replace("\r\n", "\n")


T_Z180_C = """\
int mul13(int x)
{
    return x * 13;
}

int main(void)
{
    return mul13(7);
}
"""


def compile_cz80_to_com(tools, inc_dir, lib_dir, c_code, tmpdir, name,
                        z180=False):
    c_path = os.path.join(tmpdir, f"{name}.c")
    ir_path = os.path.join(tmpdir, f"{name}.ir")
    asm_path = os.path.join(tmpdir, f"{name}.asm")
    obj_path = os.path.join(tmpdir, f"{name}.obj")
    com_path = os.path.join(tmpdir, f"{name}.COM")
    with open(c_path, "w") as fp:
        fp.write(c_code)
    cmd1 = [tools["sezp1"], "-c", "-I", inc_dir]
    if z180:
        cmd1.append("-mz180")
    cmd1.extend([c_path, ir_path])
    r1 = subprocess.run(cmd1, capture_output=True, text=True)
    if r1.returncode != 0:
        raise RuntimeError(f"sezp1 failed on {name}: {r1.stdout} {r1.stderr}")
    r2 = subprocess.run(
        [tools["sezcg"], "-c", ir_path, asm_path],
        capture_output=True, text=True,
    )
    if r2.returncode != 0:
        raise RuntimeError(f"sezcg failed on {name}: {r2.stdout} {r2.stderr}")
    r3 = subprocess.run(
        [tools["sezas"], asm_path, obj_path],
        capture_output=True, text=True,
    )
    if r3.returncode != 0:
        raise RuntimeError(f"sezas failed on {name}: {r3.stdout} {r3.stderr}")
    r4 = subprocess.run(
        [tools["sezld"], "-o", com_path,
         os.path.join(lib_dir, "CRT0.OBJ"), obj_path,
         os.path.join(lib_dir, "LIBC.LIB")],
        capture_output=True, text=True,
    )
    if r4.returncode != 0:
        raise RuntimeError(f"sezld failed on {name}: {r4.stdout} {r4.stderr}")
    return asm_path, com_path


def extract_cpm_cmd_output(raw, cmd_name):
    text = raw.decode("latin-1", errors="replace").replace("\r\n", "\n")
    text = text.replace("\r", "")
    lines = text.split("\n")
    # Drop echoed command line (first line containing cmd_name) and trailing C>
    out_lines = []
    started = False
    for ln in lines:
        if not started:
            if cmd_name in ln:
                started = True
            continue
        if ln.strip() == "C>":
            break
        out_lines.append(ln)
    # CP/M CCP emits one blank CRLF line before printing C>
    if out_lines and out_lines[-1] == "":
        out_lines.pop()
    return "\n".join(out_lines) + ("\n" if out_lines else "")


def main():
    t0 = time.time()
    tools = {
        "sezp1": os.path.join(REPO_ROOT, "sezp1"),
        "sezcg": os.path.join(REPO_ROOT, "sezcg"),
        "sezas": os.path.join(REPO_ROOT, "sezas"),
        "sezld": os.path.join(REPO_ROOT, "sezld"),
    }
    sezp1_com = os.path.join(REPO_ROOT, "SEZP1.COM")
    sezcg_com = os.path.join(REPO_ROOT, "SEZCG.COM")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    crt0_obj = os.path.join(lib_dir, "CRT0.OBJ")
    libc_lib = os.path.join(lib_dir, "LIBC.LIB")
    emu, rom, golden_img, cpmcp, cpmrm = find_tools()

    print("[*] Step 1: Verifying toolchain binaries and RomWBW emulator...",
          flush=True)
    for label, path in (
        ("sezp1", tools["sezp1"]), ("sezcg", tools["sezcg"]),
        ("sezas", tools["sezas"]), ("sezld", tools["sezld"]),
        ("SEZP1.COM", sezp1_com), ("SEZCG.COM", sezcg_com),
        ("CRT0.OBJ", crt0_obj), ("LIBC.LIB", libc_lib),
        ("romwbw_emu", emu), ("rom", rom), ("golden_img", golden_img),
        ("cpmcp", cpmcp), ("cpmrm", cpmrm),
    ):
        if not path or not os.path.isfile(path):
            print(f"[-] Step 1: Missing required tool {label}: {path}",
                  flush=True)
            return 1
    print("[+] Step 1: All binaries and RomWBW emulator tools verified.",
          flush=True)

    # Workspace-isolated disk image
    disks_dir = os.path.join(REPO_ROOT, "disks")
    os.makedirs(disks_dir, exist_ok=True)
    img_file = os.path.join(disks_dir, "hd1k_combo.img")
    if not os.path.isfile(img_file):
        subprocess.run(["cp", "--sparse=always", golden_img, img_file],
                       check=True)
        os.chmod(img_file, 0o644)

    with tempfile.TemporaryDirectory(prefix="cz80_p1_") as tmp:
        print("[*] Step 2: Running host gcc ground truth & compiling Z80 "
              ".COM suites...", flush=True)
        suites = [
            ("TARITH", T_ARITH_C),
            ("TCTRL", T_CTRL_C),
            ("TPTR", T_PTR_C),
            ("TNAT", T_NATIVE_C),
        ]
        expected = {}
        com_paths = {}
        asm_paths = {}
        try:
            for name, code in suites:
                expected[name] = run_host_gcc(code, tmp, name)
                ap, cp = compile_cz80_to_com(
                    tools, inc_dir, lib_dir, code, tmp, name, z180=False
                )
                asm_paths[name] = ap
                com_paths[name] = cp
            # Compile CP/M BDOS test
            _, com_paths["TCPM"] = compile_cz80_to_com(
                tools, inc_dir, lib_dir, T_CPM_C, tmp, "TCPM", z180=False
            )
            # Verify -mz180 codegen emits hardware MLT instructions
            asm_180, _ = compile_cz80_to_com(
                tools, inc_dir, lib_dir, T_Z180_C, tmp, "TZ180", z180=True
            )
            with open(asm_180, "r") as fp:
                txt180 = fp.read()
            if "\tMLT\tDE" not in txt180 or "\tMLT\tHL" not in txt180:
                print(f"[-] Step 2: -mz180 build missing hardware MLT. "
                      f"Buffer: {repr(txt180[:300])}", flush=True)
                return 1
        except Exception as exc:
            print(f"[-] Step 2: Compilation failed: {exc}", flush=True)
            return 1
        print("[+] Step 2: Host gcc oracle, Z80 .COM suites, and -mz180 "
              "MLT verified.", flush=True)

        print("[*] Step 3: Injecting SEZP1.COM, SEZCG.COM, headers, and test "
              ".COMs onto workspace CP/M disk...", flush=True)
        nat_c_path = os.path.join(tmp, "TNAT.C")
        with open(nat_c_path, "wb") as fp:
            fp.write(T_NATIVE_C.replace("\n", "\r\n").encode("ascii"))
        stdio_h = os.path.join(inc_dir, "stdio.h")
        cpm_h = os.path.join(inc_dir, "cpm.h")

        inject_list = [
            (sezp1_com, "SEZP1.COM"),
            (sezcg_com, "SEZCG.COM"),
            (nat_c_path, "TNAT.C"),
            (stdio_h, "STDIO.H"),
            (cpm_h, "CPM.H"),
        ]
        for name, cp in com_paths.items():
            inject_list.append((cp, f"{name}.COM"))

        for src_p, cpm_name in inject_list:
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img_file, f"0:{cpm_name}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            subprocess.run(
                [cpmcp, "-f", "wbw_hd1k_0", img_file, src_p, f"0:{cpm_name}"],
                check=True,
            )
        # Clear any stale native outputs
        for stale in ("TNAT.IR", "TNATOUT.ASM"):
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img_file, f"0:{stale}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        print("[+] Step 3: All binaries and fixtures injected onto Drive C:.",
              flush=True)

        print("[*] Step 4: Booting RomWBW emulator and running differential "
              "Z80 .COM tests...", flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img_file],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)

        try:
            boot = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [" not in boot:
                print(f"[-] Step 4: RomWBW boot prompt missing. "
                      f"Buffer: {repr(boot[-300:])}", flush=True)
                return 1
            time.sleep(0.25)
            os.write(master, b"c\r")
            prompt = read_until(master, [b"A>", b"B>", b"C>"], timeout=20.0)
            if not any(m in prompt for m in (b"A>", b"B>", b"C>")):
                print(f"[-] Step 4: CP/M prompt not reached. "
                      f"Buffer: {repr(prompt[-300:])}", flush=True)
                return 1
            time.sleep(0.25)
            os.write(master, b"c:\r")
            cprompt = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in cprompt:
                print(f"[-] Step 4: Failed switching to C:. "
                      f"Buffer: {repr(cprompt[-200:])}", flush=True)
                return 1

            # Run each differential suite and compare against gcc oracle
            for name, _ in suites:
                os.write(master, f"{name}\r".encode("ascii"))
                raw = read_until(master, b"C>", timeout=20.0)
                got = extract_cpm_cmd_output(raw, name)
                exp = expected[name]
                if got != exp:
                    print(f"[-] Step 4: Differential mismatch on {name}!\n"
                          f"    Expected: {repr(exp)}\n"
                          f"    Observed: {repr(got)}\n"
                          f"    Buffer: {repr(raw[-300:])}", flush=True)
                    return 1
            print("[+] Step 4: All 4 differential suites (32 cases) matched "
                  "host gcc 100%!", flush=True)

            print("[*] Step 5: Verifying <cpm.h> BDOS call (TCPM.COM)...",
                  flush=True)
            os.write(master, b"TCPM\r")
            raw_cpm = read_until(master, b"C>", timeout=10.0)
            if b"CPM_VER:" not in raw_cpm or b"0022" not in raw_cpm:
                print(f"[-] Step 5: Expected CP/M 2.2 version 0022. "
                      f"Buffer: {repr(raw_cpm[-300:])}", flush=True)
                return 1
            print("[+] Step 5: <cpm.h> bdos(12, 0) returned 0022 (CP/M 2.2).",
                  flush=True)

            print("[*] Step 6: Running native SEZP1.COM -> SEZCG.COM inside "
                  "RomWBW CP/M (TNAT.C -> TNATOUT.ASM)...", flush=True)
            os.write(master, b"SEZP1 -C TNAT.C TNAT.IR\r")
            raw_p1 = read_until(master, b"C>", timeout=30.0)
            if b"SEZP1: OK" not in raw_p1:
                print(f"[-] Step 6: Native SEZP1.COM failed. "
                      f"Buffer: {repr(raw_p1[-300:])}", flush=True)
                return 1
            os.write(master, b"SEZCG -C TNAT.IR TNATOUT.ASM\r")
            raw_cg = read_until(master, b"C>", timeout=30.0)
            if b"SEZCG: OK" not in raw_cg:
                print(f"[-] Step 6: Native SEZCG.COM failed. "
                      f"Buffer: {repr(raw_cg[-300:])}", flush=True)
                return 1
            print("[+] Step 6: Native SEZP1.COM + SEZCG.COM compiled TNAT.C "
                  "cleanly on Z80 CP/M (CCP preserved).", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        print("[*] Step 7: Comparing native SEZP1+SEZCG output byte-for-byte "
              "against host sezp1+sezcg...", flush=True)
        nat_asm = os.path.join(tmp, "TNATOUT.ASM")
        subprocess.run(
            [cpmcp, "-f", "wbw_hd1k_0", img_file, "0:TNATOUT.ASM", nat_asm],
            check=True,
        )
        with open(nat_asm, "rb") as fp:
            nat_bytes = fp.read()
        if b"\x1a" in nat_bytes:
            nat_bytes = nat_bytes[:nat_bytes.index(b"\x1a")]
        nat_txt = nat_bytes.decode("ascii").replace("\r\n", "\n")
        with open(asm_paths["TNAT"], "r") as fp:
            host_txt = fp.read().replace("\r\n", "\n")
        if nat_txt != host_txt:
            print(f"[-] Step 7: Native vs Host .ASM mismatch! "
                  f"native_len={len(nat_txt)} host_len={len(host_txt)} "
                  f"Buffer: {repr(nat_txt[:200])}", flush=True)
            return 1
        print(f"[+] Step 7: Native SEZP1.COM + SEZCG.COM output "
              f"({len(nat_txt)} B) matches host 100% byte-for-byte!",
              flush=True)

    elapsed = time.time() - t0
    print(f"[+] All SECZ80 Phase 1 tests PASSED in {elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
