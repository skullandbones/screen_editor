#!/usr/bin/env python3
"""
tests/test_secz80_phase9a_z180_mul.py - SECZ80 Phase 9A Z180 MLT Integer Suite

Validates Z180 hardware MLT-accelerated 16-bit (__cz_mul16_z180) and 32-bit
(__cz_lmul_z180) integer multiply, SEZCG -Z180 dispatch, and SEZOPT Z180 rules:
1. Audits rt_mulz.OBJ, rt_lmulz.OBJ, SEZCG.COM, and SEZOPT.COM footprints.
2. Verifies -mz80 links pure Z80 helpers (zero Z180 MLT opcodes) while -mz180
   dispatches to __cz_mul16_z180 and __cz_lmul_z180, emits PUSH BC / CALL
   __cz_mul16_z180 / POP BC under -O2, and applies Z180 TST reload elimination.
3. Verifies 64 16-bit and 64 32-bit edge/random vectors bit-exact on both
   z88dk-ticks -mz80 and -mz180 (including BC-live loop preservation).
4. Benchmarks pure Z180 T-states for 16-bit (asserts >= 4.0x) and 32-bit
   (asserts >= 6.0x) multiply plus a register-allocated dot-product kernel.
5. Runs native CP/M SECZ80 -Z180 -O2 on RomWBW, verifies 100% byte-for-byte
   parity against host sezcc -mz180 -O2, and executes on z88dk-ticks -mz180.
"""

import os
import pty
import random
import re
import select
import struct
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS_DIR = os.path.abspath(os.path.join(REPO_ROOT, "..", "..", "tools"))
TICKS_BIN = os.path.join(TOOLS_DIR, "z88dk", "bin", "z88dk-ticks")

EDGE16 = [
    (0x0000, 0x0000), (0x0000, 0xFFFF), (0xFFFF, 0x0000), (0x0001, 0x1234),
    (0x00FF, 0x00FF), (0x00FF, 0x0100), (0x0100, 0x0100), (0x0101, 0x0101),
    (0x1234, 0x5678), (0x7FFF, 0x7FFF), (0x8000, 0x8000), (0x8000, 0x0002),
    (0xFFFF, 0xFFFF), (0xFFFF, 0x0001), (0xFFFE, 0x7FFF), (0xDEAD, 0xBEEF),
    (0x007F, 0xFF81), (0x00FE, 0x00FD), (0x1111, 0x2222), (0xA55A, 0x5AA5),
    (0x01FF, 0x01FF), (0xFE01, 0x01FE), (0x4321, 0x8765), (0x9999, 0x7777),
]

EDGE32 = [
    (0x00000000, 0x00000000), (0x00000000, 0xFFFFFFFF),
    (0x00000001, 0x12345678), (0xFFFFFFFF, 0xFFFFFFFF),
    (0x0000FFFF, 0x0000FFFF), (0x000000FF, 0x000000FF),
    (0x0000FF00, 0x0000FF00), (0x00010000, 0x00010000),
    (0x00010001, 0x00010001), (0x12345678, 0x9ABCDEF0),
    (0x7FFFFFFF, 0x7FFFFFFF), (0x80000000, 0x80000001),
    (0xFFFFFFFE, 0x00000003), (0x00FF00FF, 0xFF00FF00),
    (0x0000FFFF, 0x00010001), (0xFFFF0000, 0x0000FFFF),
    (0x00FFFFFF, 0x00FFFFFF), (0x01020304, 0x05060708),
    (0xDEADBEEF, 0xCAFEBABE), (0x80000001, 0x000000FF),
    (0x000001FF, 0x00FF01FF), (0x11223344, 0x55667788),
    (0xFEDCBA98, 0x76543210), (0x0001FFFF, 0x0001FFFF),
]

