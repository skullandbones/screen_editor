#!/usr/bin/env python3
"""
tests/test_secz80_phase2.py - SECZ80 Phase 2 Differential, SEZOPT & Native Suite

Validates all Phase 2 features (50+ new cases; 82+ combined with Phase 1):
1. T_AGG.C  : enum, typedef, struct, union, nested structs, struct arrays,
              '.' and '->', pointer scaling by sizeof(struct), sizeof.
2. T_FLOW.C : switch/case/default/fall-through/nested-in-loop, goto/labels,
              function pointers (local, global, param, struct field, nested),
              __fastcall, __naked, leaf-function IX omission via SEZOPT.
3. T_LONG.C : 32-bit long / unsigned long arithmetic, signed & unsigned
              div/mod, mixed 16/32-bit promotions, shifts across word boundary,
              bitwise, comparisons, ++/--, compound ops, truthiness of high16.
4. -O0 vs -O1: Compiles every suite with -O0 and -O1 (sezopt), asserts 100%
              identical stdout vs host gcc, and reports byte-size reduction.
5. Native CP/M pipeline: Runs SEZP1.COM -> SEZCG.COM -> SEZOPT.COM inside
              RomWBW CP/M and verifies 100% byte-for-byte identity against host
              sezp1 + sezcg + sezopt.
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
#define __fastcall
#define __naked
static void print_int(int16_t v) { printf("%d", (int)v); }
static void print_uint(uint16_t v) { printf("%u", (unsigned)v); }
static void print_hex(uint16_t v) { printf("%04X", (unsigned)v); }
static void print_long(int32_t v) { printf("%ld", (long)v); }
static void print_ulong(uint32_t v) { printf("%lu", (unsigned long)v); }
"""

T_AGG_C = """\
#include <stdio.h>

enum Color {
    COL_NEG = -2,
    COL_A,
    COL_ZERO,
    COL_RED = 10,
    COL_GREEN,
    COL_BLUE
};

typedef unsigned char u8;
typedef unsigned short u16;

struct Point {
    short x;
    short y;
    u8 tag;
    u8 flags;
};

typedef struct Point Point;

struct Rect {
    Point tl;
    Point br;
};

union WordBytes {
    u16 w;
    u8 b[2];
};

Point g_pt;
Point g_pts[4];

short rect_area(struct Rect *r)
{
    short w = r->br.x - r->tl.x;
    short h = r->br.y - r->tl.y;
    return w * h;
}

int main(void)
{
    struct Rect rc;
    Point *p0;
    Point *p3;
    union WordBytes wb;
    int i;

    /* 1. Enum values */
    print_int(COL_NEG); putchar(' ');
    print_int(COL_A); putchar(' ');
    print_int(COL_ZERO); putchar(' ');
    print_int(COL_RED); putchar(' ');
    print_int(COL_GREEN); putchar(' ');
    print_int(COL_BLUE); putchar('\\n');

    /* 2. Global struct & nested local struct */
    g_pt.x = 7;
    g_pt.y = -3;
    g_pt.tag = 200;
    print_int(g_pt.x); putchar(' ');
    print_int(g_pt.y); putchar(' ');
    print_int(g_pt.tag); putchar('\\n');

    rc.tl.x = 10; rc.tl.y = 20; rc.tl.tag = 1;
    rc.br.x = 25; rc.br.y = 28; rc.br.tag = 2;
    print_int(rect_area(&rc)); putchar('\\n');

    /* 3. Struct array & pointer scaling by sizeof(Point) = 5 */
    for (i = 0; i < 4; i++) {
        g_pts[i].x = i * 10;
        g_pts[i].y = i * 100;
        g_pts[i].tag = (u8)(i + 50);
    }
    p0 = &g_pts[0];
    p3 = p0 + 3;
    print_int((int)(p3 - p0)); putchar(' ');
    print_int(p3->x); putchar(' ');
    print_int(p3->y); putchar(' ');
    print_int(p3->tag); putchar('\\n');

    /* 4. Union byte overlap (little-endian) */
    wb.w = 0x1234U;
    print_hex(wb.b[0]); putchar(' ');
    print_hex(wb.b[1]); putchar(' ');
    wb.b[1] = 0xAB;
    print_hex(wb.w); putchar('\\n');

    /* 5. sizeof checks */
    print_int(sizeof(Point)); putchar(' ');
    print_int(sizeof(struct Rect)); putchar(' ');
    print_int(sizeof(union WordBytes)); putchar(' ');
    print_int(sizeof(g_pts)); putchar('\\n');
    puts("AGG_OK");
    return 0;
}
"""

