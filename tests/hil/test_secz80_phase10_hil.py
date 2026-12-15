#!/usr/bin/env python3
"""
tests/hil/test_secz80_phase10_hil.py - Physical RC2014/SC131 HIL Test (P10)

End-to-end Phase 10 codegen, optimizer, and real-hardware timing validation
on physical Z80/Z180 silicon (Z80 by default; pass --z180 for SC131):
1. Build host reference P10H.COM and SIEVE10.COM (-O2), recording SEZLD
   C:/D:/B: section metrics, then cold-boot physical RC2014 to Drive J:.
2. Deploy Phase 10 native toolchain (SECZ80..SEZLD, CRT0.OBJ, LIBC.LIB,
   STDIO.H), HIL10.C, P10H.COM, and SIEVE10.COM (plus optional --compare-dir
   benchmarks vs. Modern Hi-Tech C) via XMODEM to Drive J:.
3. Run native build on physical silicon:
     SECZ80 -O2 [-Z180] -CPP -T A: -O NAT10.COM HIL10.C
   and verify native SEZLD C:/D:/B: sizes match host P10H.COM identically.
4. Execute both host P10H.COM and native NAT10.COM on physical silicon and
   verify exact Phase 10 oracle output (factored constant multiplies, dual
   IY+BC regalloc with 32-bit long, signed/unsigned <=/> boundary compares,
   direct (IX+d) and live-DE pointer/struct stores).
5. Execute SIEVE10.COM (10x 8192-flag Byte Sieve) on physical silicon,
   verifying END 1899 14584639 and reporting exact hardware START->END time.
6. Optional (--compare-dir <dir>): Run all 5 Phase 10 vs. Modern Hi-Tech C
   benchmarks side-by-side on physical silicon and print the timing table.
"""

import os
import re
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver
from tests.hil.xmodem_transfer import XModemDeployer


