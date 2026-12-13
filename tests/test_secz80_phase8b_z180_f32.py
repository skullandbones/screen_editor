#!/usr/bin/env python3
"""
tests/test_secz80_phase8b_z180_f32.py - SECZ80 Phase 8B Z180 MLT f32_mul Suite

Validates the Z180 hardware MLT-accelerated IEEE-754 single-precision multiply
(f32_mul_z180 in tools/secz80/libfloat/f32_mulz.c) and SEZCG -Z180 dispatch:
1. Audits f32_mulz.OBJ footprint and SEZCG.COM CCP headroom.
2. Verifies -mz80 links pure Z80 _f32_mul (zero Z180 MLT opcodes) while
   -mz180 dispatches float '*' to _f32_mul_z180 (linking hardware MLT).
3. Verifies 100 IEEE-754 vectors (ties-to-even, sticky P0/P1/P2, max carries,
   round-into-exp, Inf/NaN/0/ovf/udf, and 60 dense random pairs) bit-exact on
   z88dk-ticks -mz180 and -mz80 against the Python IEEE-754 oracle.
4. Benchmarks pure Z180 T-states of f32_mul vs f32_mul_z180 (asserts >= 2.0x).
5. Runs native CP/M SECZ80 -Z180 -O2 on RomWBW, verifies 100% byte-for-byte
   parity against host sezcc -mz180 -O2, and executes the native binary on
   z88dk-ticks -mz180.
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

EDGE_VECS = [
    (0x3FC00000, 0x40100000),  # 1.5 * 2.25
    (0xC0490FDB, 0x402DF854),  # -pi * e
    (0xBE000000, 0xC0EAAAAB),  # -0.125 * -7.3333335
    (0x3F800000, 0x42F6E979),  # 1.0 * 123.456 (pow2 LHS fast path)
    (0x42F6E979, 0x40000000),  # 123.456 * 2.0 (pow2 RHS fast path)
    (0x00000000, 0x422A0000),  # 0.0 * 42.5
    (0x422A0000, 0x00000000),  # 42.5 * 0.0
    (0x3FFFFFFF, 0x3FFFFFFF),  # max mantissa * max mantissa
    (0x407FFFFF, 0x407FFFFF),  # max mantissa exp+1
    (0x3F800001, 0x3F800001),  # sticky in P0
    (0x3F800800, 0x3F800800),  # tie even -> round down
    (0x3F801000, 0x3F800800),  # tie odd  -> round up
    (0x3F801800, 0x3F800800),  # tie even -> round down
    (0x3F800801, 0x3F800800),  # > tie (sticky in P1) -> round up
    (0x3F800800, 0x3F800801),  # > tie (sticky in P1) -> round up
    (0x3F800900, 0x3F800800),  # tie boundary
    (0x3F800880, 0x3F800800),  # tie boundary
    (0x3FB504F3, 0x3FB504F3),  # sqrt(2)^2 < 2
    (0x3FB504F4, 0x3FB504F4),  # sqrt(2)^2 >= 2 (hi norm)
    (0x3F800001, 0x3FFFFFFF),  # 1+ulp * 2-ulp
    (0x3FAAAAAB, 0x3FC00000),  # (4/3) * 1.5
    (0x3FFFFFFF, 0x3F800001),  # 2-ulp * 1+ulp
    (0x3FFFFFFF, 0x3F800002),  # rounding carry into exponent
    (0x7F000000, 0x41000000),  # +overflow -> +Inf
    (0xFF000000, 0x41000000),  # -overflow -> -Inf
    (0x01000000, 0x3E000000),  # underflow -> 0
    (0x7F800000, 0x40000000),  # +Inf * 2.0 -> +Inf
    (0x40000000, 0x7F800000),  # 2.0 * +Inf -> +Inf
    (0x7FC00000, 0x40000000),  # NaN * 2.0 -> NaN
    (0x40000000, 0x7FC00000),  # 2.0 * NaN -> NaN
    (0x3F9E3779, 0x40490FDB),  # golden * pi
    (0x3EAAAAAB, 0x42F6E979),  # (1/3) * 123.456
    (0x41234567, 0x3D89ABCD),  # dense mantissas
    (0x3FFFFF01, 0x3FFFFF01),  # high mantissa carry
    (0x3F80FF00, 0x3F80FF00),  # mid byte pattern
    (0x3FFF00FF, 0x3FFF00FF),  # alternating bytes
    (0x3F818181, 0x3FFEFEFE),  # sticky + hi norm
    (0x3FC3C3C3, 0x3FD5D5D5),  # general dense pattern
    (0x3FFFFF80, 0x3FFFFF80),  # near-max tie
    (0x3F800001, 0x3FC00001),  # P0 sticky with odd guard
]

BENCH_C = r'''
#include <float32.h>
static f32_t g_a = 0x40490FDBUL;
static f32_t g_b = 0x402DF854UL;
static f32_t g_r;

static f32_t nop_f32(f32_t a, f32_t b)
{
    return a;
}

int main(void)
{
    unsigned int i;
    f32_t acc;
    acc = g_a;
    for (i = 0; i < 100; i++) {
        acc = FUNC(g_a, g_b);
    }
    g_r = acc;
#asm
    JP 0008H
#endasm
    return 0;
}
'''


def build_vectors():
    vecs = list(EDGE_VECS)
    rng = random.Random(0x5EC28018)
    for _ in range(60):
        sa = rng.choice([0, 0x80000000])
        sb = rng.choice([0, 0x80000000])
        ea = rng.randint(40, 210)
        eb = rng.randint(40, 210)
        ma = rng.randint(0, 0x7FFFFF)
        mb = rng.randint(0, 0x7FFFFF)
        vecs.append((sa | (ea << 23) | ma, sb | (eb << 23) | mb))
    return vecs


def py_f32_mul(a: int, b: int) -> int:
    fa = struct.unpack("<f", struct.pack("<I", a))[0]
    fb = struct.unpack("<f", struct.pack("<I", b))[0]
    fr = fa * fb
    try:
        u = struct.unpack("<I", struct.pack("<f", fr))[0]
    except OverflowError:
        return ((a ^ b) & 0x80000000) | 0x7F800000
    if (u & 0x7F800000) == 0:
        return 0
    if (u & 0x7F800000) == 0x7F800000 and (u & 0x007FFFFF) != 0:
        return 0x7FC00000
    return u


def fmt_arr(vals):
    rows = []
    for i in range(0, len(vals), 4):
        rows.append("    " + ", ".join(f"0x{v:08X}UL" for v in vals[i:i + 4]))
    return ",\n".join(rows)


def build_vec_c(vecs) -> str:
    n = len(vecs)
    a_init = fmt_arr([a for a, _ in vecs])
    b_init = fmt_arr([b for _, b in vecs])
    return (
        "#include <float32.h>\n"
        f"static unsigned long g_a[{n}] = {{\n{a_init}\n}};\n"
        f"static unsigned long g_b[{n}] = {{\n{b_init}\n}};\n\n"
        "static unsigned long mul_wrap(unsigned long a, unsigned long b)\n"
        "{\n"
        "    float fa, fb, fr;\n"
        "    unsigned long *pa = (unsigned long *)&fa;\n"
        "    unsigned long *pb = (unsigned long *)&fb;\n"
        "    unsigned long *pr = (unsigned long *)&fr;\n"
        "    *pa = a;\n"
        "    *pb = b;\n"
        "    fr = fa * fb;\n"
        "    return *pr;\n"
        "}\n\n"
        "int main(void)\n"
        "{\n"
        "    unsigned int i;\n"
        "    unsigned long *gots = (unsigned long *)0xB800;\n"
        "    unsigned int *done = (unsigned int *)0xB7FC;\n"
        f"    for (i = 0; i < {n}; i++) {{\n"
        "        gots[i] = mul_wrap(g_a[i], g_b[i]);\n"
        "    }\n"
        "    *done = 0xCAFEU;\n"
        "#asm\n"
        "    JP 0008H\n"
        "#endasm\n"
        "    return 0;\n"
        "}\n"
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


def run_vec_com(com_path: str, tflag: str, nvecs: int):
    nbytes = nvecs * 4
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
        return None, None, r.stdout[-300:]
    sentinel = struct.unpack("<H", raw[:2])[0]
    vals = struct.unpack(f"<{nvecs}I", raw[2:2 + nbytes])
    return sentinel, vals, ""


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
    lf_dir = os.path.join(REPO_ROOT, "tools", "secz80", "libfloat")

    print("[*] Step 1: Auditing f32_mulz.OBJ, LIBFLOAT.LIB, and SEZCG.COM...",
          flush=True)
    if not os.path.isfile(TICKS_BIN):
        print(f"[-] Step 1: z88dk-ticks missing at {TICKS_BIN}.", flush=True)
        return 1
    mulz_obj = os.path.join(lf_dir, "f32_mulz.OBJ")
    if not os.path.isfile(mulz_obj):
        print(f"[-] Step 1: Missing {mulz_obj}.", flush=True)
        return 1
    mulz_sz = os.path.getsize(mulz_obj)
    if mulz_sz > 1024:
        print(f"[-] Step 1: f32_mulz.OBJ too large ({mulz_sz} B > 1024 B).",
              flush=True)
        return 1
    sezcg_com = os.path.join(REPO_ROOT, "SEZCG.COM")
    sezcg_sz = os.path.getsize(sezcg_com)
    if sezcg_sz > 50000:
        print(f"[-] Step 1: SEZCG.COM unexpectedly large ({sezcg_sz} B).",
              flush=True)
        return 1
    print(f"[+] Step 1: f32_mulz.OBJ ({mulz_sz} B) and SEZCG.COM "
          f"({sezcg_sz} B) verified.", flush=True)

    vecs = build_vectors()
    with tempfile.TemporaryDirectory(prefix="cz80_p8b_") as tmp:
        print("[*] Step 2: Verifying -mz80 vs -mz180 codegen and MLT "
              "opcodes...", flush=True)
        vec_c = os.path.join(tmp, "P8B.C")
        with open(vec_c, "w", encoding="ascii") as fp:
            fp.write(build_vec_c(vecs))

        asm80 = os.path.join(tmp, "P8B_80.ASM")
        asm180 = os.path.join(tmp, "P8B_180.ASM")
        com80 = os.path.join(tmp, "P8B_80.COM")
        com180 = os.path.join(tmp, "P8B_180.COM")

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
        if ("CALL\t_f32_mul\n" not in s80
                or "CALL\t_f32_mul_z180\n" in s80):
            print(f"[-] Step 2: -mz80 did not dispatch to _f32_mul. "
                  f"Buffer: {repr(s80[:300])}", flush=True)
            return 1
        if "CALL\t_f32_mul_z180\n" not in s180 or "CALL\t_f32_mul\n" in s180:
            print(f"[-] Step 2: -mz180 did not dispatch to _f32_mul_z180. "
                  f"Buffer: {repr(s180[:300])}", flush=True)
            return 1
        if b"\xed\x5c" in b80 or b"\xed\x6c" in b80:
            print("[-] Step 2: -mz80 binary unexpectedly contains Z180 MLT!",
                  flush=True)
            return 1
        if b"\xed\x5c" not in b180 or b"\xed\x6c" not in b180:
            print("[-] Step 2: -mz180 binary missing Z180 MLT DE/HL opcodes!",
                  flush=True)
            return 1
        print(f"[+] Step 2: Verified -mz80 -> _f32_mul ({len(b80)} B, 0 MLT) "
              f"and -mz180 -> _f32_mul_z180 ({len(b180)} B, MLT linked).",
              flush=True)

        print(f"[*] Step 3: Running {len(vecs)} bit-exact IEEE-754 vectors "
              f"on z88dk-ticks (-mz80 and -mz180)...", flush=True)
        sent80, vals80, err80 = run_vec_com(com80, "-mz80", len(vecs))
        sent180, vals180, err180 = run_vec_com(com180, "-mz180", len(vecs))
        if sent80 != 0xCAFE or sent180 != 0xCAFE:
            print(f"[-] Step 3: Sentinel failed (z80={sent80}, z180={sent180})"
                  f". Buffer: {repr(err80 + err180)}", flush=True)
            return 1
        for idx, ((a, b), v80, v180) in enumerate(zip(vecs, vals80, vals180)):
            exp = py_f32_mul(a, b)
            if v80 != exp or v180 != exp:
                print(f"[-] Step 3: Vector #{idx} mismatch "
                      f"({a:08X}*{b:08X}): z80={v80:08X} z180={v180:08X} "
                      f"exp={exp:08X}. Buffer: {repr((v80, v180, exp))}",
                      flush=True)
                return 1
        print(f"[+] Step 3: All {len(vecs)}/{len(vecs)} vectors matched "
              f"IEEE-754 bit-for-bit on both Z80 and Z180!", flush=True)

        print("[*] Step 4: Benchmarking Z180 T-states (f32_mul vs "
              "f32_mul_z180)...", flush=True)
        t_res = {}
        for name, fn in (("base", "nop_f32"),
                         ("sw", "f32_mul"),
                         ("hw", "f32_mul_z180")):
            bc = os.path.join(tmp, f"B_{name}.C")
            bcom = os.path.join(tmp, f"B_{name}.COM")
            with open(bc, "w", encoding="ascii") as fp:
                fp.write(BENCH_C.replace("FUNC", fn))
            subprocess.run(
                [sezcc, "-mz180", "-O2", "-I", inc_dir, "-L", lib_dir,
                 "-o", bcom, bc], check=True, stdout=subprocess.DEVNULL)
            rt = subprocess.run(
                [TICKS_BIN, "-mz180", "-l", "0100", "-pc", "0100",
                 "-end", "0008", bcom],
                capture_output=True, text=True, check=True)
            t_res[name] = int(rt.stdout.strip().splitlines()[-1])
        sw_net = (t_res["sw"] - t_res["base"]) / 100.0
        hw_net = (t_res["hw"] - t_res["base"]) / 100.0
        speedup = sw_net / hw_net
        if speedup < 2.0:
            print(f"[-] Step 4: Z180 speedup {speedup:.2f}x < 2.0x "
                  f"(sw={sw_net:.1f}T hw={hw_net:.1f}T). Buffer: {repr(t_res)}",
                  flush=True)
            return 1
        print(f"[+] Step 4: Z180 pure multiply speedup {speedup:.2f}x "
              f"({sw_net:.1f} T -> {hw_net:.1f} T/mul).", flush=True)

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

        # Compact 16-vector source for fast native CP/M compile & verification
        nat_vecs = vecs[:16]
        nat_c = os.path.join(tmp, "N8B.C")
        nat_c_cpm = os.path.join(tmp, "N8B_CPM.C")
        host_nat_com = os.path.join(tmp, "HOST8B.COM")
        nat_src = build_vec_c(nat_vecs)
        with open(nat_c, "w", encoding="ascii") as fp:
            fp.write(nat_src)
        with open(nat_c_cpm, "wb") as fp:
            fp.write(to_cpm_crlf(nat_src))
        subprocess.run(
            [sezcc, "-mz180", "-O2", "-I", inc_dir, "-L", lib_dir,
             "-o", host_nat_com, nat_c], check=True, stdout=subprocess.DEVNULL)

        hdr_f32 = os.path.join(tmp, "FLOAT32.H")
        with open(os.path.join(inc_dir, "float32.h"), encoding="ascii") as fi:
            with open(hdr_f32, "wb") as fo:
                fo.write(to_cpm_crlf(fi.read()))

        inject = [
            (nat_c_cpm, "N8B.C"),
            (hdr_f32, "FLOAT32.H"),
            (os.path.join(lib_dir, "CRT0.OBJ"), "CRT0.OBJ"),
            (os.path.join(lib_dir, "LIBC.LIB"), "LIBC.LIB"),
            (os.path.join(lib_dir, "LIBFLOAT.LIB"), "LIBFLOAT.LIB"),
        ]
        for tool in ("SECZ80.COM", "SEZP1.COM", "SEZCG.COM", "SEZOPT.COM",
                     "SEZAS.COM", "SEZLD.COM"):
            inject.append((os.path.join(REPO_ROOT, tool), tool))

        for stale in ("NAT8B.COM", "N8B.OBJ"):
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

            os.write(master, b"SECZ80 -Z180 -O2 -T A: -O NAT8B.COM N8B.C\r")
            out_n = read_until(master, b"SEZLD: OK -> NAT8B.COM",
                               timeout=120.0)
            out_n += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> NAT8B.COM" not in out_n:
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

        nat_ext = os.path.join(tmp, "NAT8B_EXT.COM")
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:NAT8B.COM",
                        nat_ext], check=True)
        b_host = open(host_nat_com, "rb").read()
        b_nat = open(nat_ext, "rb").read()
        if len(b_nat) < len(b_host) or b_nat[:len(b_host)] != b_host:
            print(f"[-] Step 5: Byte mismatch host ({len(b_host)} B) vs "
                  f"native ({len(b_nat)} B). Buffer: "
                  f"{repr((b_host[:32], b_nat[:32]))}", flush=True)
            return 1

        s_nat, v_nat, e_nat = run_vec_com(nat_ext, "-mz180", len(nat_vecs))
        if s_nat != 0xCAFE:
            print(f"[-] Step 5: Native NAT8B.COM failed on z88dk-ticks -mz180. "
                  f"Buffer: {repr(e_nat)}", flush=True)
            return 1
        for idx, ((a, b), got) in enumerate(zip(nat_vecs, v_nat)):
            exp = py_f32_mul(a, b)
            if got != exp:
                print(f"[-] Step 5: Native vector #{idx} mismatch "
                      f"got={got:08X} exp={exp:08X}. Buffer: {repr(v_nat)}",
                      flush=True)
                return 1
        print(f"[+] Step 5: Native NAT8B.COM ({len(b_host)} B) matched host "
              f"100% byte-for-byte and passed all 16 Z180 vectors!",
              flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Phase 8B Z180 MLT f32_mul tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