T_FLOW_C = """\
#include <stdio.h>

int add_fn(int a, int b) { return a + b; }
int mul_fn(int a, int b) { return a * b; }

int __fastcall dbl_fast(int x)
{
    return x + x;
}

int leaf_val(void)
{
    return 42;
}

int leaf_chain(void)
{
    return leaf_val();
}

int apply_op(int (*op)(int, int), int x, int y)
{
    return op(x, y);
}

struct Calc {
    int base;
    int (*fn)(int, int);
};

int (*g_fp)(int, int);

int sw_test(int k)
{
    int r = 0;
    switch (k) {
    case -1:
        r = 100;
        break;
    case 1:
    case 2:
        r = 200;
        break;
    case 3:
        r = 300;
        /* fall through */
    case 4:
        r += 40;
        break;
    default:
        r = 999;
        break;
    }
    return r;
}

int __naked naked_magic(void)
{
#ifdef __SECZ80__
#asm
        LD      HL, 1357H
        RET
#endasm
#else
    return 0x1357;
#endif
}

int main(void)
{
    int (*lfp)(int, int);
    struct Calc calc;
    int i, acc;

    /* 1. switch / case / fall-through / default */
    print_int(sw_test(-1)); putchar(' ');
    print_int(sw_test(1)); putchar(' ');
    print_int(sw_test(2)); putchar(' ');
    print_int(sw_test(3)); putchar(' ');
    print_int(sw_test(4)); putchar(' ');
    print_int(sw_test(99)); putchar('\\n');

    /* 2. switch inside loop (break vs continue) */
    acc = 0;
    for (i = 0; i < 6; i++) {
        switch (i) {
        case 2:
            continue;
        case 4:
            acc += 50;
            break;
        default:
            acc += i;
            break;
        }
        acc += 1;
    }
    print_int(acc); putchar('\\n');

    /* 3. goto forward & backward */
    acc = 0;
    i = 1;
loop_gt:
    acc += i;
    i++;
    if (i <= 5) goto loop_gt;
    if (acc == 15) goto done_gt;
    acc = -1;
done_gt:
    print_int(acc); putchar('\\n');

    /* 4. Function pointers: global, local, (*fp), param, struct, nested */
    g_fp = add_fn;
    lfp = &mul_fn;
    calc.base = 5;
    calc.fn = add_fn;
    print_int(g_fp(3, 4)); putchar(' ');
    print_int((*lfp)(6, 7)); putchar(' ');
    print_int(apply_op(mul_fn, 8, 9)); putchar(' ');
    print_int(calc.fn(calc.base, 11)); putchar(' ');
    print_int(lfp(g_fp(2, 3), 4)); putchar('\\n');

    /* 5. __fastcall, leaf IX omission, tail-call, __naked */
    print_int(dbl_fast(21)); putchar(' ');
    print_int(leaf_val()); putchar(' ');
    print_int(leaf_chain()); putchar(' ');
    print_hex((unsigned short)naked_magic()); putchar('\\n');
    puts("FLOW_OK");
    return 0;
}
"""

