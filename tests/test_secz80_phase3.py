#!/usr/bin/env python3
"""
tests/test_secz80_phase3.py - SECZ80 Phase 3 Multi-File, Linker, LIBC & Driver

Validates all Phase 3 deliverables end-to-end:
1. Multi-file C project (3 TUs + shared header + static isolation + extern
   globals + BSS zero-init + <string.h>/<stdlib.h>/<cpm.h> from LIBC.LIB)
   built via host secz80 driver at both -O0 and -O1 vs host gcc ground truth.
2. Dead-code stripping: minimal puts() binary links ONLY needed LIBC modules.
3. CP/M 3 / SE.COM .PRL output (-prl) + .MAP symbol map (-m) verification,
   including 256-byte Digital Research header and relocation bitmap checks.
4. Native CP/M SEZAR.COM archive inspection (SEZAR T LIBC.LIB) on RomWBW.
5. 100% Native CP/M multi-file build orchestrated by SECZ80.COM via A:$$$.SUB
   (SEZCC1.COM -> SEZOPT.COM -> SEZAS.COM -> SEZLD.COM + CRT0.OBJ + LIBC.LIB)
   running inside RomWBW CP/M, verifying output AND 100% byte-for-byte
   identity against host-built MULTI1.COM!
"""

import os
import pty
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

HOST_SHIM_H = """\
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#define __fastcall
#define __naked
static void print_int(int16_t v) { printf("%d", (int)v); }
static void print_uint(uint16_t v) { printf("%u", (unsigned)v); }
static void print_hex(uint16_t v) { printf("%04X", (unsigned)v); }
static void print_long(int32_t v) { printf("%ld", (long)v); }
static void print_ulong(uint32_t v) { printf("%lu", (unsigned long)v); }
"""

COMMON_H = """\
#ifndef COMMON_H
#define COMMON_H

struct Vec2 {
    short x;
    short y;
};

extern int g_scale;
extern int g_arr[4];

int vec_dot(struct Vec2 *a, struct Vec2 *b);
int math_secret(int v);
unsigned long long_mix(unsigned long a, unsigned long b);
int str_suite(void);

#endif
"""

MATHMOD_C = """\
#include <stdio.h>
#include "COMMON.H"

int g_scale = 5;

static int secret(int x)
{
    return x * 3 + 1;
}

int math_secret(int v)
{
    return secret(v);
}

int vec_dot(struct Vec2 *a, struct Vec2 *b)
{
    return (a->x * b->x + a->y * b->y) * g_scale;
}

unsigned long long_mix(unsigned long a, unsigned long b)
{
    return (a / b) + (a % b);
}
"""

STRMOD_C = """\
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "COMMON.H"

static int secret(int x)
{
    return x * 7 + 2;
}

int str_suite(void)
{
    char buf[24];
    char cpy[24];
    int s = 0;

    strcpy(buf, "SECZ80-Z80");
    s += (int)strlen(buf);
    memcpy(cpy, buf, 9);
    if (strcmp(buf, cpy) == 0) s += 100;
    if (strcmp("ABC", "ABD") < 0) s += 10;
    if (strcmp("ABD", "ABC") > 0) s += 20;
    memset(cpy, 'Z', 4);
    cpy[4] = 0;
    if (memcmp(cpy, "ZZZZ", 4) == 0) s += 30;
    if (memcmp("ABX", "ABY", 3) < 0) s += 40;
    s += abs(-17) + abs(5);
    s += atoi("  -42") + atoi("123");
    g_arr[2] = secret(3);
    return s;
}
"""

MAINMOD_C = """\
#include <stdio.h>
#include "COMMON.H"

int g_arr[4];

int main(void)
{
    struct Vec2 v1, v2;
    int bss_ok;
    unsigned long lm;

    bss_ok = (g_arr[0] == 0 && g_arr[1] == 0 &&
              g_arr[2] == 0 && g_arr[3] == 0);
    v1.x = 3; v1.y = 4;
    v2.x = 2; v2.y = -1;

    puts("SECZ80 PHASE3 MULTI");
    print_int(bss_ok); putchar(' ');
    print_int(g_scale); putchar(' ');
    print_int(vec_dot(&v1, &v2)); putchar(' ');
    print_int(math_secret(4)); putchar(' ');
    print_int(str_suite()); putchar(' ');
    print_int(g_arr[2]); putchar(' ');
    lm = long_mix(0xFFFFFFFFUL, 65537UL);
    print_ulong(lm); putchar('\\n');
    return 0;
}
"""