HIL10_C = (
    "#include <stdio.h>\n"
    "\n"
    "static unsigned char g_flags[130];\n"
    "static int g_arr[16];\n"
    "\n"
    "struct Node {\n"
    "    struct Node *next;\n"
    "    int a;\n"
    "    int b;\n"
    "    int c;\n"
    "};\n"
    "\n"
    "static struct Node g_n1, g_n2;\n"
    "\n"
    "static int test_mul_const(int x)\n"
    "{\n"
    "    int s = 0;\n"
    "    s += x * 11;\n"
    "    s += x * 13;\n"
    "    s += x * 14;\n"
    "    s += x * 15;\n"
    "    s += x * 20;\n"
    "    s += x * 24;\n"
    "    s += x * 40;\n"
    "    s += x * 48;\n"
    "    s += x * 80;\n"
    "    s += x * 120;\n"
    "    s += x * 128;\n"
    "    s += x * 256;\n"
    "    return s;\n"
    "}\n"
    "\n"
    "static long test_bc_long(int lim)\n"
    "{\n"
    "    int i, k, prime;\n"
    "    long acc = 0L;\n"
    "    for (i = 0; i <= lim; i++) g_flags[i] = 1;\n"
    "    for (i = 0; i <= lim; i++) {\n"
    "        if (g_flags[i]) {\n"
    "            prime = i + i + 3;\n"
    "            k = i + prime;\n"
    "            while (k <= lim) {\n"
    "                g_flags[k] = 0;\n"
    "                k += prime;\n"
    "            }\n"
    "            acc += (long)prime;\n"
    "        }\n"
    "    }\n"
    "    return acc;\n"
    "}\n"
    "\n"
    "static int test_cmp_signed(void)\n"
    "{\n"
    "    static int svals[8] = { -32768, -2, -1, 0, 1, 100, 32766, 32767 };\n"
    "    int i, m = 0;\n"
    "    for (i = 0; i < 8; i++) {\n"
    "        int x = svals[i];\n"
    "        if (x < 0) m += 1;\n"
    "        if (x >= 0) m += 2;\n"
    "        if (x <= -1) m += 1;\n"
    "        if (x > -1) m += 2;\n"
    "        if (x <= 0) m += 4;\n"
    "        if (x > 0) m += 8;\n"
    "        if (x <= 32767) m += 16;\n"
    "        if (x > 32767) m += 32;\n"
    "        if (x <= -32768) m += 64;\n"
    "        if (x > -32768) m += 128;\n"
    "    }\n"
    "    return m;\n"
    "}\n"
    "\n"
    "static int test_cmp_unsigned(void)\n"
    "{\n"
    "    static unsigned int uvals[6] = {\n"
    "        0U, 1U, 100U, 32768U, 65534U, 65535U\n"
    "    };\n"
    "    int i, m = 0;\n"
    "    for (i = 0; i < 6; i++) {\n"
    "        unsigned int u = uvals[i];\n"
    "        if (u <= 0U) m += 256;\n"
    "        if (u > 0U) m += 512;\n"
    "        if (u <= 65535U) m += 1024;\n"
    "        if (u > 65535U) m += 2048;\n"
    "    }\n"
    "    return m;\n"
    "}\n"
    "\n"
    "static int test_ptr_stores(struct Node *p, int idx, int val)\n"
    "{\n"
    "    int local_z = 1;\n"
    "    int sum = 0;\n"
    "    if (idx > 0) local_z = 0x0443;\n"
    "    p->a = 0x1234;\n"
    "    p->b = 40;\n"
    "    p->next->a = 5;\n"
    "    p->next->b = 0x1678;\n"
    "    p->next->c = val;\n"
    "    g_arr[idx] = val + 3;\n"
    "    g_arr[idx + 1] = 0x0222;\n"
    "    sum = local_z + p->a + p->b + p->next->a + p->next->b + p->next->c;\n"
    "    sum += g_arr[idx] + g_arr[idx + 1];\n"
    "    return sum;\n"
    "}\n"
    "\n"
    "int main(void)\n"
    "{\n"
    "    int m1 = test_mul_const(3);\n"
    "    int m2 = test_mul_const(-5);\n"
    "    long bl = test_bc_long(120);\n"
    "    int cb = test_cmp_signed() + test_cmp_unsigned();\n"
    "    int ps;\n"
    "    g_n1.next = &g_n2;\n"
    "    g_n2.next = &g_n1;\n"
    "    ps = test_ptr_stores(&g_n1, 4, 77);\n"
    "    printf(\"P10 %d %d %ld %d %d\\n\", m1, m2, bl, cb, ps);\n"
    "    return 0;\n"
    "}\n"
)

SIEVE10_C = (
    "#include <stdio.h>\n"
    "#define SIZE 8190\n"
    "#define ITERS 10\n"
    "static char flags[SIZE + 1];\n"
    "int main(void)\n"
    "{\n"
    "    int iter, i, prime, k, count;\n"
    "    unsigned long psum;\n"
    "    printf(\"START\\n\");\n"
    "    count = 0;\n"
    "    psum = 0L;\n"
    "    for (iter = 0; iter < ITERS; iter++) {\n"
    "        count = 0;\n"
    "        for (i = 0; i <= SIZE; i++) flags[i] = 1;\n"
    "        for (i = 0; i <= SIZE; i++) {\n"
    "            if (flags[i]) {\n"
    "                prime = i + i + 3;\n"
    "                k = i + prime;\n"
    "                while (k <= SIZE) {\n"
    "                    flags[k] = 0;\n"
    "                    k += prime;\n"
    "                }\n"
    "                count++;\n"
    "            }\n"
    "        }\n"
    "    }\n"
    "    for (i = 0; i <= SIZE; i++) {\n"
    "        if (flags[i]) psum += (unsigned long)(i + i + 3);\n"
    "    }\n"
    "    printf(\"END %d %lu\\n\", count, psum);\n"
    "    return 0;\n"
    "}\n"
)

EXPECTED_P10 = b"P10 2307 -3845 5828 10122 12251"
EXPECTED_SIEVE = b"END 1899 14584639"

BENCH_CHECKS = {
    "sieve": (b"END 1899 14584639",),
    "matmul": (b"END -660",),
    "ctrl": (b"END 4060705834 1014806",),
    "dhry": (b"END 5 1 A B 7 2010 17 5 13 7",),
    "f32": (b"END 3016", b"END 3017"),
}