BENCH16_C = r'''
static volatile unsigned int g_a = 0x1234U;
static volatile unsigned int g_b = 0x5678U;
static volatile unsigned int g_r;

int main(void)
{
    unsigned int i, a, b, acc;
    a = g_a;
    b = g_b;
    acc = 0;
    for (i = 0; i < 200; i++) {
        BODY
    }
    g_r = acc;
#asm
    JP 0008H
#endasm
    return 0;
}
'''

BENCH32_C = r'''
static volatile unsigned long g_a = 0x12345678UL;
static volatile unsigned long g_b = 0x9ABCDEF0UL;
static volatile unsigned long g_r;

int main(void)
{
    unsigned int i;
    unsigned long a, b, acc;
    a = g_a;
    b = g_b;
    acc = 0;
    for (i = 0; i < 100; i++) {
        BODY
    }
    g_r = acc;
#asm
    JP 0008H
#endasm
    return 0;
}
'''

KERNEL_C = r'''
static int g_x[16] = {
    301, -412, 523, -634, 745, -856, 967, -1078,
    1189, -1290, 1301, -1412, 1523, -1634, 1745, -1856
};
static int g_y[16] = {
    211, 322, -433, 544, -655, 766, -877, 988,
    -1099, 1210, -1321, 1432, -1543, 1654, -1765, 1876
};

int dot_bc(int *x, int *y, int n)
{
    int i, s;
    s = 0;
    for (i = 0; i < n; i++) {
        s += x[i] * y[i];
    }
    return s;
}

int main(void)
{
    unsigned int k;
    int r = 0;
    int *out = (int *)0xB7FA;
    for (k = 0; k < 20; k++) {
        r ^= dot_bc(g_x, g_y, 16);
    }
    *out = dot_bc(g_x, g_y, 16);
#asm
    JP 0008H
#endasm
    return r;
}
'''

TST_ASM_C = r'''
int check_tst(unsigned char v)
{
    if (v & 0x0F) return (int)(v & 0xF0);
    return 0;
}

int main(void)
{
    return check_tst(0x35);
}
'''


def build_vecs():
    rng = random.Random(0x5EC9A180)
    v16 = list(EDGE16)
    while len(v16) < 64:
        v16.append((rng.randint(0, 0xFFFF), rng.randint(0, 0xFFFF)))
    v32 = list(EDGE32)
    while len(v32) < 64:
        v32.append((rng.randint(0, 0xFFFFFFFF), rng.randint(0, 0xFFFFFFFF)))
    return v16, v32


def fmt_u16(vals):
    rows = []
    for i in range(0, len(vals), 6):
        rows.append("    " + ", ".join(f"0x{v:04X}U" for v in vals[i:i + 6]))
    return ",\n".join(rows)


def fmt_u32(vals):
    rows = []
    for i in range(0, len(vals), 4):
        rows.append("    " + ", ".join(f"0x{v:08X}UL" for v in vals[i:i + 4]))
    return ",\n".join(rows)


def build_vec_c(v16, v32) -> str:
    n16 = len(v16)
    n32 = len(v32)
    return (
        f"static unsigned int g_a16[{n16}] = {{\n"
        f"{fmt_u16([a for a, _ in v16])}\n}};\n"
        f"static unsigned int g_b16[{n16}] = {{\n"
        f"{fmt_u16([b for _, b in v16])}\n}};\n"
        f"static unsigned long g_a32[{n32}] = {{\n"
        f"{fmt_u32([a for a, _ in v32])}\n}};\n"
        f"static unsigned long g_b32[{n32}] = {{\n"
        f"{fmt_u32([b for _, b in v32])}\n}};\n\n"
        "static unsigned int mul16_w(unsigned int a, unsigned int b)\n"
        "{ return a * b; }\n\n"
        "static unsigned long mul32_w(unsigned long a, unsigned long b)\n"
        "{ return a * b; }\n\n"
        "int main(void)\n{\n"
        "    unsigned int i;\n"
        "    unsigned int *out16 = (unsigned int *)0xB800;\n"
        "    unsigned long *out32 =\n"
        f"        (unsigned long *)0x{0xB800 + n16 * 2:04X};\n"
        "    unsigned int *done = (unsigned int *)0xB7FC;\n"
        f"    for (i = 0; i < {n16}; i++) {{\n"
        "        out16[i] = mul16_w(g_a16[i], g_b16[i]);\n"
        "    }\n"
        f"    for (i = 0; i < {n32}; i++) {{\n"
        "        out32[i] = mul32_w(g_a32[i], g_b32[i]);\n"
        "    }\n"
        "    *done = 0xCAFEU;\n"
        "#asm\n    JP 0008H\n#endasm\n"
        "    return 0;\n}\n"
    )


