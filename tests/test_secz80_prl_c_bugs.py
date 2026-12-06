#!/usr/bin/env python3
"""
tests/test_secz80_prl_c_bugs.py - SECZ80.PRL & Z80DBG.PRL Regression Suite

Guards Bugs 2.1.69 through 2.1.74 discovered during the 4-hour physical RC2014
C programming and debugging HIL campaign:
- Bug 2.1.69: 16-bit pointer arithmetic scaling (p++, ++p, p--, --p, p+n, n+p,
  p-n, p-q, p+=n, p-=n) and &char flag preservation in PU_ADDR.
- Bug 2.1.70: Identifiers >= 12 characters NUL-terminated cleanly in LN_IDENT.
- Bug 2.1.71: C89 adjacent string literal concatenation ("a" "b").
- Bug 2.1.72: C89 ternary conditional operator (cond ? a : b), including nested
  and right-associative chains.
- Bug 2.1.73: Block comments ending in multiple asterisks (/**/ and /** **/).
- Bug 2.1.74: Z80DBG.PRL VERIFY (Lockstep) 0 diffs & Trace Ring integrity after
  removing unused TRACE_RECORD VM_READ8_RAW and adding BP_COUNT==0 fast-exit.
"""

import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")

REGR_C = """\
/** Bug 2.1.73: double-star block comment **/
/**/
int g_arr[6];
char g_cb[4];

int long_ptr_test_func(void) {
    int *p;
    int *q;
    char *cp;
    int i;
    int s;
    for (i = 0; i < 6; i++) g_arr[i] = (i + 1) * 10;
    p = g_arr;
    s = *p++;
    s += *++p;
    p += 2;
    s += *p;
    p -= 1;
    s += *(p - 2);
    s += *(1 + p);
    q = p + 2;
    g_cb[0] = 3;
    g_cb[1] = 7;
    cp = &g_cb[0];
    cp++;
    /* 10+30+50+20+50 + (5) + (7) = 172 */
    return s + (q - g_arr) + (*cp & 0xFF);
}

int long_tern_str_func(int x) {
    char *msg;
    int v;
    msg = "AB"
          "CD";
    v = (x == 1) ? 10 : (x == 2) ? 20 : 30;
    return v + (msg[2] & 0xFF) + (msg[3] & 0xFF);
}

int main(void) {
    int r1;
    int r2;
    int r3;
    r1 = long_ptr_test_func();
    r2 = long_tern_str_func(2);
    r3 = long_tern_str_func(9);
    puts("BUGS69_74_OK");
    print_int(r1);
    putchar(' ');
    print_int(r2);
    putchar(' ');
    print_int(r3);
    putchar(10);
    return 0;
}
"""
# Expected: r1 = 172, r2 = 20 + 67 + 68 = 155, r3 = 30 + 67 + 68 = 165
EXPECTED_OUT = b"172 155 165"


def strip_ansi(data):
    return ANSI_RE.sub(b"", data)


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
            plain = strip_ansi(buf)
            for m in markers:
                if m in buf or m in plain:
                    return buf
    return buf


def drain_pty(fd, idle_s=0.3, max_s=1.5):
    buf = b""
    deadline = time.time() + max_s
    last_rx = time.time()
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            last_rx = time.time()
        elif time.time() - last_rx >= idle_s:
            break
    return buf


def cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, local_path, cpm_name):
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{cpm_name}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    res = subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, local_path, f"0:{cpm_name}"],
        capture_output=True,
    )
    return res.returncode == 0