TINY_C = """\
#include <stdio.h>
int main(void)
{
    puts("TINY_OK");
    return 0;
}
"""


def read_until(fd: int, marker: bytes, timeout: float = 20.0) -> bytes:
    buf = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rem = deadline - time.time()
        r, _, _ = select.select([fd], [], [], min(0.25, max(0.01, rem)))
        if r:
            try:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf += chunk
                if marker in buf:
                    return buf
            except OSError:
                break
    return buf


def norm_lines(raw: bytes, cmd: str) -> str:
    txt = raw.decode("latin-1", errors="replace").replace("\r\n", "\n")
    txt = txt.replace("\r", "\n")
    out = []
    for ln in txt.split("\n"):
        s = ln.strip()
        if not s or s == cmd or s.endswith("C>"):
            continue
        out.append(s)
    return "\n".join(out)


def to_cpm_crlf(src: str) -> bytes:
    return src.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


def main() -> int:
    t0 = time.monotonic()
    print("[*] Step 1: Verifying Phase 3 binaries, LIBC.LIB, and RomWBW...",
          flush=True)
    secz80 = os.path.join(REPO_ROOT, "sezcc")
    sezld = os.path.join(REPO_ROOT, "sezld")
    sezar = os.path.join(REPO_ROOT, "sezar")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    crt0_obj = os.path.join(lib_dir, "CRT0.OBJ")
    libc_lib = os.path.join(lib_dir, "LIBC.LIB")
    cpm_bins = [os.path.join(REPO_ROOT, b) for b in (
        "SECZ80.COM", "SEZP1.COM", "SEZCG.COM", "SEZOPT.COM", "SEZAS.COM",
        "SEZLD.COM", "SEZAR.COM"
    )]

    emu = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "rc2014_emu", "rc2014"
    ))
    rom = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "romwbw_src", "Binary",
        "RC2014_std.rom"
    ))
    golden = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "romwbw_src", "Binary",
        "hd1k_combo.img"
    ))
    cpmcp = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "romwbw_src", "Tools",
        "Linux", "cpmcp"
    ))
    cpmrm = os.path.abspath(os.path.join(
        REPO_ROOT, "..", "..", "tools", "romwbw_src", "Tools",
        "Linux", "cpmrm"
    ))
    img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    if not os.path.isfile(img):
        os.makedirs(os.path.dirname(img), exist_ok=True)
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)

    req = [secz80, sezld, sezar, crt0_obj, libc_lib, emu, rom, cpmcp]
    for p in req + cpm_bins:
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing required file: {p}", flush=True)
            return 1
    print("[+] Step 1: All Phase 3 host/CP/M binaries & LIBC.LIB verified.",
          flush=True)

    with tempfile.TemporaryDirectory(prefix="cz80_p3_") as tmp:
        print("[*] Step 2: Building host gcc ground truth & multi-file "
              "-O0/-O1/PRL/TINY targets...", flush=True)

        # Write 3-file C project
        for name, body in (("COMMON.H", COMMON_H), ("MATHMOD.C", MATHMOD_C),
                           ("STRMOD.C", STRMOD_C), ("MAINMOD.C", MAINMOD_C),
                           ("TINY.C", TINY_C)):
            with open(os.path.join(tmp, name), "w") as fp:
                fp.write(body)

        # Build host gcc ground truth
        gcc_dir = os.path.join(tmp, "gcc")
        os.makedirs(gcc_dir)
        with open(os.path.join(gcc_dir, "COMMON.H"), "w") as fp:
            fp.write(COMMON_H)
        gcc_srcs = []
        for name, body in (("mathmod.c", MATHMOD_C), ("strmod.c", STRMOD_C),
                           ("mainmod.c", MAINMOD_C)):
            p = os.path.join(gcc_dir, name)
            clean = body.replace("#include <stdio.h>", "")
            clean = clean.replace("#include <string.h>", "")
            clean = clean.replace("#include <stdlib.h>", "")
            patched = HOST_SHIM_H + clean
            with open(p, "w") as fp:
                fp.write(patched)
            gcc_srcs.append(p)
        gcc_bin = os.path.join(gcc_dir, "multi_gcc")
        subprocess.run(["gcc", "-O2", "-I", gcc_dir, "-o", gcc_bin] + gcc_srcs,
                       check=True)
        exp_out = subprocess.check_output([gcc_bin]).decode("ascii").strip()

        # Build MULTI0.COM (-O0), MULTI1.COM (-O1), MULTIP.PRL (-O1 -prl -m)
        m_srcs = [os.path.join(tmp, f) for f in (
            "MAINMOD.C", "MATHMOD.C", "STRMOD.C"
        )]
        multi0 = os.path.join(tmp, "MULTI0.COM")
        multi1 = os.path.join(tmp, "MULTI1.COM")
        multip = os.path.join(tmp, "MULTIP.PRL")
        multim = os.path.join(tmp, "MULTIP.MAP")
        tiny_com = os.path.join(tmp, "TINY.COM")

        for cmd_args in (
            [secz80, "-O0", "-I", inc_dir, "-L", lib_dir,
             "-o", multi0] + m_srcs,
            [secz80, "-O1", "-I", inc_dir, "-L", lib_dir,
             "-o", multi1] + m_srcs,
            [secz80, "-O1", "-prl", "-m", "-I", inc_dir, "-L", lib_dir,
             "-o", multip] + m_srcs,
            [secz80, "-O1", "-I", inc_dir, "-L", lib_dir, "-o", tiny_com,
             os.path.join(tmp, "TINY.C")],
        ):
            r = subprocess.run(cmd_args, capture_output=True, text=True)
            if r.returncode != 0:
                print(f"[-] Step 2: Command failed: {cmd_args}\n"
                      f"Buffer: {r.stdout + r.stderr}", flush=True)
                return 1

        sz0 = os.path.getsize(multi0)
        sz1 = os.path.getsize(multi1)
        sz_tiny = os.path.getsize(tiny_com)
        if sz_tiny > 180:
            print(f"[-] Step 2: Dead-code stripping failed: TINY.COM is "
                  f"{sz_tiny} B (> 180 B).", flush=True)
            return 1
        print(f"[+] Step 2: Multi-file builds OK: MULTI0={sz0}B, "
              f"MULTI1={sz1}B, TINY={sz_tiny}B (dead-code stripped).",
              flush=True)

        print("[*] Step 3: Validating CP/M 3 .PRL header, relocation bitmap, "
              "and .MAP file...", flush=True)
        with open(multip, "rb") as fp:
            prl_data = fp.read()
        prog_sz = struct.unpack_from("<H", prl_data, 0x01)[0]
        bss_sz = struct.unpack_from("<H", prl_data, 0x04)[0]
        abi_ver = struct.unpack_from("<H", prl_data, 0x1E)[0]
        bmp_sz = (prog_sz + 7) // 8
        exp_prl_sz = 256 + prog_sz + bmp_sz
        if (len(prl_data) != exp_prl_sz or prog_sz != sz1 or
                bss_sz < 8 or abi_ver != 0x0117):
            print(f"[-] Step 3: Invalid PRL layout: len={len(prl_data)} "
                  f"exp={exp_prl_sz} prog={prog_sz} bss={bss_sz} "
                  f"abi={abi_ver:#x}", flush=True)
            return 1
        bmp = prl_data[256 + prog_sz:]
        reloc_bits = sum(bin(b).count("1") for b in bmp)
        if reloc_bits < 15:
            print(f"[-] Step 3: Too few PRL relocation bits: {reloc_bits}",
                  flush=True)
            return 1
        with open(multim, "r") as fp:
            map_txt = fp.read()
        for sym in ("_main", "_vec_dot", "_str_suite", "_G_g_scale",
                    "_strlen", "_memcpy"):
            if sym not in map_txt:
                print(f"[-] Step 3: Missing symbol {sym} in MULTIP.MAP. "
                      f"Buffer: {repr(map_txt[:300])}", flush=True)
                return 1
        print(f"[+] Step 3: MULTIP.PRL verified (prog={prog_sz}B, "
              f"bss={bss_sz}B, {reloc_bits} page-relocs) + MULTIP.MAP OK.",
              flush=True)

        print("[*] Step 4: Injecting Phase 3 toolchain, LIBC.LIB & sources "
              "onto workspace disk...", flush=True)
        to_inject = [
            (multi0, "MULTI0.COM"),
            (multi1, "MULTI1.COM"),
            (tiny_com, "TINY.COM"),
            (crt0_obj, "CRT0.OBJ"),
            (libc_lib, "LIBC.LIB"),
        ]
        for b in cpm_bins:
            to_inject.append((b, os.path.basename(b)))
        for h in ("stdio.h", "cpm.h", "io.h", "string.h", "stdlib.h"):
            hp = os.path.join(tmp, h.upper())
            with open(os.path.join(inc_dir, h), "r") as fi:
                with open(hp, "wb") as fo:
                    fo.write(to_cpm_crlf(fi.read()))
            to_inject.append((hp, h.upper()))
        for name, body in (("COMMON.H", COMMON_H), ("MATHMOD.C", MATHMOD_C),
                           ("STRMOD.C", STRMOD_C), ("MAINMOD.C", MAINMOD_C)):
            sp = os.path.join(tmp, "CPM_" + name)
            with open(sp, "wb") as fo:
                fo.write(to_cpm_crlf(body))
            to_inject.append((sp, name))

        for stale in ("NAT3.COM", "NAT3.MAP", "MAINMOD.OBJ",
                      "MATHMOD.OBJ", "STRMOD.OBJ"):
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        for src_p, cpm_name in to_inject:
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{cpm_name}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, src_p,
                            f"0:{cpm_name}"], check=True)
        print("[+] Step 4: Workspace CP/M disk prepared on Drive C:.",
              flush=True)

        print("[*] Step 5: Running MULTI0/MULTI1/TINY, SEZAR.COM, and native "
              "SECZ80.COM multi-file build on RomWBW...", flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 5: RomWBW boot failed. Buffer: {repr(out)}",
                      flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=15.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=10.0)

            for cmd, expected in (("MULTI0", exp_out), ("MULTI1", exp_out),
                                  ("TINY", "TINY_OK")):
                os.write(master, f"{cmd}\r".encode("ascii"))
                raw = read_until(master, b"C>", timeout=20.0)
                got = norm_lines(raw, cmd)
                if got != expected:
                    print(f"[-] Step 5: {cmd} mismatch!\n"
                          f"  Expected: {repr(expected)}\n"
                          f"  Got     : {repr(got)}\n"
                          f"  Buffer  : {repr(raw[-300:])}", flush=True)
                    return 1

            # Verify native SEZAR.COM archive listing
            os.write(master, b"SEZAR T LIBC.LIB\r")
            out_ar = read_until(master, b"C>", timeout=20.0)
            if b"STR_LEN.OBJ" not in out_ar or b"MEM_CPY.OBJ" not in out_ar:
                print(f"[-] Step 5: Native SEZAR T LIBC.LIB failed. "
                      f"Buffer: {repr(out_ar[-300:])}", flush=True)
                return 1

            # Run 100% native 3-file build via SECZ80.COM (uses A: RAM disk!)
            drv_cmd = (
                b"SECZ80 -O1 -T A: -M -O NAT3.COM "
                b"MAINMOD.C MATHMOD.C STRMOD.C\r"
            )
            os.write(master, drv_cmd)
            out_drv = read_until(master, b"SEZLD: OK -> NAT3.COM",
                                 timeout=600.0)
            out_drv += read_until(master, b"C>", timeout=20.0)
            if b"SEZLD: OK -> NAT3.COM" not in out_drv:
                print(f"[-] Step 5: Native SECZ80.COM pipeline failed. "
                      f"Buffer: {repr(out_drv[-500:])}", flush=True)
                return 1

            # Execute natively compiled & linked NAT3.COM!
            os.write(master, b"NAT3\r")
            raw_nat = read_until(master, b"C>", timeout=20.0)
            got_nat = norm_lines(raw_nat, "NAT3")
            if got_nat != exp_out:
                print(f"[-] Step 5: Native NAT3.COM output mismatch!\n"
                      f"  Expected: {repr(exp_out)}\n"
                      f"  Got     : {repr(got_nat)}\n"
                      f"  Buffer  : {repr(raw_nat[-300:])}", flush=True)
                return 1
            print("[+] Step 5: MULTI0, MULTI1, TINY, SEZAR.COM, and 100% "
                  "native SECZ80.COM 3-file build (NAT3.COM) all PASSED!",
                  flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        print("[*] Step 6: Verifying native NAT3.COM byte-for-byte vs host "
              "MULTI1.COM...", flush=True)
        nat_ext = os.path.join(tmp, "NAT3_EXT.COM")
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:NAT3.COM", nat_ext],
                       check=True)
        with open(multi1, "rb") as fh, open(nat_ext, "rb") as fn:
            b_host = fh.read()
            b_nat = fn.read()
        # CP/M pads final 128-byte sector with 0x00; compare exact host length
        if len(b_nat) < len(b_host) or b_nat[:len(b_host)] != b_host:
            print(f"[-] Step 6: Byte mismatch! host={len(b_host)}B "
                  f"nat={len(b_nat)}B", flush=True)
            return 1
        print(f"[+] Step 6: Native NAT3.COM ({len(b_host)} B) matched host "
              f"MULTI1.COM 100% byte-for-byte!", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Phase 3 tests PASSED in {elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