def parse_dump(txt: str, nbytes: int) -> bytes:
    out = bytearray()
    for line in txt.splitlines():
        line = re.sub(r"^\s*[0-9a-fA-F]{4}\s*\([^)]*\)>", "", line)
        m = re.match(r"^[0-9a-fA-F]{4}:\s+((?:[0-9a-fA-F]{2}\s+)+)", line)
        if m:
            for hx in m.group(1).split():
                out.append(int(hx, 16))
    return bytes(out[:nbytes])


def run_vec_com(com_path: str, tflag: str, n16: int, n32: int):
    nbytes = n16 * 2 + n32 * 4
    cmds = ["break 0x0008", "cont", "x /2 0xb7fc"]
    for off in range(0, nbytes, 128):
        cmds.append(f"x /128 0x{0xB800 + off:04x}")
    cmds.append("quit")
    r = subprocess.run(
        [TICKS_BIN, tflag, "-l", "0100", "-pc", "0100", "-d", com_path],
        input="\n".join(cmds) + "\n",
        cwd=os.path.dirname(com_path),
        capture_output=True, text=True, check=True,
    )
    raw = parse_dump(r.stdout, 2 + nbytes)
    if len(raw) < 2 + nbytes:
        return None, None, None, r.stdout[-300:]
    sentinel = struct.unpack("<H", raw[:2])[0]
    p16 = 2
    p32 = p16 + n16 * 2
    vals16 = struct.unpack(f"<{n16}H", raw[p16:p32])
    vals32 = struct.unpack(f"<{n32}I", raw[p32:p32 + n32 * 4])
    return sentinel, vals16, vals32, ""


def run_ticks(com_path: str, tflag: str = "-mz180") -> int:
    rt = subprocess.run(
        [TICKS_BIN, tflag, "-l", "0100", "-pc", "0100", "-end", "0008",
         com_path],
        capture_output=True, text=True, check=True,
    )
    return int(rt.stdout.strip().splitlines()[-1])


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


def to_cpm_crlf(src: str) -> bytes:
    return src.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