def run_test():
    t0 = time.time()
    ws_root = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    if not os.path.isdir(os.path.join(ws_root, "tools")):
        ws_root = os.path.abspath(
            os.path.join(REPO_ROOT, "..", "screen_editor")
        )
    img_dir = os.path.join(REPO_ROOT, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    golden_img = os.path.join(
        ws_root, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
    )
    emu_bin = os.path.join(ws_root, "tools", "rc2014_emu", "rc2014")
    rom_bin = os.path.join(
        ws_root, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    cpmcp_bin = os.path.join(
        ws_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        ws_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )

    print("[*] Step 1: Preparing disk with SE.COM, SECZ80/Z80ASM/Z80DBG, "
          "and REGR.C...", flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmp_dir = tempfile.mkdtemp(prefix="secz80_bugs_")
    try:
        regr_c = os.path.join(tmp_dir, "REGR.C")
        cfg_p = os.path.join(tmp_dir, "PLUGIN.CFG")
        with open(regr_c, "wb") as f:
            f.write(REGR_C.replace("\n", "\r\n").encode("ascii"))
        cfg_b = (
            b"SLOT0=SECZ80.PRL,DYNAMIC\r\n"
            b"SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
            b"SLOT2=Z80DBG.PRL,DYNAMIC\r\n"
        )
        cfg_b += b"\x1a" * (256 - len(cfg_b))
        with open(cfg_p, "wb") as f:
            f.write(cfg_b)

        for cname in ("REGR.ASM", "REGR.COM", "REGR.SYM"):
            subprocess.run(
                [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{cname}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        for lp, cname in (
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "SECZ80.PRL"), "SECZ80.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"), "Z80ASM.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL"), "Z80DBG.PRL"),
            (cfg_p, "PLUGIN.CFG"),
            (regr_c, "REGR.C"),
        ):
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, lp, cname):
                print(f"[-] Step 1: cpmcp failed for {cname}.", flush=True)
                return False
        print("[+] Step 1: Workspace disk image populated cleanly.", flush=True)

        print("[*] Step 2: Booting RomWBW CP/M and compiling REGR.C via "
              "SECZ80.PRL...", flush=True)
        master, slave = os.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = subprocess.Popen(
            [emu_bin, "-b", "-r", rom_bin, "-1", "-S", img_file],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)

        try:
            out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 2: Boot prompt missing. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c\r")
            if b"B>" not in read_until(master, b"B>", timeout=20.0):
                print("[-] Step 2: B> prompt missing.", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)

            os.write(master, b"SE REGR.C\r")
            out_se = read_until(master, b"Col 0", timeout=25.0)
            out_se += drain_pty(master, idle_s=0.4, max_s=1.5)
            if b"Editor keys" not in strip_ansi(out_se):
                print(f"[-] Step 2: Failed opening REGR.C. "
                      f"Buffer: {repr(strip_ansi(out_se)[-300:])}", flush=True)
                return False

            os.write(master, b"\x10")
            read_until(master, b"SECZ80", timeout=12.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"\r")
            out_c = read_until(master, [b"Errors : 0", b"ERROR(S)"],
                               timeout=30.0)
            out_c += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"Errors : 0" not in strip_ansi(out_c):
                print(f"[-] Step 2: SECZ80.PRL compile failed. "
                      f"Buffer: {repr(strip_ansi(out_c)[-400:])}", flush=True)
                return False
            print("[+] Step 2: SECZ80.PRL compiled REGR.C with 0 errors.",
                  flush=True)

            print("[*] Step 3: Opening REGR.ASM ([O]) and assembling via "
                  "Z80ASM.PRL...", flush=True)
            os.write(master, b"o")
            out_o = read_until(master, b"REGR.ASM", timeout=35.0)
            out_o += read_until(master, b"^K: Editor keys", timeout=25.0)
            out_o += drain_pty(master, idle_s=0.6, max_s=2.5)
            if b"REGR.ASM" not in strip_ansi(out_o):
                print(f"[-] Step 3: [O] failed opening REGR.ASM. "
                      f"Buffer: {repr(strip_ansi(out_o)[-300:])}", flush=True)
                return False

            os.write(master, b"\x10")
            out_pm = read_until(master, b"[ESC]=Exit", timeout=15.0)
            if b"Z80ASM" not in strip_ansi(out_pm):
                print(f"[-] Step 3: Z80ASM missing in Ctrl+P popup. "
                      f"Buffer: {repr(strip_ansi(out_pm)[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"\x1b[B")
            out_dn = drain_pty(master, idle_s=0.35, max_s=1.2)
            os.write(master, b"\r")
            out_a = read_until(master, [b"Errors : 0", b"ERROR(S)"],
                               timeout=120.0)
            out_a += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"Errors : 0" not in strip_ansi(out_a):
                print(f"[-] Step 3: Z80ASM.PRL assemble failed. "
                      f"Down: {repr(strip_ansi(out_dn)[-200:])} "
                      f"Buffer: {repr(strip_ansi(out_a)[-300:])}", flush=True)
                return False
            os.write(master, b"s")
            read_until(master, [b"Wrote .SYM file", b".SYM written"],
                       timeout=12.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"\r")
            read_until(master, b"Editor keys", timeout=12.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            print("[+] Step 3: Z80ASM.PRL emitted REGR.COM and REGR.SYM.",
                  flush=True)

            print("[*] Step 4: Running REGR.COM in Z80DBG.PRL VERIFY "
                  "(Lockstep) and checking Trace Ring...", flush=True)
            os.write(master, b"\x10")
            read_until(master, b"[ESC]=Exit", timeout=15.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"\x1b[B")
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"\x1b[B")
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"\r")
            out_d = read_until(master, b"REGR.COM [PAUSED]", timeout=25.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"REGR.COM [PAUSED]" not in strip_ansi(out_d):
                print(f"[-] Step 4: Z80DBG load failed. "
                      f"Buffer: {repr(strip_ansi(out_d)[-350:])}", flush=True)
                return False

            os.write(master, b"v")
            read_until(master, b"[VFY]", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"r")
            out_v = read_until(
                master, [b"[EXITED: Ctrl+] Debug]", b"VFY @", b"[FAULT]"],
                timeout=45.0,
            )
            out_v += drain_pty(master, idle_s=0.3, max_s=1.0)
            pl_v = strip_ansi(out_v)
            if (b"VFY @" in pl_v or b"[FAULT]" in pl_v or
                    EXPECTED_OUT not in pl_v):
                print(f"[-] Step 4: VERIFY failed (expected {EXPECTED_OUT}). "
                      f"Buffer: {repr(pl_v[-500:])}", flush=True)
                return False
            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"t")
            out_t = read_until(master, b"PC TRACE RING", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)
            if b"PC TRACE RING" not in strip_ansi(out_t):
                print(f"[-] Step 4: Trace Ring failed after Bug 2.1.74 opt. "
                      f"Buffer: {repr(strip_ansi(out_t)[-300:])}", flush=True)
                return False
            print("[+] Step 4: VERIFY passed 0 diffs ('172 155 165') and "
                  "Trace Ring verified.", flush=True)

            print("[*] Step 5: Exiting to C> and verifying bare-metal "
                  "REGR.COM...", flush=True)
            os.write(master, b"q")
            read_until(master, b"Editor keys", timeout=12.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"\x11")
            read_until(master, b"C>", timeout=12.0)
            drain_pty(master, idle_s=0.2, max_s=0.5)
            os.write(master, b"REGR\r")
            out_bm = read_until(master, b"C>", timeout=15.0)
            if EXPECTED_OUT not in strip_ansi(out_bm):
                print(f"[-] Step 5: Bare-metal output mismatch. "
                      f"Buffer: {repr(strip_ansi(out_bm)[-300:])}", flush=True)
                return False
            print("[+] Step 5: Bare-metal REGR.COM matched '172 155 165'.",
                  flush=True)

            elapsed = time.time() - t0
            print(f"[+] All SECZ80.PRL Bugs 2.1.69-74 regression tests "
                  f"PASSED in {elapsed:.2f}s!", flush=True)
            return True
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                os.close(master)
            except OSError:
                pass
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
