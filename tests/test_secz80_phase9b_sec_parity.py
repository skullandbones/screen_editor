#!/usr/bin/env python3
"""
tests/test_secz80_phase9b_sec_parity.py - SECZ80 Phase 9B SEC.COM Parity Suite

Validates SECZ80 as a full-parity build path for SEC.COM (~50 KB 17-TU app):
1. Regression-tests ANSI C89 multi-digit octal (\033, \0001, \177, \377) and
   single-char (\a, \b, \f, \v) escapes in SEZP1 on RomWBW CP/M.
2. Builds SECCZ.COM at -O1, --opt-hot, and --opt-hot --z180 via
   tools/secz80/build_sec_secz80.py and verifies smaller binary size and
   greater CCP headroom than z88dk sccz80 SEC.COM (plus trampolines >= 0x8000).
3. Executes an identical interactive editor tour (Splash, About, Help, Config,
   File Browser, load 30.TXT, Goto, Find, edit, Save) on RomWBW for both
   z88dk SEC.COM and SECCZ.COM (--opt-hot) and asserts 100% byte-for-byte
   identical ANSI screen streams and saved output file.
4. Benchmarks exact 7.3728 MHz RomWBW responsiveness across z88dk SEC.COM,
   SECCZ.COM (-O1), and SECCZ.COM (--opt-hot).
"""

import os
import pty
import re
import select
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS_DIR = os.path.abspath(os.path.join(REPO_ROOT, "..", "..", "tools"))

OCTAL_C = r'''#include <stdio.h>
int main(void)
{
    const char *esc = "\033[7m";
    const char *oct = "\0001\177\377";
    const char *ctl = "\a\b\f\v";
    int ok = 1;
    if ((unsigned char)esc[0] != 0x1B || esc[1] != '[') ok = 0;
    if ((unsigned char)oct[0] != 0x00 || oct[1] != '1') ok = 0;
    if ((unsigned char)oct[2] != 0x7F || (unsigned char)oct[3] != 0xFF) ok = 0;
    if ((unsigned char)ctl[0] != 7 || (unsigned char)ctl[1] != 8) ok = 0;
    if ((unsigned char)ctl[2] != 12 || (unsigned char)ctl[3] != 11) ok = 0;
    if ('\033' != 27 || '\0' != 0 || '\177' != 127) ok = 0;
    if (ok) puts("OCTAL_ESC_OK");
    else puts("OCTAL_ESC_FAIL");
    return ok ? 0 : 1;
}
'''


def find_emu_tools():
    emu = os.path.join(TOOLS_DIR, "rc2014_emu", "rc2014")
    rom = os.path.join(TOOLS_DIR, "romwbw_src", "Binary", "RC2014_std.rom")
    golden = os.path.join(TOOLS_DIR, "romwbw_src", "Binary", "hd1k_combo.img")
    cpmcp = os.path.join(TOOLS_DIR, "romwbw_src", "Tools", "Linux", "cpmcp")
    cpmrm = os.path.join(TOOLS_DIR, "romwbw_src", "Tools", "Linux", "cpmrm")
    img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    if not os.path.isfile(img):
        os.makedirs(os.path.dirname(img), exist_ok=True)
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)
    return emu, rom, img, cpmcp, cpmrm


def stage(cpmrm, cpmcp, img, host_path, cpm_name):
    subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{cpm_name}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, host_path,
                    f"0:{cpm_name}"],
                   check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def read_until(fd: int, marker: bytes, timeout: float = 20.0) -> bytes:
    buf = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rem = deadline - time.monotonic()
        if rem <= 0:
            break
        r, _, _ = select.select([fd], [], [], min(0.1, rem))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            if marker in buf:
                return buf
    return buf


def drain(fd: int, quiet: float = 0.25) -> bytes:
    out = b""
    while True:
        r, _, _ = select.select([fd], [], [], quiet)
        if not r:
            break
        try:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            out += chunk
        except OSError:
            break
    return out