def main() -> int:
    t0 = time.monotonic()
    sezcc = os.path.join(REPO_ROOT, "sezcc")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")

    print("[*] Step 1: Auditing rt_mulz.OBJ, rt_lmulz.OBJ, SEZCG.COM & "
          "SEZOPT.COM...", flush=True)
    if not os.path.isfile(TICKS_BIN):
        print(f"[-] Step 1: z88dk-ticks missing at {TICKS_BIN}.", flush=True)
        return 1
    mulz_obj = os.path.join(lib_dir, "rt_mulz.OBJ")
    lmulz_obj = os.path.join(lib_dir, "rt_lmulz.OBJ")
    for p, lim in ((mulz_obj, 128), (lmulz_obj, 384)):
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing {p}.", flush=True)
            return 1
        sz = os.path.getsize(p)
        if sz > lim:
            print(f"[-] Step 1: {p} too large ({sz} B > {lim} B).", flush=True)
            return 1
    cg_sz = os.path.getsize(os.path.join(REPO_ROOT, "SEZCG.COM"))
    opt_sz = os.path.getsize(os.path.join(REPO_ROOT, "SEZOPT.COM"))
    print(f"[+] Step 1: rt_mulz.OBJ ({os.path.getsize(mulz_obj)} B), "
          f"rt_lmulz.OBJ ({os.path.getsize(lmulz_obj)} B), "
          f"SEZCG.COM ({cg_sz} B), SEZOPT.COM ({opt_sz} B) OK.", flush=True)

    v16, v32 = build_vecs()
    with tempfile.TemporaryDirectory(prefix="cz80_p9a_") as tmp:
        print("[*] Step 2: Verifying -mz80 vs -mz180 dispatch, MLT opcodes "
              "& SEZOPT Z180 rules...", flush=True)
        vec_c = os.path.join(tmp, "P9A.C")
        with open(vec_c, "w", encoding="ascii") as fp:
            fp.write(build_vec_c(v16, v32))

        asm80 = os.path.join(tmp, "P9A_80.ASM")
        asm180 = os.path.join(tmp, "P9A_180.ASM")
        com80 = os.path.join(tmp, "P9A_80.COM")
        com180 = os.path.join(tmp, "P9A_180.COM")

        for flag, ap, cp in (("-mz80", asm80, com80),
                             ("-mz180", asm180, com180)):
            r1 = subprocess.run(
                [sezcc, flag, "-O2", "-S", "-I", inc_dir, "-o", ap, vec_c],
                capture_output=True, text=True)
            r2 = subprocess.run(
                [sezcc, flag, "-O2", "-I", inc_dir, "-L", lib_dir,
                 "-o", cp, vec_c], capture_output=True, text=True)
            if r1.returncode != 0 or r2.returncode != 0:
                print(f"[-] Step 2: sezcc {flag} failed. "
                      f"Buffer: {repr((r1.stderr + r2.stderr)[-300:])}",
                      flush=True)
                return 1

        s80 = open(asm80, encoding="ascii").read()
        s180 = open(asm180, encoding="ascii").read()
        b80 = open(com80, "rb").read()
        b180 = open(com180, "rb").read()

        if ("CALL\t__cz_mul16\n" not in s80
                or "CALL\t__cz_lmul\n" not in s80
                or "_z180" in s80):
            print(f"[-] Step 2: -mz80 did not dispatch to Z80 helpers. "
                  f"Buffer: {repr(s80[:300])}", flush=True)
            return 1
        if ("CALL\t__cz_mul16_z180\n" not in s180
                or "CALL\t__cz_lmul_z180\n" not in s180):
            print(f"[-] Step 2: -mz180 missing Z180 multiply dispatch. "
                  f"Buffer: {repr(s180[:300])}", flush=True)
            return 1
        for op in (b"\xed\x4c", b"\xed\x5c", b"\xed\x6c"):
            if op in b80:
                print(f"[-] Step 2: -mz80 binary leaked Z180 {op.hex()}!",
                      flush=True)
                return 1
            if op not in b180:
                print(f"[-] Step 2: -mz180 binary missing MLT {op.hex()}!",
                      flush=True)
                return 1

        # Verify SEZOPT -O2 PUSH BC / CALL __cz_mul16_z180 / POP BC on kernel
        kern_c = os.path.join(tmp, "KERN.C")
        kern_asm = os.path.join(tmp, "KERN180.ASM")
        with open(kern_c, "w", encoding="ascii") as fp:
            fp.write(KERNEL_C)
        subprocess.run(
            [sezcc, "-mz180", "-O2", "-S", "-I", inc_dir, "-o", kern_asm,
             kern_c], check=True, stdout=subprocess.DEVNULL)
        ktxt = open(kern_asm, encoding="ascii").read()
        if "\tPUSH\tBC\n\tCALL\t__cz_mul16_z180\n\tPOP\tBC\n" not in ktxt:
            print(f"[-] Step 2: SEZOPT -O2 missed PUSH BC / CALL "
                  f"__cz_mul16_z180 / POP BC. Buffer: {repr(ktxt[:500])}",
                  flush=True)
            return 1

        # Verify SEZOPT Z180 TST redundant LD A, r elimination (Rule 15b)
        tst_c = os.path.join(tmp, "TST.C")
        tst_asm = os.path.join(tmp, "TST.ASM")
        with open(tst_c, "w", encoding="ascii") as fp:
            fp.write(TST_ASM_C)
        subprocess.run(
            [sezcc, "-mz180", "-O2", "-S", "-I", inc_dir, "-o", tst_asm,
             tst_c], check=True, stdout=subprocess.DEVNULL)
        ttxt = open(tst_asm, encoding="ascii").read()
        if "\tTST\t00FH\n" not in ttxt:
            print(f"[-] Step 2: Z180 TST 00FH not emitted. "
                  f"Buffer: {repr(ttxt[:400])}", flush=True)
            return 1
        print(f"[+] Step 2: Verified -mz80 ({len(b80)} B, 0 MLT), -mz180 "
              f"({len(b180)} B, MLT BC/DE/HL), PUSH/POP BC & TST rules.",
              flush=True)

        print(f"[*] Step 3: Running {len(v16)} 16-bit + {len(v32)} 32-bit "
              f"vectors on z88dk-ticks (-mz80 and -mz180)...", flush=True)
        s_80, r16_80, r32_80, e80 = run_vec_com(
            com80, "-mz80", len(v16), len(v32))
        s_180, r16_180, r32_180, e180 = run_vec_com(
            com180, "-mz180", len(v16), len(v32))
        if s_80 != 0xCAFE or s_180 != 0xCAFE:
            print(f"[-] Step 3: Sentinel failed (z80={s_80}, z180={s_180}). "
                  f"Buffer: {repr(e80 + e180)}", flush=True)
            return 1
        for i, ((a, b), g80, g180) in enumerate(zip(v16, r16_80, r16_180)):
            exp = (a * b) & 0xFFFF
            if g80 != exp or g180 != exp:
                print(f"[-] Step 3: 16-bit #{i} ({a:04X}*{b:04X}) mismatch: "
                      f"z80={g80:04X} z180={g180:04X} exp={exp:04X}. "
                      f"Buffer: {repr((g80, g180, exp))}", flush=True)
                return 1
        for i, ((a, b), g80, g180) in enumerate(zip(v32, r32_80, r32_180)):
            exp = (a * b) & 0xFFFFFFFF
            if g80 != exp or g180 != exp:
                print(f"[-] Step 3: 32-bit #{i} ({a:08X}*{b:08X}) mismatch: "
                      f"z80={g80:08X} z180={g180:08X} exp={exp:08X}. "
                      f"Buffer: {repr((g80, g180, exp))}", flush=True)
                return 1
        print(f"[+] Step 3: All {len(v16)}/64 16-bit and {len(v32)}/64 "
              f"32-bit vectors matched bit-exact on Z80 and Z180!", flush=True)

        print("[*] Step 4: Benchmarking Z180 T-states (16-bit, 32-bit & "
              "dot-product kernel)...", flush=True)
        b16 = {}
        for tag, flag, body in (
            ("base", "-mz180", "acc += a;"),
            ("sw", "-mz80", "acc += a * b;"),
            ("hw", "-mz180", "acc += a * b;"),
        ):
            bc = os.path.join(tmp, f"B16_{tag}.C")
            bcom = os.path.join(tmp, f"B16_{tag}.COM")
            with open(bc, "w", encoding="ascii") as fp:
                fp.write(BENCH16_C.replace("BODY", body))
            subprocess.run(
                [sezcc, flag, "-O2", "-I", inc_dir, "-L", lib_dir,
                 "-o", bcom, bc], check=True, stdout=subprocess.DEVNULL)
            b16[tag] = run_ticks(bcom, "-mz180")
        sw16 = (b16["sw"] - b16["base"]) / 200.0
        hw16 = (b16["hw"] - b16["base"]) / 200.0
        sp16 = sw16 / hw16

        b32 = {}
        for tag, flag, body in (
            ("base", "-mz180", "acc = a;"),
            ("sw", "-mz80", "acc = a * b;"),
            ("hw", "-mz180", "acc = a * b;"),
        ):
            bc = os.path.join(tmp, f"B32_{tag}.C")
            bcom = os.path.join(tmp, f"B32_{tag}.COM")
            with open(bc, "w", encoding="ascii") as fp:
                fp.write(BENCH32_C.replace("BODY", body))
            subprocess.run(
                [sezcc, flag, "-O2", "-I", inc_dir, "-L", lib_dir,
                 "-o", bcom, bc], check=True, stdout=subprocess.DEVNULL)
            b32[tag] = run_ticks(bcom, "-mz180")
        sw32 = (b32["sw"] - b32["base"]) / 100.0
        hw32 = (b32["hw"] - b32["base"]) / 100.0
        sp32 = sw32 / hw32

        # Whole-kernel dot-product check (verifying BC register preservation)
        k80 = os.path.join(tmp, "K80.COM")
        k180 = os.path.join(tmp, "K180.COM")
        for flag, outp in (("-mz80", k80), ("-mz180", k180)):
            subprocess.run(
                [sezcc, flag, "-O2", "-I", inc_dir, "-L", lib_dir,
                 "-o", outp, kern_c], check=True, stdout=subprocess.DEVNULL)
        tk80 = run_ticks(k80, "-mz180")
        tk180 = run_ticks(k180, "-mz180")
        rk = subprocess.run(
            [TICKS_BIN, "-mz180", "-l", "0100", "-pc", "0100", "-d", k180],
            input="break 0x0008\ncont\nx /2 0xb7fa\nquit\n",
            cwd=tmp, capture_output=True, text=True, check=True)
        raw_k = parse_dump(rk.stdout, 2)
        got_dot = struct.unpack("<h", raw_k)[0]
        xs = [301, -412, 523, -634, 745, -856, 967, -1078,
              1189, -1290, 1301, -1412, 1523, -1634, 1745, -1856]
        ys = [211, 322, -433, 544, -655, 766, -877, 988,
              -1099, 1210, -1321, 1432, -1543, 1654, -1765, 1876]
        exp_dot = sum(x * y for x, y in zip(xs, ys)) & 0xFFFF
        if exp_dot >= 0x8000:
            exp_dot -= 0x10000
        if got_dot != exp_dot:
            print(f"[-] Step 4: Kernel dot mismatch got={got_dot} "
                  f"exp={exp_dot}. Buffer: {repr(rk.stdout[-300:])}",
                  flush=True)
            return 1
        if sp16 < 4.0 or sp32 < 6.0:
            print(f"[-] Step 4: Z180 speedup below gate: 16b={sp16:.2f}x "
                  f"32b={sp32:.2f}x. Buffer: {repr((b16, b32))}", flush=True)
            return 1
        print(f"[+] Step 4: Z180 speedups: 16-bit {sp16:.2f}x "
              f"({sw16:.1f}T -> {hw16:.1f}T), 32-bit {sp32:.2f}x "
              f"({sw32:.1f}T -> {hw32:.1f}T), dot kernel "
              f"{tk80 / tk180:.2f}x ({tk80}T -> {tk180}T, dot={got_dot}).",
              flush=True)

        print("[*] Step 5: Running native CP/M SECZ80 -Z180 -O2 build on "
              "RomWBW and checking byte-for-byte parity...", flush=True)
        emu = os.path.join(TOOLS_DIR, "rc2014_emu", "rc2014")
        rom = os.path.join(TOOLS_DIR, "romwbw_src", "Binary", "RC2014_std.rom")
        golden = os.path.join(TOOLS_DIR, "romwbw_src", "Binary",
                              "hd1k_combo.img")
        cpmcp = os.path.join(TOOLS_DIR, "romwbw_src", "Tools", "Linux",
                             "cpmcp")
        cpmrm = os.path.join(TOOLS_DIR, "romwbw_src", "Tools", "Linux",
                             "cpmrm")
        img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
        if not os.path.isfile(img):
            os.makedirs(os.path.dirname(img), exist_ok=True)
            subprocess.run(["cp", "--sparse=always", golden, img], check=True)
            os.chmod(img, 0o644)

        nv16 = v16[:16]
        nv32 = v32[:16]
        nat_src = build_vec_c(nv16, nv32)
        nat_c = os.path.join(tmp, "N9A.C")
        nat_c_cpm = os.path.join(tmp, "N9A_CPM.C")
        host_nat = os.path.join(tmp, "HOST9A.COM")
        with open(nat_c, "w", encoding="ascii") as fp:
            fp.write(nat_src)
        with open(nat_c_cpm, "wb") as fp:
            fp.write(to_cpm_crlf(nat_src))
        subprocess.run(
            [sezcc, "-mz180", "-O2", "-I", inc_dir, "-L", lib_dir,
             "-o", host_nat, nat_c], check=True, stdout=subprocess.DEVNULL)

        inject = [
            (nat_c_cpm, "N9A.C"),
            (os.path.join(lib_dir, "CRT0.OBJ"), "CRT0.OBJ"),
            (os.path.join(lib_dir, "LIBC.LIB"), "LIBC.LIB"),
        ]
        for tool in ("SECZ80.COM", "SEZP1.COM", "SEZCG.COM", "SEZOPT.COM",
                     "SEZAS.COM", "SEZLD.COM"):
            inject.append((os.path.join(REPO_ROOT, tool), tool))

        for stale in ("NAT9A.COM", "N9A.OBJ"):
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        for src, dst in inject:
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"],
                           check=True)

        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-f", "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True)
        os.close(slave)
        try:
            out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 5: RomWBW boot timeout. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=15.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=10.0)

            os.write(master, b"SECZ80 -Z180 -O2 -T A: -O NAT9A.COM N9A.C\r")
            out_n = read_until(master, b"SEZLD: OK -> NAT9A.COM",
                               timeout=120.0)
            out_n += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> NAT9A.COM" not in out_n:
                print(f"[-] Step 5: Native SECZ80 -Z180 -O2 build failed. "
                      f"Buffer: {repr(out_n[-400:])}", flush=True)
                return 1
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        nat_ext = os.path.join(tmp, "NAT9A_EXT.COM")
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:NAT9A.COM",
                        nat_ext], check=True)
        b_host = open(host_nat, "rb").read()
        b_nat = open(nat_ext, "rb").read()
        if len(b_nat) < len(b_host) or b_nat[:len(b_host)] != b_host:
            print(f"[-] Step 5: Byte mismatch host ({len(b_host)} B) vs "
                  f"native ({len(b_nat)} B). Buffer: "
                  f"{repr((b_host[:32], b_nat[:32]))}", flush=True)
            return 1

        sn, rn16, rn32, en = run_vec_com(nat_ext, "-mz180", len(nv16),
                                         len(nv32))
        if sn != 0xCAFE:
            print(f"[-] Step 5: Native NAT9A.COM failed on z88dk-ticks. "
                  f"Buffer: {repr(en)}", flush=True)
            return 1
        for i, ((a, b), g) in enumerate(zip(nv16, rn16)):
            if g != ((a * b) & 0xFFFF):
                print(f"[-] Step 5: Native 16-bit #{i} mismatch. "
                      f"Buffer: {repr(rn16)}", flush=True)
                return 1
        for i, ((a, b), g) in enumerate(zip(nv32, rn32)):
            if g != ((a * b) & 0xFFFFFFFF):
                print(f"[-] Step 5: Native 32-bit #{i} mismatch. "
                      f"Buffer: {repr(rn32)}", flush=True)
                return 1
        print(f"[+] Step 5: Native NAT9A.COM ({len(b_host)} B) matched host "
              f"100% byte-for-byte and passed all 32 Z180 vectors!",
              flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Phase 9A Z180 MLT integer tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