def parse_sezld_metrics(text: str) -> str:
    m = re.search(r"\((\d+ mods, C:\d+ D:\d+ B:\d+)\)", text)
    return m.group(1) if m else ""


def run_timed_hw(drv: SerialDriver, cmd: str, timeout: float = 45.0):
    drv.drain(0.2)
    drv.reset_buffers()
    raw = drv.raw_serial
    old_to = raw.timeout if raw else 2.0
    if raw:
        raw.timeout = 0.02
    try:
        drv.write(f"{cmd}\r".encode("ascii"))
        buf = bytearray()
        t_start = None
        t_end = None
        deadline = time.monotonic() + timeout + 15.0
        while time.monotonic() < deadline:
            ch = raw.read(1) if raw else drv.read(1)
            if not ch:
                continue
            buf.extend(ch)
            if t_start is None and b"START" in buf:
                t_start = time.monotonic()
            if t_start is not None and t_end is None and b"END " in buf:
                t_end = time.monotonic()
            if t_end is not None and b"J>" in buf:
                return t_end - t_start, bytes(buf)
        return (None if t_end is None else t_end - t_start), bytes(buf)
    finally:
        if raw:
            raw.timeout = old_to


def main() -> int:
    t0 = time.monotonic()
    args = sys.argv[1:]
    skip_deploy = "--skip-deploy" in args
    use_z180 = "--z180" in args
    port_a = "tcp://172.19.0.1:7001"
    compare_dir = ""
    for i, a in enumerate(args):
        if a == "--port" and i + 1 < len(args):
            port_a = args[i + 1]
        elif a == "--compare-dir" and i + 1 < len(args):
            compare_dir = args[i + 1]

    sezcc = os.path.join(REPO_ROOT, "sezcc")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    bins = [os.path.join(REPO_ROOT, b) for b in (
        "SECZ80.COM", "SEZCPP.COM", "SEZP1.COM", "SEZCG.COM",
        "SEZOPT.COM", "SEZAS.COM", "SEZLD.COM",
    )]
    libs = [
        os.path.join(lib_dir, "CRT0.OBJ"),
        os.path.join(lib_dir, "LIBC.LIB"),
    ]
    hdrs = [os.path.join(inc_dir, "stdio.h")]

    for p in [sezcc] + bins + libs + hdrs:
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing required file: {p}", flush=True)
            return 1

    mode_lbl = "Z180 (-O2 -Z180)" if use_z180 else "Z80 (-O2)"
    print(f"[*] Step 1: Building host P10H.COM & SIEVE10.COM ({mode_lbl}) "
          f"and cold-booting {port_a}...", flush=True)

    with tempfile.TemporaryDirectory(prefix="hil_secz80_p10_") as tmp:
        hil10_c = os.path.join(tmp, "HIL10.C")
        sieve_c = os.path.join(tmp, "SIEVE10.C")
        p10h_com = os.path.join(tmp, "P10H.COM")
        sieve_com = os.path.join(tmp, "SIEVE10.COM")
        with open(hil10_c, "wb") as fo:
            fo.write(HIL10_C.replace("\n", "\r\n").encode("ascii"))
        with open(sieve_c, "w", encoding="ascii") as fo:
            fo.write(SIEVE10_C)

        zopts = ["-Z180"] if use_z180 else []
        r1 = subprocess.run(
            [sezcc, "-O2"] + zopts + ["-I", inc_dir, "-L", lib_dir,
                                      "-o", p10h_com, hil10_c],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        if r1.returncode != 0 or not os.path.isfile(p10h_com):
            print(f"[-] Step 1: Host P10H.COM build failed. "
                  f"Buffer: {repr((r1.stdout + r1.stderr)[-350:])}",
                  flush=True)
            return 1
        host_metrics = parse_sezld_metrics(r1.stdout + r1.stderr)

        r2 = subprocess.run(
            [sezcc, "-O2"] + zopts + ["-I", inc_dir, "-L", lib_dir,
                                      "-o", sieve_com, sieve_c],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        if r2.returncode != 0 or not os.path.isfile(sieve_com):
            print(f"[-] Step 1: Host SIEVE10.COM build failed. "
                  f"Buffer: {repr((r2.stdout + r2.stderr)[-350:])}",
                  flush=True)
            return 1

        drv = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
        drv.open()
        ctrl = RC2014Controller(drv, target_drive="J:")

        try:
            if not ctrl.cold_boot(timeout=35.0):
                print("[-] Step 1: Physical target cold boot failed.",
                      flush=True)
                return 1
            print(f"[+] Step 1: Built P10H.COM ({os.path.getsize(p10h_com)} B,"
                  f" {host_metrics}), SIEVE10.COM "
                  f"({os.path.getsize(sieve_com)} B) and booted to J:.",
                  flush=True)

            cmp_pairs = []
            if compare_dir and os.path.isdir(compare_dir):
                for b in ("sieve", "matmul", "ctrl", "dhry", "f32"):
                    cz_p = os.path.join(compare_dir, f"cz7_{b}.com")
                    ht_p = os.path.join(compare_dir, f"ht_{b}.com")
                    if os.path.isfile(cz_p) and os.path.isfile(ht_p):
                        cz_dst = os.path.join(tmp, f"P1{b[:5].upper()}.COM")
                        ht_dst = os.path.join(tmp, f"HT{b[:5].upper()}.COM")
                        with open(cz_p, "rb") as fi, open(cz_dst, "wb") as fo:
                            fo.write(fi.read())
                        with open(ht_p, "rb") as fi, open(ht_dst, "wb") as fo:
                            fo.write(fi.read())
                        cmp_pairs.append((b, cz_dst, ht_dst))

            if skip_deploy:
                print("[+] Step 2: Skipping XMODEM deploy (--skip-deploy).",
                      flush=True)
            else:
                deploy_files = list(bins) + list(libs)
                for src_h in hdrs:
                    dst_h = os.path.join(tmp, os.path.basename(src_h).upper())
                    with open(src_h, "r", encoding="ascii") as fi:
                        h_txt = fi.read().replace("\n", "\r\n")
                    with open(dst_h, "wb") as fo:
                        fo.write(h_txt.encode("ascii"))
                    deploy_files.append(dst_h)
                deploy_files.extend([hil10_c, p10h_com, sieve_com])
                for _, cz_dst, ht_dst in cmp_pairs:
                    deploy_files.extend([cz_dst, ht_dst])

                print(f"[*] Step 2: Deploying {len(deploy_files)} Phase 10 "
                      f"files to J: via XMODEM...", flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fpath in deploy_files:
                    if not xm.send_file(fpath, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpath}.",
                              flush=True)
                        return 1
                print("[+] Step 2: All Phase 10 tools, libs, source, and "
                      "benchmarks deployed to J:.", flush=True)

            for stale in ("NAT10.COM", "HIL10.OBJ"):
                drv.write(f"ERA {stale}\r".encode("ascii"))
                drv.read_until(b"J>", timeout=5.0)
                drv.drain(0.1)

            zflag = "-Z180 " if use_z180 else ""
            build_cmd = (
                f"SECZ80 -O2 {zflag}-CPP -T A: -O NAT10.COM HIL10.C"
            )
            print(f"[*] Step 3: Running native silicon build "
                  f"({build_cmd})...", flush=True)
            t_b0 = time.monotonic()
            drv.reset_buffers()
            drv.write(f"{build_cmd}\r".encode("ascii"))
            out_b = drv.read_until(b"SEZLD: OK -> NAT10.COM", timeout=240.0)
            out_b += drv.read_until(b"J>", timeout=15.0)
            t_b = time.monotonic() - t_b0
            if b"SEZLD: OK -> NAT10.COM" not in out_b:
                print(f"[-] Step 3: Native SECZ80 -O2 build failed. "
                      f"Buffer: {repr(out_b[-450:])}", flush=True)
                return 1
            nat_metrics = parse_sezld_metrics(
                out_b.decode("ascii", errors="ignore")
            )
            if host_metrics and nat_metrics != host_metrics:
                print(f"[-] Step 3: Native vs host section mismatch! "
                      f"host=({host_metrics}) nat=({nat_metrics}) "
                      f"Buffer: {repr(out_b[-300:])}", flush=True)
                return 1
            print(f"[+] Step 3: Native {mode_lbl} build succeeded in "
                  f"{t_b:.2f}s with exact host parity ({nat_metrics}).",
                  flush=True)

            print("[*] Step 4: Executing host P10H.COM and native NAT10.COM "
                  "on physical silicon...", flush=True)
            for cmd in ("P10H", "NAT10"):
                drv.drain(0.2)
                drv.write(f"{cmd}\r".encode("ascii"))
                out_r = drv.read_until(b"J>", timeout=20.0)
                if EXPECTED_P10 not in out_r:
                    print(f"[-] Step 4: {cmd} output mismatch. "
                          f"Buffer: {repr(out_r[-350:])}", flush=True)
                    return 1
            print(f"[+] Step 4: Both P10H.COM and NAT10.COM verified on "
                  f"silicon: '{EXPECTED_P10.decode()}'.", flush=True)

            print("[*] Step 5: Benchmarking SIEVE10.COM (10x 8192-flag Byte "
                  "Sieve) on physical silicon...", flush=True)
            dt_s, out_s = run_timed_hw(drv, "SIEVE10", timeout=45.0)
            if dt_s is None or EXPECTED_SIEVE not in out_s:
                print(f"[-] Step 5: SIEVE10.COM verification failed. "
                      f"Buffer: {repr(out_s[-350:])}", flush=True)
                return 1
            print(f"[+] Step 5: SIEVE10.COM verified '{EXPECTED_SIEVE.decode()}"
                  f"' on physical silicon in {dt_s:.3f}s.", flush=True)

            if cmp_pairs:
                print("[*] Step 6: Running 5-benchmark Phase 10 vs. Hi-Tech C "
                      "comparison on physical silicon...", flush=True)
                tot_cz = 0.0
                tot_ht = 0.0
                for b, cz_dst, ht_dst in cmp_pairs:
                    cz_cmd = os.path.splitext(os.path.basename(cz_dst))[0]
                    ht_cmd = os.path.splitext(os.path.basename(ht_dst))[0]
                    t_cz, o_cz = run_timed_hw(drv, cz_cmd, timeout=45.0)
                    t_ht, o_ht = run_timed_hw(drv, ht_cmd, timeout=45.0)
                    exp_opts = BENCH_CHECKS[b]
                    if (t_cz is None or t_ht is None or
                            not any(e in o_cz for e in exp_opts) or
                            not any(e in o_ht for e in exp_opts)):
                        print(f"[-] Step 6: Benchmark {b} failed on silicon. "
                              f"CZ={repr(o_cz[-200:])} HT={repr(o_ht[-200:])}",
                              flush=True)
                        return 1
                    tot_cz += t_cz
                    tot_ht += t_ht
                    gain = (t_ht - t_cz) / t_ht * 100.0
                    print(f"    {b:8s}  CZ-P10: {t_cz:6.3f}s "
                          f"({os.path.getsize(cz_dst):4d} B)  |  "
                          f"HT-O: {t_ht:6.3f}s "
                          f"({os.path.getsize(ht_dst):5d} B)  |  "
                          f"{gain:+5.1f}%", flush=True)
                tot_gain = (tot_ht - tot_cz) / tot_ht * 100.0
                print(f"[+] Step 6: Physical silicon 5-benchmark total: "
                      f"CZ-P10 {tot_cz:.3f}s vs. HT-O {tot_ht:.3f}s "
                      f"({tot_gain:+.1f}% faster).", flush=True)
            else:
                print("[+] Step 6: Optional --compare-dir suite skipped "
                      "(pass --compare-dir <dir> for Hi-Tech A/B).",
                      flush=True)

            elapsed = time.monotonic() - t0
            print(f"[+] All SECZ80 Phase 10 RC2014 HIL tests PASSED in "
                  f"{elapsed:.2f}s!", flush=True)
            return 0
        finally:
            drv.close()


if __name__ == "__main__":
    sys.exit(main())