def parse_build_metrics(stdout_txt: str, map_path: str):
    m = re.search(r"file=(\d+) B, CODE\+DATA end=0x([0-9A-F]+), "
                  r"BSS end=0x([0-9A-F]+), CCP headroom=([+-]\d+) B",
                  stdout_txt)
    if not m:
        raise RuntimeError(f"Unparsed build_sec output: {stdout_txt[-300:]}")
    sz = int(m.group(1))
    bss_end = int(m.group(3), 16)
    headroom = int(m.group(4))
    tramp_addr = 0
    if os.path.isfile(map_path):
        for line in open(map_path, encoding="ascii"):
            parts = line.split()
            if len(parts) >= 4 and parts[3] == "_hal_far_exec_call":
                tramp_addr = int(parts[0], 16)
                break
    return sz, bss_end, headroom, tramp_addr


def parse_z88dk_sec_metrics():
    sec_com = os.path.join(REPO_ROOT, "SEC.COM")
    sz = os.path.getsize(sec_com)
    r = subprocess.run([sys.executable,
                        os.path.join(REPO_ROOT, "check_ccp.py"), sec_com],
                       capture_output=True, text=True, check=True)
    m = re.search(r"Headroom:\s*([+-]\d+)\s*B", r.stdout)
    headroom = int(m.group(1)) if m else 0
    return sz, headroom


def run_tour(emu, rom, img, cmd_name: str, out_file: str, fast: bool):
    """Run scripted interactive tour; return (screens_dict, elapsed_s)."""
    args = [emu, "-b", "-r", rom, "-1", "-S", img]
    if fast:
        args.insert(1, "-f")
    master, slave = pty.openpty()
    tty.setraw(slave)
    proc = subprocess.Popen(args, stdin=slave, stdout=slave, stderr=slave,
                            close_fds=True)
    os.close(slave)
    screens = {}
    try:
        read_until(master, b"Boot [H=Help]:", 20.0)
        time.sleep(0.2)
        os.write(master, b"c\r")
        read_until(master, b"B>", 15.0)
        time.sleep(0.2)
        os.write(master, b"c:\r")
        read_until(master, b"C>", 10.0)
        drain(master, 0.15)

        t0 = time.monotonic()
        os.write(master, f"{cmd_name}\r".encode("ascii"))
        s_spl = read_until(master, b"Max Lines", 25.0)
        s_spl += drain(master, 0.3)
        screens["splash"] = s_spl.split(b"\x1b[H\x1b[2J", 1)[-1]

        os.write(master, b"a")
        s_abt = read_until(master, b"Press any key to continue", 12.0)
        s_abt += drain(master, 0.25)
        screens["about"] = s_abt

        os.write(master, b" ")
        read_until(master, b"Max Lines", 12.0)
        drain(master, 0.2)

        os.write(master, b"h")
        s_hlp = read_until(master, b"Press any key to continue", 12.0)
        s_hlp += drain(master, 0.25)
        screens["help"] = s_hlp

        os.write(master, b" ")
        read_until(master, b"Max Lines", 12.0)
        drain(master, 0.2)

        os.write(master, b"c")
        s_cfg = read_until(master, b"[1-5]=Toggle Option", 12.0)
        s_cfg += drain(master, 0.25)
        screens["config"] = s_cfg

        os.write(master, b"\x1b")
        read_until(master, b"Max Lines", 12.0)
        drain(master, 0.2)

        os.write(master, b"o")
        s_brw = read_until(master, b"[TAB]=Select File", 15.0)
        s_brw += drain(master, 0.25)
        screens["browser"] = s_brw

        os.write(master, b"30.TXT\r")
        s_ed = read_until(master, b"Line    1/30", 20.0)
        s_ed += drain(master, 0.25)
        screens["open30"] = s_ed

        os.write(master, b"\x0c")
        read_until(master, b"[Enter]=Goto Line", 10.0)
        drain(master, 0.1)
        os.write(master, b"15\r")
        s_gt = read_until(master, b"Line   15/30", 12.0)
        s_gt += drain(master, 0.2)
        screens["goto15"] = s_gt

        os.write(master, b"\x06")
        read_until(master, b"[Enter]=Find", 10.0)
        drain(master, 0.1)
        os.write(master, b"Line 25\r")
        s_fn = read_until(master, b"Line   25/30", 12.0)
        s_fn += drain(master, 0.2)
        screens["find25"] = s_fn

        os.write(master, b"P9B_")
        drain(master, 0.2)

        os.write(master, b"\x13")
        read_until(master, b"Enter filename to save:", 12.0)
        drain(master, 0.15)
        os.write(master, (b"\x08" * 16) + f"{out_file}\r".encode("ascii"))
        s_sv = read_until(master, out_file.encode("ascii"), 20.0)
        drain(master, 0.15)
        screens["save_ok"] = out_file.encode("ascii") in s_sv

        os.write(master, b"\x11")
        out_q = read_until(master, b"C>", 15.0)
        elapsed = time.monotonic() - t0
        screens["exit_ok"] = b"C>" in out_q
        screens["exit_tail"] = out_q[-200:]
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        os.close(master)
    return screens, elapsed