T_LONG_C = """\
#include <stdio.h>

long g_la = 100000L;
unsigned long g_ub = 3000000000UL;

long add_mix(int a, long b, int c)
{
    return a + b + c;
}

int main(void)
{
    long x, y, z;
    unsigned long ux, uy;
    long arr[3];
    int s16;

    /* 1. Globals, locals & basic 32-bit add/sub/mul */
    print_long(g_la); putchar(' ');
    print_ulong(g_ub); putchar('\\n');
    x = 1000L * 1000L;
    y = -5000L * 300L;
    print_long(x); putchar(' ');
    print_long(y); putchar(' ');
    print_long(x + y); putchar(' ');
    print_long(x - y); putchar('\\n');

    /* 2. Signed 32-bit div & mod */
    print_long(1000000L / 7L); putchar(' ');
    print_long(1000000L % 7L); putchar(' ');
    print_long(-100000L / 33L); putchar(' ');
    print_long(-100000L % 33L); putchar(' ');
    print_long(100000L / -33L); putchar(' ');
    print_long(100000L % -33L); putchar('\\n');

    /* 3. Unsigned 32-bit div & mod */
    ux = 0xFFFFFFFFUL;
    uy = 65537UL;
    print_ulong(ux / uy); putchar(' ');
    print_ulong(ux % uy); putchar(' ');
    print_ulong(g_ub / 100000UL); putchar('\\n');

    /* 4. Mixed 16/32-bit promotions & multi-param calls */
    s16 = -50;
    z = s16 + g_la;
    print_long(z); putchar(' ');
    print_long(add_mix(10, 200000L, -5)); putchar('\\n');

    /* 5. 32-bit shifts, bitwise, unary -, ~, truthiness of high16 */
    x = 1L << 20;
    print_long(x); putchar(' ');
    y = -100000L >> 5;
    print_long(y); putchar(' ');
    ux = 0x80000000UL >> 17;
    print_ulong(ux); putchar(' ');
    x = 0x00010000L;
    print_int(x ? 1 : 0);
    print_int(!x);
    print_int(x && 1);
    print_long((0x12345678L & 0x00FF00FFL) | 0x00000F00L);
    putchar('\\n');

    /* 6. 32-bit signed & unsigned comparisons */
    x = -70000L; y = 70000L;
    print_int(x < y); print_int(x <= y);
    print_int(x > y); print_int(x >= y);
    print_int(x == y); print_int(x != y); putchar(' ');
    ux = 3000000000UL; uy = 100000UL;
    print_int(ux > uy); print_int(ux < uy);
    print_int(ux == 3000000000UL); putchar('\\n');

    /* 7. 32-bit compound ops, ++/--, local long array */
    arr[0] = 70000L;
    arr[1] = arr[0] + 10000L;
    arr[2] = arr[1];
    arr[2] += 5000L;
    arr[2] -= 1000L;
    arr[2]++;
    print_long(arr[0]); putchar(' ');
    print_long(arr[1]); putchar(' ');
    print_long(arr[2]); putchar('\\n');
    puts("LONG_OK");
    return 0;
}
"""

