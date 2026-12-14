#!/usr/bin/env python3
"""
tests/test_secz80_phase9c_prl.py - Automated RomWBW E2E Test for SECZ80.PRL
Phase 9C feature sync:
1. ANSI C89 multi-digit octal escapes (\\0.. \\377), hex escapes (\\xHH), and
   single-character escapes (\\a, \\b, \\f, \\v) in strings and char literals.
2. Anonymous nested struct field promotion (single and double nesting).
3. Whole-struct assignment via Z80 LDIR (local, local init, chained a=b=c,
   global, nested struct member, and struct pointer dereference).
4. Missing-return warning under -Wall (Config [5] Warnings ON) for non-void,
   non-main functions without false positives on void, returning, or main().
"""

import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

P9C_C = (
    "struct Pt {\r\n"
    "    int x;\r\n"
    "    int y;\r\n"
    "};\r\n"
    "struct Box {\r\n"
    "    int id;\r\n"
    "    struct Pt inner;\r\n"
    "    int tag;\r\n"
    "};\r\n"
    "struct Anon {\r\n"
    "    int a;\r\n"
    "    struct {\r\n"
    "        int u;\r\n"
    "        struct {\r\n"
    "            int p;\r\n"
    "            int q;\r\n"
    "        };\r\n"
    "    };\r\n"
    "    int b;\r\n"
    "};\r\n"
    "struct Pt g_pt;\r\n"
    "int main(void) {\r\n"
    "    char *s1 = \"\\033[7m\";\r\n"
    "    char *s2 = \"\\0001\";\r\n"
    "    char *s3 = \"\\x41\\x42\\x0f\";\r\n"
    "    unsigned char *su = \"\\377\";\r\n"
    "    struct Anon an;\r\n"
    "    struct Pt a;\r\n"
    "    struct Pt b;\r\n"
    "    struct Pt c;\r\n"
    "    struct Pt e;\r\n"
    "    struct Pt f;\r\n"
    "    struct Pt *ptr;\r\n"
    "    struct Box b1;\r\n"
    "    struct Box b2;\r\n"
    "    print_int(s1[0]); putchar(' ');\r\n"
    "    print_int(s1[1]); putchar(' ');\r\n"
    "    print_int(s2[0]); putchar(' ');\r\n"
    "    print_int(s2[1]); putchar(' ');\r\n"
    "    print_int(s3[0]); putchar(' ');\r\n"
    "    print_int(s3[1]); putchar(' ');\r\n"
    "    print_int(s3[2]); putchar(' ');\r\n"
    "    print_int(su[0]); putchar(' ');\r\n"
    "    print_int('\\033'); putchar(' ');\r\n"
    "    print_int('\\x1b'); putchar(' ');\r\n"
    "    print_int('\\a'); putchar(' ');\r\n"
    "    print_int('\\b'); putchar(' ');\r\n"
    "    print_int('\\f'); putchar(' ');\r\n"
    "    print_int('\\v'); putchar(10);\r\n"
    "    an.a = 1; an.u = 2; an.p = 3; an.q = 4; an.b = 5;\r\n"
    "    print_int(sizeof(struct Anon)); putchar(' ');\r\n"
    "    print_int(an.a); putchar(' ');\r\n"
    "    print_int(an.u); putchar(' ');\r\n"
    "    print_int(an.p); putchar(' ');\r\n"
    "    print_int(an.q); putchar(' ');\r\n"
    "    print_int(an.b); putchar(10);\r\n"
    "    a.x = 11; a.y = 22;\r\n"
    "    b = a;\r\n"
    "    struct Pt d = a;\r\n"
    "    print_int(b.x); putchar(' ');\r\n"
    "    print_int(b.y); putchar(' ');\r\n"
    "    print_int(d.x); putchar(' ');\r\n"
    "    print_int(d.y); putchar(10);\r\n"
    "    a.x = 33; a.y = 44;\r\n"
    "    c = b = a;\r\n"
    "    g_pt = c;\r\n"
    "    e = g_pt;\r\n"
    "    print_int(b.x); putchar(' ');\r\n"
    "    print_int(c.y); putchar(' ');\r\n"
    "    print_int(e.x); putchar(' ');\r\n"
    "    print_int(e.y); putchar(10);\r\n"
    "    b1.id = 7; b1.inner.x = 55; b1.inner.y = 66; b1.tag = 9;\r\n"
    "    b2.id = 1; b2.inner.x = 0; b2.inner.y = 0; b2.tag = 2;\r\n"
    "    b2.inner = b1.inner;\r\n"
    "    ptr = &f;\r\n"
    "    *ptr = b1.inner;\r\n"
    "    a = *ptr;\r\n"
    "    print_int(b2.id); putchar(' ');\r\n"
    "    print_int(b2.inner.x); putchar(' ');\r\n"
    "    print_int(b2.inner.y); putchar(' ');\r\n"
    "    print_int(b2.tag); putchar(' ');\r\n"
    "    print_int(a.x); putchar(' ');\r\n"
    "    print_int(a.y); putchar(10);\r\n"
    "    puts(\"P9C OK\");\r\n"
    "    return 0;\r\n"
    "}\r\n"
)