def run_bench_7mhz(emu, rom, img, cmd_name: str) -> float:
    """Measure exact 7.3728 MHz RomWBW wall-clock time for editor workload."""
    master, slave = pty.openpty()
    tty.setraw(slave)
    proc = subprocess.Popen(
        [emu, "-b", "-r", rom, "-1", "-S", img],
        stdin=slave, stdout=slave, stderr=slave, close_fds=True)
    os.close(slave)
    try:
        read_until(master, b"Boot [H=Help]:", 20.0)
        time.sleep(0.2)
        os.write(master, b"c\r")
        read_until(master, b"B>", 15.0)
        time.sleep(0.2)
        os.write(master, b"c:\r")
        read_until(master, b"C>", 10.0)
        drain(master, 0.15)

        t0 = time.monotonic()
        os.write(master, f"{cmd_name} 30.TXT\r".encode("ascii"))
        r1 = read_until(master, b"Line    1/30", 40.0)
        if b"Line    1/30" not in r1:
            raise RuntimeError(f"{cmd_name} open timeout: {r1[-120:]!r}")
        drain(master, 0.1)

        os.write(master, b"\x0c")
        r2 = read_until(master, b"[Enter]=Goto Line", 15.0)
        if b"[Enter]=Goto Line" not in r2:
            raise RuntimeError(f"{cmd_name} goto modal timeout: {r2[-120:]!r}")
        drain(master, 0.1)

        os.write(master, b"5\r")
        r3 = read_until(master, b"Line    5/30", 15.0)
        if b"Line    5/30" not in r3:
            raise RuntimeError(f"{cmd_name} goto 5 timeout: {r3[-120:]!r}")
        drain(master, 0.1)

        os.write(master, b"\x0b")
        r6 = read_until(master, b"Press any key to continue", 15.0)
        if b"Press any key to continue" not in r6:
            raise RuntimeError(f"{cmd_name} help timeout: {r6[-120:]!r}")
        drain(master, 0.1)

        os.write(master, b" ")
        r7 = read_until(master, b"^K: Editor keys", 15.0)
        if b"^K: Editor keys" not in r7:
            raise RuntimeError(f"{cmd_name} help exit timeout: {r7[-120:]!r}")
        drain(master, 0.1)

        os.write(master, b"\x06")
        r4 = read_until(master, b"[Enter]=Find", 15.0)
        if b"[Enter]=Find" not in r4:
            raise RuntimeError(f"{cmd_name} find modal timeout: {r4[-120:]!r}")
        drain(master, 0.1)

        os.write(master, b"Line 29\r")
        r5 = read_until(master, b"Line   29/30", 15.0)
        if b"Line   29/30" not in r5:
            raise RuntimeError(f"{cmd_name} find 29 timeout: {r5[-120:]!r}")
        drain(master, 0.1)

        os.write(master, b"\x11")
        out_q = read_until(master, b"C>", 15.0)
        dt = time.monotonic() - t0
        if b"C>" not in out_q:
            raise RuntimeError(
                f"{cmd_name} bench did not exit cleanly: {out_q[-200:]!r}"
            )
        return dt
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        os.close(master)