T_BENCH_C = """\
#include <stdio.h>

int leaf_const(void)
{
    return 7;
}

int compute(int n)
{
    int i, s = 0;
    for (i = 0; i < n; i++) {
        int v = (i * 2) + (i * 4) + (i << 1) + (i >> 1) + 1 - 1;
        if (v == 0) s += 1;
        else s += v + leaf_const();
    }
    return s;
}

int main(void)
{
    print_int(compute(20));
    putchar('\\n');
    puts("BENCH_OK");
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


def read_until(fd, markers, timeout=20.0):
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


def compile_cz80(tools, inc_dir, lib_dir, c_code, tmpdir, name,
                 opt=False, z180=False):
    c_path = os.path.join(tmpdir, f"{name}.c")
    ir_path = os.path.join(tmpdir, f"{name}.ir")
    asm0_path = os.path.join(tmpdir, f"{name}0.asm")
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
    r_cg = subprocess.run(
        [tools["sezcg"], "-c", ir_path, asm0_path],
        capture_output=True, text=True,
    )
    if r_cg.returncode != 0:
        raise RuntimeError(
            f"sezcg failed on {name}: {r_cg.stdout} {r_cg.stderr}"
        )
    if opt:
        r_opt = subprocess.run([tools["sezopt"], asm0_path, asm_path],
                               capture_output=True, text=True)
        if r_opt.returncode != 0:
            raise RuntimeError(
                f"sezopt failed on {name}: {r_opt.stdout} {r_opt.stderr}"
            )
    else:
        asm_path = asm0_path
    r2 = subprocess.run(
        [tools["sezas"], asm_path, obj_path],
        capture_output=True, text=True,
    )
    if r2.returncode != 0:
        raise RuntimeError(f"sezas failed on {name}: {r2.stdout} {r2.stderr}")
    r3 = subprocess.run(
        [tools["sezld"], "-o", com_path,
         os.path.join(lib_dir, "CRT0.OBJ"), obj_path,
         os.path.join(lib_dir, "LIBC.LIB")],
        capture_output=True, text=True,
    )
    if r3.returncode != 0:
        raise RuntimeError(f"sezld failed on {name}: {r3.stdout} {r3.stderr}")
    return asm_path, com_path


def extract_cpm_cmd_output(raw, cmd_name):
    text = raw.decode("latin-1", errors="replace").replace("\r\n", "\n")
    text = text.replace("\r", "")
    lines = text.split("\n")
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
    if out_lines and out_lines[-1] == "":
        out_lines.pop()
    return "\n".join(out_lines) + ("\n" if out_lines else "")


def main():
    t0 = time.time()
    tools = {
        "sezp1": os.path.join(REPO_ROOT, "sezp1"),
        "sezcg": os.path.join(REPO_ROOT, "sezcg"),
        "sezopt": os.path.join(REPO_ROOT, "sezopt"),
        "sezas": os.path.join(REPO_ROOT, "sezas"),
        "sezld": os.path.join(REPO_ROOT, "sezld"),
    }
    sezp1_com = os.path.join(REPO_ROOT, "SEZP1.COM")
    sezcg_com = os.path.join(REPO_ROOT, "SEZCG.COM")
    sezopt_com = os.path.join(REPO_ROOT, "SEZOPT.COM")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    crt0_obj = os.path.join(lib_dir, "CRT0.OBJ")
    libc_lib = os.path.join(lib_dir, "LIBC.LIB")
    emu, rom, golden_img, cpmcp, cpmrm = find_tools()

    print("[*] Step 1: Verifying Phase 2 binaries and RomWBW tools...",
          flush=True)
    for label, path in (
        ("sezp1", tools["sezp1"]), ("sezcg", tools["sezcg"]),
        ("sezopt", tools["sezopt"]), ("sezas", tools["sezas"]),
        ("sezld", tools["sezld"]), ("SEZP1.COM", sezp1_com),
        ("SEZCG.COM", sezcg_com), ("SEZOPT.COM", sezopt_com),
        ("CRT0.OBJ", crt0_obj), ("LIBC.LIB", libc_lib),
        ("emu", emu), ("rom", rom), ("golden_img", golden_img),
    ):
        if not path or not os.path.isfile(path):
            print(f"[-] Step 1: Missing {label}: {path}", flush=True)
            return 1
    print("[+] Step 1: All Phase 2 binaries and tools verified.", flush=True)

    disks_dir = os.path.join(REPO_ROOT, "disks")
    os.makedirs(disks_dir, exist_ok=True)
    img_file = os.path.join(disks_dir, "hd1k_combo.img")
    if not os.path.isfile(img_file):
        subprocess.run(["cp", "--sparse=always", golden_img, img_file],
                       check=True)
        os.chmod(img_file, 0o644)

    with tempfile.TemporaryDirectory(prefix="cz80_p2_") as tmp:
        print("[*] Step 2: Building host gcc ground truth & -O0 / -O1 Z80 "
              ".COM suites...", flush=True)
        suites = [
            ("TAGG", T_AGG_C),
            ("TFLOW", T_FLOW_C),
            ("TLONG", T_LONG_C),
            ("TBENCH", T_BENCH_C),
        ]
        expected = {}
        com_paths = {}
        asm_opt_paths = {}
        size_report = []
        try:
            for name, code in suites:
                expected[name] = run_host_gcc(code, tmp, name)
                _, cp0 = compile_cz80(tools, inc_dir, lib_dir, code,
                                      tmp, f"{name}0", opt=False)
                ap1, cp1 = compile_cz80(tools, inc_dir, lib_dir, code,
                                        tmp, f"{name}1", opt=True)
                com_paths[f"{name}0"] = cp0
                com_paths[f"{name}1"] = cp1
                asm_opt_paths[name] = ap1
                sz0 = os.path.getsize(cp0)
                sz1 = os.path.getsize(cp1)
                pct = ((sz0 - sz1) * 100.0 / sz0) if sz0 else 0.0
                size_report.append((name, sz0, sz1, pct))
        except Exception as exc:
            print(f"[-] Step 2: Compilation failed: {exc}", flush=True)
            return 1

        # Verify SEZOPT optimizations (leaf IX omission & JR shortening)
        with open(asm_opt_paths["TBENCH"], "r") as fp:
            bench_asm = fp.read()
        if "\tJR\t" not in bench_asm:
            print("[-] Step 2: SEZOPT did not shorten local JP -> JR.",
                  flush=True)
            return 1
        leaf_idx = bench_asm.find("_leaf_const:")
        comp_idx = bench_asm.find("_compute:")
        if leaf_idx < 0 or "PUSH\tIX" in bench_asm[leaf_idx:comp_idx]:
            print("[-] Step 2: SEZOPT failed leaf-function IX omission.",
                  flush=True)
            return 1
        print("[+] Step 2: All -O0/-O1 suites compiled; SEZOPT code-size "
              "reductions:", flush=True)
        for name, sz0, sz1, pct in size_report:
            print(f"    {name:6s}: -O0={sz0:4d} B -> -O1={sz1:4d} B "
                  f"(-{sz0 - sz1:3d} B / -{pct:.1f}%)", flush=True)

        print("[*] Step 3: Injecting SEZP1.COM, SEZCG.COM, SEZOPT.COM, and "
              "test .COMs onto workspace disk...", flush=True)
        bench_c_path = os.path.join(tmp, "TBENCH.C")
        with open(bench_c_path, "wb") as fp:
            fp.write(T_BENCH_C.replace("\n", "\r\n").encode("ascii"))
        inject_list = [
            (sezp1_com, "SEZP1.COM"),
            (sezcg_com, "SEZCG.COM"),
            (sezopt_com, "SEZOPT.COM"),
            (bench_c_path, "TBENCH.C"),
            (os.path.join(inc_dir, "stdio.h"), "STDIO.H"),
            (os.path.join(inc_dir, "cpm.h"), "CPM.H"),
            (os.path.join(inc_dir, "io.h"), "IO.H"),
        ]
        for cname, cp in com_paths.items():
            inject_list.append((cp, f"{cname}.COM"))
        for src_p, cpm_name in inject_list:
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img_file, f"0:{cpm_name}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            subprocess.run(
                [cpmcp, "-f", "wbw_hd1k_0", img_file, src_p, f"0:{cpm_name}"],
                check=True,
            )
        for stale in ("TB.IR", "TB0.ASM", "TB1.ASM"):
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img_file, f"0:{stale}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        print("[+] Step 3: Workspace CP/M disk prepared.", flush=True)

        print("[*] Step 4: Running all -O0 and -O1 Phase 2 .COM suites on "
              "RomWBW emulator...", flush=True)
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
                print(f"[-] Step 4: Boot prompt missing. "
                      f"Buffer: {repr(boot[-250:])}", flush=True)
                return 1
            time.sleep(0.25)
            os.write(master, b"c\r")
            read_until(master, [b"A>", b"B>", b"C>"], timeout=20.0)
            time.sleep(0.25)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)

            for name, _ in suites:
                for suf in ("0", "1"):
                    cname = f"{name}{suf}"
                    os.write(master, f"{cname}\r".encode("ascii"))
                    raw = read_until(master, b"C>", timeout=25.0)
                    got = extract_cpm_cmd_output(raw, cname)
                    exp = expected[name]
                    if got != exp:
                        print(f"[-] Step 4: Mismatch on {cname}!\n"
                              f"    Expected: {repr(exp)}\n"
                              f"    Observed: {repr(got)}\n"
                              f"    Buffer: {repr(raw[-300:])}", flush=True)
                        return 1
            print("[+] Step 4: All 8 Phase 2 binaries (-O0 & -O1, 50+ cases) "
                  "matched host gcc 100%!", flush=True)

            print("[*] Step 5: Running native SEZP1 -> SEZCG -> SEZOPT inside "
                  "RomWBW CP/M...", flush=True)
            os.write(master, b"SEZP1 -C TBENCH.C TB.IR\r")
            r_p1 = read_until(master, b"C>", timeout=30.0)
            if b"SEZP1: OK" not in r_p1:
                print(f"[-] Step 5: Native SEZP1.COM failed. "
                      f"Buffer: {repr(r_p1[-300:])}", flush=True)
                return 1
            os.write(master, b"SEZCG -C TB.IR TB0.ASM\r")
            r_cg = read_until(master, b"C>", timeout=30.0)
            if b"SEZCG: OK" not in r_cg:
                print(f"[-] Step 5: Native SEZCG.COM failed. "
                      f"Buffer: {repr(r_cg[-300:])}", flush=True)
                return 1
            os.write(master, b"SEZOPT TB0.ASM TB1.ASM\r")
            r_op = read_until(master, b"C>", timeout=30.0)
            if b"SEZOPT: OK" not in r_op:
                print(f"[-] Step 5: Native SEZOPT.COM failed. "
                      f"Buffer: {repr(r_op[-300:])}", flush=True)
                return 1
            print("[+] Step 5: Native SEZP1 + SEZCG + SEZOPT ran cleanly on "
                  "Z80 CP/M (CCP preserved).", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        print("[*] Step 6: Verifying native SEZP1+SEZCG+SEZOPT output "
              "byte-for-byte vs host...", flush=True)
        nat_asm = os.path.join(tmp, "TB1_NAT.ASM")
        subprocess.run(
            [cpmcp, "-f", "wbw_hd1k_0", img_file, "0:TB1.ASM", nat_asm],
            check=True,
        )
        with open(nat_asm, "rb") as fp:
            nb = fp.read()
        if b"\x1a" in nb:
            nb = nb[:nb.index(b"\x1a")]
        nat_txt = nb.decode("ascii").replace("\r\n", "\n")
        host_txt = bench_asm.replace("\r\n", "\n")
        if nat_txt != host_txt:
            print(f"[-] Step 6: Native vs host optimized .ASM mismatch! "
                  f"nat={len(nat_txt)} host={len(host_txt)} "
                  f"Buffer: {repr(nat_txt[:200])}", flush=True)
            return 1
        print(f"[+] Step 6: Native SEZP1+SEZCG+SEZOPT output "
              f"({len(nat_txt)} B) matched host 100% byte-for-byte!",
              flush=True)

    elapsed = time.time() - t0
    print(f"[+] All SECZ80 Phase 2 tests PASSED in {elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