P9CW_C = (
    "void ok_void(int a) {\r\n"
    "    print_int(a);\r\n"
    "}\r\n"
    "int ok_ret(int a) {\r\n"
    "    return a + 1;\r\n"
    "}\r\n"
    "int missing_ret(int a) {\r\n"
    "    ok_void(a);\r\n"
    "}\r\n"
    "int main(void) {\r\n"
    "    ok_void(ok_ret(5));\r\n"
    "    missing_ret(2);\r\n"
    "}\r\n"
)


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
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    res = subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, local_path, f"0:{cpm_name}"],
        capture_output=True,
    )
    return res.returncode == 0


def run_test():
    t0 = time.time()
    workspace_root = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    if not os.path.isdir(os.path.join(workspace_root, "tools")):
        workspace_root = os.path.abspath(
            os.path.join(REPO_ROOT, "..", "screen_editor")
        )
    img_dir = os.path.join(REPO_ROOT, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    golden_img = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
    )
    emu_bin = os.path.join(workspace_root, "tools", "rc2014_emu", "rc2014")
    rom_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )

    print("[*] Step 1: Preparing workspace disk image, plugins, and "
          "Phase 9C fixtures...", flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmpdir = tempfile.mkdtemp(prefix="se_secz80_phase9c_")
    try:
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        cfg_data = (
            b"SLOT0=SECZ80.PRL,DYNAMIC\r\n"
            b"SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
        )
        cfg_data += b"\x1a" * (256 - len(cfg_data))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_data)

        p9c_path = os.path.join(tmpdir, "P9C.C")
        with open(p9c_path, "wb") as fp:
            fp.write(P9C_C.encode("ascii"))

        p9cw_path = os.path.join(tmpdir, "P9CW.C")
        with open(p9cw_path, "wb") as fp:
            fp.write(P9CW_C.encode("ascii"))

        for stale in ("P9C.ASM", "P9C.COM", "P9CW.ASM", "P9CW.COM"):
            subprocess.run(
                [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{stale}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        files = [
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "SECZ80.PRL"), "SECZ80.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"), "Z80ASM.PRL"),
            (cfg_path, "PLUGIN.CFG"),
            (p9c_path, "P9C.C"),
            (p9cw_path, "P9CW.C"),
        ]
        for src, dst in files:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, src, dst):
                print(f"[-] Step 1: Failed injecting {dst}.", flush=True)
                return False
        print("[+] Step 1: Disk image ready with P9C.C and P9CW.C.",
              flush=True)

        print("[*] Step 2: Booting RomWBW and opening P9C.C in SE.COM...",
              flush=True)
        master, slave = os.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = subprocess.Popen(
            [emu_bin, "-b", "-r", rom_bin, "-1", "-S", img_file],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            close_fds=True,
        )
        os.close(slave)
        try:
            out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 2: Boot prompt missing. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c\r")
            out = read_until(master, b"B>", timeout=20.0)
            if b"B>" not in out:
                print(f"[-] Step 2: CP/M prompt missing. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)

            os.write(master, b"SE P9C.C\r")
            out_se = read_until(master, b"1/86", timeout=35.0)
            if b"1/86" not in out_se:
                print(f"[-] Step 2: SE.COM failed to open P9C.C. "
                      f"Buffer: {repr(out_se[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.6, max_s=2.5)
            print("[+] Step 2: SE.COM loaded P9C.C.", flush=True)

            print("[*] Step 3: Compiling P9C.C -> P9C.ASM via SECZ80.PRL "
                  "and assembling P9C.COM via Z80ASM.PRL...", flush=True)
            os.write(master, b"\x10")
            out_pm = read_until(master, b"SECZ80", timeout=12.0)
            if b"SECZ80" not in out_pm:
                print(f"[-] Step 3: SECZ80 missing in Ctrl+P popup. "
                      f"Buffer: {repr(out_pm[-300:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"\r")
            out_rep = read_until(
                master, b"SECZ80 C COMPILER REPORT", timeout=45.0
            )
            out_rep += drain_pty(master, idle_s=0.4, max_s=2.0)
            if (b"SECZ80 C COMPILER REPORT" not in out_rep or
                    b"P9C.ASM (OK)" not in out_rep or
                    b"Errors : 0" not in out_rep):
                print(f"[-] Step 3: Build Report mismatch on P9C.C. "
                      f"Buffer: {repr(out_rep[-350:])}", flush=True)
                return False

            os.write(master, b"o")
            out_op = read_until(master, b"^K: Editor keys", timeout=60.0)
            out_op += drain_pty(master, idle_s=0.8, max_s=3.0)
            if b"P9C.ASM" not in out_op:
                print(f"[-] Step 3: [O] failed to load P9C.ASM in SE.COM. "
                      f"Buffer: {repr(out_op[-350:])}", flush=True)
                return False

            os.write(master, b"\x10")
            out_pm2 = read_until(master, b"Z80ASM", timeout=15.0)
            if b"Z80ASM" not in out_pm2:
                print(f"[-] Step 3: Z80ASM missing in Ctrl+P popup. "
                      f"Buffer: {repr(out_pm2[-300:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"\x1b[B")
            drain_pty(master, idle_s=0.25, max_s=0.8)
            os.write(master, b"\r")
            out_z = read_until(master, b"Z80 ASSEMBLER REPORT", timeout=90.0)
            out_z += drain_pty(master, idle_s=0.4, max_s=2.0)
            if (b"Z80 ASSEMBLER REPORT" not in out_z or
                    b"P9C.COM (OK)" not in out_z or
                    b"Errors : 0" not in out_z):
                print(f"[-] Step 3: Z80ASM.PRL failed on P9C.ASM. "
                      f"Buffer: {repr(out_z[-350:])}", flush=True)
                return False
            os.write(master, b"\r")
            drain_pty(master, idle_s=0.4, max_s=1.5)
            os.write(master, b"\x11")
            out_ex = read_until(master, b"C>", timeout=15.0)
            if b"C>" not in out_ex:
                print(f"[-] Step 3: Failed exiting SE.COM. "
                      f"Buffer: {repr(out_ex[-250:])}", flush=True)
                return False
            print("[+] Step 3: P9C.C compiled & assembled cleanly to P9C.COM "
                  "(0 errors).", flush=True)

            print("[*] Step 4: Executing P9C.COM on CP/M and validating "
                  "escapes, anon structs, and LDIR copies...", flush=True)
            drain_pty(master)
            os.write(master, b"P9C\r")
            out_run = read_until(master, b"C>", timeout=15.0)
            expected_lines = [
                b"27 91 0 49 65 66 15 255 27 27 7 8 12 11",
                b"10 1 2 3 4 5",
                b"11 22 11 22",
                b"33 44 33 44",
                b"1 55 66 2 55 66",
                b"P9C OK",
            ]
            for exp in expected_lines:
                if exp not in out_run:
                    print(f"[-] Step 4: Missing expected output {exp!r}. "
                          f"Buffer: {repr(out_run[-400:])}", flush=True)
                    return False
            print("[+] Step 4: P9C.COM output verified 100% across all "
                  "Phase 9C runtime checks.", flush=True)

            print("[*] Step 5: Enabling -Wall ([5] Warnings) and compiling "
                  "P9CW.C to verify missing-return warning...", flush=True)
            drain_pty(master)
            os.write(master, b"SE\r")
            out_sp = read_until(master, b"Plugin System", timeout=30.0)
            if b"Plugin System" not in out_sp:
                print(f"[-] Step 5: SE.COM splash screen missing. "
                      f"Buffer: {repr(out_sp[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.4, max_s=1.5)
            os.write(master, b"p")
            out_pm2 = read_until(master, b"SECZ80", timeout=15.0)
            if b"SECZ80" not in out_pm2:
                print(f"[-] Step 5: Plugin Manager missing SECZ80. "
                      f"Buffer: {repr(out_pm2[-300:])}", flush=True)
                return False
            drain_pty(master)
            # Load SECZ80.PRL resident in Far RAM via 'm' so Config persists
            os.write(master, b"m")
            out_ld = read_until(master, b"FAR (32KB)", timeout=25.0)
            if b"FAR (32KB)" not in out_ld:
                print(f"[-] Step 5: Failed toggling SECZ80 to resident RAM. "
                      f"Buffer: {repr(out_ld[-300:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"c")
            out_cf = read_until(
                master, b"SECZ80 COMPILER CONFIGURATION", timeout=15.0
            )
            if b"SECZ80 COMPILER CONFIGURATION" not in out_cf:
                print(f"[-] Step 5: Config modal missing. "
                      f"Buffer: {repr(out_cf[-300:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"5")
            out_c5 = read_until(master, b"ON (-Wall)", timeout=10.0)
            if b"ON (-Wall)" not in out_c5:
                print(f"[-] Step 5: [5] Warnings toggle failed. "
                      f"Buffer: {repr(out_c5[-300:])}", flush=True)
                return False
            os.write(master, b"\r")
            drain_pty(master, idle_s=0.3, max_s=1.2)
            os.write(master, b"q")
            read_until(master, b"Plugin System", timeout=15.0)
            drain_pty(master, idle_s=0.3, max_s=1.2)
            os.write(master, b"o")
            out_br = read_until(
                master, b"Enter filename to open:", timeout=15.0
            )
            if b"Enter filename to open:" not in out_br:
                print(f"[-] Step 5: Open File browser prompt missing. "
                      f"Buffer: {repr(out_br[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"P9CW.C\r")
            out_ed = read_until(master, b"1/13", timeout=35.0)
            if b"1/13" not in out_ed:
                print(f"[-] Step 5: Opening P9CW.C from browser failed. "
                      f"Buffer: {repr(out_ed[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.6, max_s=2.0)

            os.write(master, b"\x10")
            read_until(master, b"SECZ80", timeout=12.0)
            drain_pty(master)
            os.write(master, b"\r")
            out_wr = read_until(
                master, b"SECZ80 C COMPILER REPORT", timeout=35.0
            )
            out_wr += drain_pty(master, idle_s=0.4, max_s=2.0)
            if (b"P9CW.ASM (OK)" not in out_wr or
                    b"Warn : 1" not in out_wr or
                    b"Err : 0" not in out_wr):
                print(f"[-] Step 5: Missing-return warning count mismatch. "
                      f"Buffer: {repr(out_wr[-350:])}", flush=True)
                return False
            os.write(master, b"\r")
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"\x11")
            read_until(master, b"C>", timeout=12.0)
            print("[+] Step 5: -Wall missing-return warning verified "
                  "(Warn : 1, Err : 0).", flush=True)
        finally:
            try:
                proc.kill()
                proc.wait(timeout=3.0)
            except OSError:
                pass
            try:
                os.close(master)
            except OSError:
                pass

        elapsed = time.time() - t0
        print(f"[+] All SECZ80 Phase 9C (SECZ80.PRL) tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