def main() -> int:
    t0 = time.monotonic()
    sezcc = os.path.join(REPO_ROOT, "sezcc")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    bld_py = os.path.join(REPO_ROOT, "tools", "secz80", "build_sec_secz80.py")
    emu, rom, img, cpmcp, cpmrm = find_emu_tools()

    with tempfile.TemporaryDirectory(prefix="cz80_p9b_") as tmp:
        print("[*] Step 1: Testing ANSI C89 octal & char escapes in SEZP1...",
              flush=True)
        oct_c = os.path.join(tmp, "OCTAL.C")
        oct_com = os.path.join(tmp, "OCTAL.COM")
        with open(oct_c, "w", encoding="ascii") as fp:
            fp.write(OCTAL_C)
        r = subprocess.run(
            [sezcc, "-O2", "-I", inc_dir, "-L", lib_dir, "-o", oct_com, oct_c],
            capture_output=True, text=True)
        if r.returncode != 0:
            print(f"[-] Step 1: OCTAL.C compile failed. "
                  f"Buffer: {repr((r.stdout + r.stderr)[-300:])}", flush=True)
            return 1
        stage(cpmrm, cpmcp, img, oct_com, "OCTAL.COM")

        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-f", "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True)
        os.close(slave)
        try:
            read_until(master, b"Boot [H=Help]:", 20.0)
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", 15.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", 10.0)
            os.write(master, b"OCTAL\r")
            out_o = read_until(master, b"C>", 15.0)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)
        if b"OCTAL_ESC_OK" not in out_o:
            print(f"[-] Step 1: OCTAL.COM failed on RomWBW. "
                  f"Buffer: {repr(out_o[-300:])}", flush=True)
            return 1
        print("[+] Step 1: ANSI C89 octal (\\033, \\0001, \\177, \\377) & "
              "char escapes verified on RomWBW.", flush=True)

        print("[*] Step 2: Building SECCZ.COM (-O1, --opt-hot, --opt-hot "
              "--z180) and auditing vs z88dk SEC.COM...", flush=True)
        z_sz, z_hr = parse_z88dk_sec_metrics()
        builds = {}
        for tag, flags in (
            ("O1", ["-O", "1"]),
            ("HOT", ["--opt-hot"]),
            ("HOTZ", ["--opt-hot", "--z180"]),
        ):
            out_c = os.path.join(tmp, f"SECCZ_{tag}.COM")
            out_m = os.path.join(tmp, f"SECCZ_{tag}.MAP")
            rb = subprocess.run(
                [sys.executable, bld_py, "-o", out_c] + flags,
                cwd=REPO_ROOT, capture_output=True, text=True)
            if rb.returncode != 0:
                print(f"[-] Step 2: build_sec {tag} failed. "
                      f"Buffer: {repr((rb.stdout + rb.stderr)[-300:])}",
                      flush=True)
                return 1
            sz, bss, hr, tramp = parse_build_metrics(rb.stdout, out_m)
            if sz >= z_sz or hr <= z_hr or tramp < 0x8000:
                print(f"[-] Step 2: {tag} failed parity gate: sz={sz} "
                      f"(z88dk={z_sz}), hr={hr} (z88dk={z_hr}), "
                      f"tramp=0x{tramp:04X}", flush=True)
                return 1
            builds[tag] = (out_c, sz, bss, hr, tramp)
        print(f"[+] Step 2: All 3 SECCZ profiles beat z88dk SEC.COM "
              f"({z_sz} B, +{z_hr} B): "
              f"-O1={builds['O1'][1]} B (+{builds['O1'][3]} B), "
              f"--opt-hot={builds['HOT'][1]} B (+{builds['HOT'][3]} B), "
              f"--opt-hot --z180={builds['HOTZ'][1]} B "
              f"(+{builds['HOTZ'][3]} B).", flush=True)

        print("[*] Step 3: Staging SEC.COM, SECCZ1.COM, SECCZH.COM & 30.TXT "
              "and verifying 100% ANSI screen & save parity...", flush=True)
        stage(cpmrm, cpmcp, img, os.path.join(REPO_ROOT, "SEC.COM"), "SEC.COM")
        stage(cpmrm, cpmcp, img, builds["O1"][0], "SECCZ1.COM")
        stage(cpmrm, cpmcp, img, builds["HOT"][0], "SECCZH.COM")
        stage(
            cpmrm, cpmcp, img,
            os.path.join(REPO_ROOT, "examples", "30.TXT"), "30.TXT",
        )
        for stale in ("P9BOUT.TXT", "SE.CFG"):
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)

        f_z = os.path.join(tmp, "SECOUT.TXT")
        f_h = os.path.join(tmp, "CZOUTH.TXT")
        sc_z, _ = run_tour(emu, rom, img, "SEC", "P9BOUT.TXT", fast=True)
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:P9BOUT.TXT", f_z],
                       check=True)
        subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, "0:P9BOUT.TXT"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        sc_h, _ = run_tour(emu, rom, img, "SECCZH", "P9BOUT.TXT", fast=True)
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:P9BOUT.TXT", f_h],
                       check=True)
        subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, "0:P9BOUT.TXT"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        if not sc_z["exit_ok"] or not sc_h["exit_ok"]:
            print(f"[-] Step 3: Clean CCP exit failed on tour "
                  f"(z={sc_z['save_ok']}/{sc_z['exit_ok']}, "
                  f"h={sc_h['save_ok']}/{sc_h['exit_ok']}). "
                  f"Buffer: {repr((sc_z['exit_tail'], sc_h['exit_tail']))}",
                  flush=True)
            return 1
        for key in ("splash", "about", "help", "config", "browser", "open30",
                    "goto15", "find25"):
            if sc_z[key] != sc_h[key]:
                print(f"[-] Step 3: ANSI screen mismatch on '{key}'! "
                      f"z88dk={len(sc_z[key])} B vs hot={len(sc_h[key])} B. "
                      f"Buffer: {repr(sc_h[key][:200])}", flush=True)
                return 1

        bz = open(f_z, "rb").read()
        bh = open(f_h, "rb").read()
        if bz != bh or b"P9B_" not in bh:
            print(f"[-] Step 3: Saved file mismatch! z={len(bz)} h={len(bh)} "
                  f"Buffer: {repr(bh[:200])}", flush=True)
            return 1
        print("[+] Step 3: 100% byte-for-byte ANSI parity across all 8 "
              "screens (Splash/About/Help/Config/Browser/Open/Goto/Find) & "
              "saved file!", flush=True)

        print("[*] Step 4: Benchmarking exact 7.3728 MHz RomWBW workload "
              "(z88dk SEC.COM vs SECCZ -O1 vs SECCZ --opt-hot)...", flush=True)
        dt_z = run_bench_7mhz(emu, rom, img, "SEC")
        dt_1 = run_bench_7mhz(emu, rom, img, "SECCZ1")
        dt_h = run_bench_7mhz(emu, rom, img, "SECCZH")
        print(f"[+] Step 4: Exact 7.3728 MHz RomWBW interactive workload:\n"
              f"    z88dk SEC.COM      : {z_sz:5d} B | +{z_hr:3d} B CCP | "
              f"{dt_z:.2f}s\n"
              f"    SECCZ.COM (-O1)    : {builds['O1'][1]:5d} B | "
              f"+{builds['O1'][3]:3d} B CCP | {dt_1:.2f}s\n"
              f"    SECCZ.COM (opt-hot): {builds['HOT'][1]:5d} B | "
              f"+{builds['HOT'][3]:3d} B CCP | {dt_h:.2f}s", flush=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Phase 9B SEC.COM parity tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
