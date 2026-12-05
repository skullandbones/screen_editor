#!/usr/bin/env python3
"""
tests/test_z80dbg_phase3.py - Automated RomWBW E2E Test for Z80DBG.PRL Phase 3

Validates Split-Pane 80x24 & 120x40 IDE, Breakpoints, Step Over/Out, Memory
Dump, Changed-Register Highlights, and CP/M Args on a real SECZ80-compiled C
program (ECZ3.C -> ECZ3.ASM -> ECZ3.COM + ECZ3.SYM):
1. Opens ECZ3.C in SE.COM, compiles via SECZ80.PRL, opens ECZ3.ASM via [O].
2. Assembles ECZ3.ASM via Z80ASM.PRL and writes ECZ3.SYM via [S].
3. Launches Z80DBG.PRL on ECZ3.ASM:
   - Sets breakpoint on '_fact' via [B] -> verifies BPs:1 and BP set msg.
   - Runs [G] -> verifies Breakpoint hit at _fact and inline _fact: label.
   - Steps [S] -> verifies inverse-video changed-register highlight (\x1b[7m).
   - Clears BPs via [B] '-' -> verifies BPs:0; tests [U] Step Out and [N]
     Step Over.
   - Inspects '_g_sum' in Hex+ASCII Memory Dump via [M] -> verifies 0A 00
     (g_sum = 10) and [Tab] toggling back to Console Output.
   - Runs [G] to completion -> verifies [EXITED] and exact C output
     ('SECZ80_P3 OK' and '64 120 -7 0022').
   - Tests [A] Args modal ('HELLO 123') -> inspects 0080H via [M] and verifies
     'HELLO 123' in virtual CP/M command-line tail.
4. Switches SE.COM to 120x40 mode ('2' on splash), opens ECZ3.ASM, launches
   Z80DBG.PRL -> verifies simultaneous 4-pane 120x40 IDE ([120x40],
   BREAKPOINTS, MEMORY DUMP, and CONSOLE OUTPUT).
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

ECZ3_C = (
    "#define LIMIT 5\r\n"
    "int g_arr[4];\r\n"
    "int g_sum = 10;\r\n"
    "\r\n"
    "int fact(int n) {\r\n"
    "    if (n <= 1) return 1;\r\n"
    "    return n * fact(n - 1);\r\n"
    "}\r\n"
    "\r\n"
    "int main(void) {\r\n"
    "    int i;\r\n"
    "    int acc = 0;\r\n"
    "    int *p;\r\n"
    "    for (i = 1; i <= LIMIT; i++) {\r\n"
    "        if (i == 3) continue;\r\n"
    "        acc += i;\r\n"
    "    }\r\n"
    "    g_arr[0] = 7;\r\n"
    "    g_arr[1] = 35;\r\n"
    "    p = &g_arr[0];\r\n"
    "    acc = acc + p[0] + p[1] + g_sum;\r\n"
    "    puts(\"SECZ80_P3 OK\");\r\n"
    "    print_int(acc);\r\n"
    "    putchar(' ');\r\n"
    "    print_int(fact(5));\r\n"
    "    putchar(' ');\r\n"
    "    print_int(-42 / 6);\r\n"
    "    putchar(' ');\r\n"
    "    print_hex(bdos(12, 0));\r\n"
    "    putchar(10);\r\n"
    "    return 0;\r\n"
    "}\r\n"
)


def strip_ansi(data):
    return ANSI_RE.sub(b"", data)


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
            plain = strip_ansi(buf)
            for m in markers:
                if m in buf or m in plain:
                    return buf
    return buf


def drain_pty(fd, idle_s=0.35, max_s=2.0):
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

    print("[*] Step 1: Preparing workspace disk image with SECZ80.PRL, "
          "Z80ASM.PRL, Z80DBG.PRL, and ECZ3.C...", flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmp_dir = tempfile.mkdtemp(prefix="z80dbg_p3_")
    try:
        ecz_c_p = os.path.join(tmp_dir, "ECZ3.C")
        cfg_p = os.path.join(tmp_dir, "PLUGIN.CFG")
        with open(ecz_c_p, "wb") as f:
            f.write(ECZ3_C.encode("ascii"))

        cfg_lines = [
            b"SLOT0=SECZ80.PRL,DYNAMIC\r\n",
            b"SLOT1=Z80ASM.PRL,DYNAMIC\r\n",
            b"SLOT2=Z80DBG.PRL,DYNAMIC\r\n",
            b"SLOT3=\r\n",
            b"SLOT4=\r\n",
            b"SLOT5=\r\n",
            b"SLOT6=\r\n",
            b"SLOT7=\r\n",
        ]
        cfg_data = b"".join(cfg_lines)
        if len(cfg_data) < 128:
            cfg_data += b"\x1a" * (128 - len(cfg_data))
        with open(cfg_p, "wb") as f:
            f.write(cfg_data)

        for stale in ("ECZ3.ASM", "ECZ3.COM", "ECZ3.SYM", "ECZ3.MAP"):
            subprocess.run(
                [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{stale}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        inject_list = [
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "SECZ80.PRL"), "SECZ80.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"), "Z80ASM.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL"), "Z80DBG.PRL"),
            (cfg_p, "PLUGIN.CFG"),
            (ecz_c_p, "ECZ3.C"),
        ]
        for lp, cname in inject_list:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, lp, cname):
                print(f"[-] Step 1: cpmcp failed for {cname}.", flush=True)
                return False
        print("[+] Step 1: Disk image ready with full C->ASM->DBG suite.",
              flush=True)

        print("[*] Step 2: Booting RomWBW CP/M and compiling ECZ3.C via "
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

            os.write(master, b"SE ECZ3.C\r")
            out = read_until(master, b"Editor keys", timeout=25.0)
            out += drain_pty(master, idle_s=0.5, max_s=2.0)
            if b"Editor keys" not in strip_ansi(out):
                print(f"[-] Step 2: SE failed opening ECZ3.C. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False

            # Compile ECZ3.C -> ECZ3.ASM via SECZ80.PRL (Slot 0)
            os.write(master, b"\x10")
            read_until(master, b"SECZ80", timeout=12.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            os.write(master, b"\r")
            out = read_until(master, b"ECZ3.ASM (OK)", timeout=35.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.5)
            if b"ECZ3.ASM (OK)" not in strip_ansi(out):
                print(f"[-] Step 2: SECZ80 compilation failed. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False
            # Press [O] Open ECZ3.ASM directly in SE.COM
            os.write(master, b"o")
            out = read_until(master, b"^K: Editor keys", timeout=25.0)
            out += drain_pty(master, idle_s=0.6, max_s=2.5)
            if b"ECZ3.ASM" not in strip_ansi(out):
                print(f"[-] Step 2: [O] failed opening ECZ3.ASM. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False
            print("[+] Step 2: SECZ80.PRL compiled and opened ECZ3.ASM.",
                  flush=True)

            print("[*] Step 3: Assembling ECZ3.ASM via Z80ASM.PRL and "
                  "writing ECZ3.SYM...", flush=True)
            os.write(master, b"\x10")
            out_pm = read_until(master, b"Z80ASM", timeout=12.0)
            if b"Z80ASM" not in strip_ansi(out_pm):
                print(f"[-] Step 3: Z80ASM missing in Ctrl+P popup. "
                      f"Buffer: {repr(strip_ansi(out_pm)[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.25, max_s=1.0)
            # Slot 1 = Z80ASM -> Down + Enter
            os.write(master, b"\x1b[B")
            drain_pty(master, idle_s=0.25, max_s=0.8)
            os.write(master, b"\r")
            out = read_until(master, b"Z80 ASSEMBLER REPORT", timeout=65.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.5)
            if b"Write .SYM" not in strip_ansi(out):
                print(f"[-] Step 3: Z80ASM report missing. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False
            os.write(master, b"s")
            out = read_until(master, b"Wrote .SYM file", timeout=15.0)
            out += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"Wrote .SYM file" not in strip_ansi(out):
                print(f"[-] Step 3: Failed writing ECZ3.SYM. "
                      f"Buffer: {repr(strip_ansi(out)[-350:])}", flush=True)
                return False
            os.write(master, b"\r")
            read_until(master, b"Editor keys", timeout=12.0)
            drain_pty(master, idle_s=0.4, max_s=1.5)
            print("[+] Step 3: Z80ASM.PRL emitted ECZ3.COM + ECZ3.SYM.",
                  flush=True)

            print("[*] Step 4: Launching Z80DBG.PRL, setting breakpoint on "
                  "'_fact', and running [G]...", flush=True)
            os.write(master, b"\x10")
            read_until(master, b"Z80DBG", timeout=12.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            # Slot 2 = Z80DBG -> Down x2 + Enter
            os.write(master, b"\x1b[B")
            time.sleep(0.2)
            os.write(master, b"\x1b[B")
            drain_pty(master, idle_s=0.25, max_s=0.8)
            os.write(master, b"\r")
            out = read_until(master, b"DISASSEMBLY (.SYM:", timeout=45.0)
            out += drain_pty(master, idle_s=0.6, max_s=2.5)
            if b"DISASSEMBLY (.SYM:" not in strip_ansi(out):
                print(f"[-] Step 4: Z80DBG failed loading ECZ3.SYM. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False

            # Press [B] -> type "_fact" -> Enter
            os.write(master, b"b")
            read_until(master, b"TOGGLE BREAKPOINT", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"_fact\r")
            out = read_until(master, b"BP set at ", timeout=12.0)
            out += drain_pty(master, idle_s=0.35, max_s=1.2)
            plain = strip_ansi(out)
            if b"BP set at " not in plain or b"BPs:1" not in plain:
                print(f"[-] Step 4: Failed setting BP on _fact. "
                      f"Buffer: {repr(plain[-400:])}", flush=True)
                return False

            # Press [G] -> must break at _FACT!
            os.write(master, b"g")
            out = read_until(master, b"Breakpoint hit at ", timeout=25.0)
            out += drain_pty(master, idle_s=0.5, max_s=2.0)
            plain = strip_ansi(out)
            if (b"Breakpoint hit at " not in plain
                    or b"_FACT:" not in plain.upper()):
                print(f"[-] Step 4: Go did not hit BP at _fact. "
                      f"Buffer: {repr(plain[-500:])}", flush=True)
                return False
            print("[+] Step 4: Breakpoint on _fact hit cleanly with inline "
                  "_fact: label.", flush=True)

            print("[*] Step 5: Testing [S] inverse-video register highlight, "
                  "[B] clear, [U] Step Out, and [N] Step Over...", flush=True)
            os.write(master, b"s")
            out_s = read_until(master, b"\x1b[7m", timeout=10.0)
            out_s += drain_pty(master, idle_s=0.4, max_s=1.5)
            # Raw output must include inverse video ESC[7m for changed reg
            if out_s.count(b"\x1b[7m") < 2:
                print(f"[-] Step 5: Expected changed-reg ESC[7m highlight. "
                      f"Buffer: {repr(out_s[-400:])}", flush=True)
                return False

            # Clear breakpoints via [B] '-' so Step Out exits recursion cleanly
            os.write(master, b"b")
            read_until(master, b"TOGGLE BREAKPOINT", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"-\r")
            out_c = read_until(master, b"All breakpoints cleared",
                               timeout=12.0)
            out_c += drain_pty(master, idle_s=0.35, max_s=1.2)
            if b"BPs:0" not in strip_ansi(out_c):
                print(f"[-] Step 5: Clear breakpoints failed. "
                      f"Buffer: {repr(strip_ansi(out_c)[-400:])}", flush=True)
                return False

            # Step Out [U] of _fact(5)
            os.write(master, b"u")
            out_u = read_until(master, b"Step Out complete", timeout=25.0)
            out_u += drain_pty(master, idle_s=0.4, max_s=1.5)
            if b"Step Out complete" not in strip_ansi(out_u):
                print(f"[-] Step 5: [U] Step Out failed. "
                      f"Buffer: {repr(strip_ansi(out_u)[-400:])}", flush=True)
                return False

            # Step Over [N]
            os.write(master, b"n")
            out_n = drain_pty(master, idle_s=0.5, max_s=2.0)
            if b"[PAUSED]" not in strip_ansi(out_n):
                print(f"[-] Step 5: [N] Step Over did not remain PAUSED. "
                      f"Buffer: {repr(strip_ansi(out_n)[-400:])}", flush=True)
                return False
            print("[+] Step 5: Changed-reg highlights, BP clear, Step Out, "
                  "and Step Over verified.", flush=True)

            print("[*] Step 6: Testing [M] Reg-Ptr Memory (_g_sum), [Tab] "
                  "pane toggle, [R]un full-screen console, and [A] args...",
                  flush=True)
            os.write(master, b"m")
            read_until(master, b"MEMORY DUMP ADDRESS", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"_g_sum\r")
            out_m = read_until(master, b"REG POINTER MEMORY (16B)",
                               timeout=12.0)
            out_m += drain_pty(master, idle_s=0.4, max_s=1.5)
            plain_m = strip_ansi(out_m)
            if (b"REG POINTER MEMORY (16B)" not in plain_m
                    or b"0A 00" not in plain_m
                    or b" PC " not in plain_m
                    or b" SP " not in plain_m
                    or b" HL " not in plain_m):
                print(f"[-] Step 6: Reg-Ptr Memory or _g_sum (=0A 00) "
                      f"missing. Buffer: {repr(plain_m[-600:])}", flush=True)
                return False

            # [Tab] x2: Reg Memory -> Trace Ring -> Reg Memory
            os.write(master, b"\t")
            read_until(master, b"PC TRACE RING", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"\t")
            out_t = read_until(master, b"REG POINTER MEMORY (16B)",
                               timeout=10.0)
            out_t += drain_pty(master, idle_s=0.35, max_s=1.2)
            if b"REG POINTER MEMORY (16B)" not in strip_ansi(out_t):
                print(f"[-] Step 6: [Tab] did not return to Reg Memory. "
                      f"Buffer: {repr(strip_ansi(out_t)[-400:])}", flush=True)
                return False

            # Run [R] to completion -> Full-Screen Console -> Ctrl+] Debug
            os.write(master, b"r")
            out_g = read_until(master, b"[EXITED: Ctrl+] Debug]",
                               timeout=25.0)
            out_g += drain_pty(master, idle_s=0.5, max_s=2.0)
            plain_g = strip_ansi(out_g)
            if (b"SECZ80_P3 OK" not in plain_g
                    or b"64 120 -7 0022" not in plain_g):
                print(f"[-] Step 6: C program console output mismatch. "
                      f"Buffer: {repr(plain_g[-600:])}", flush=True)
                return False
            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=12.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)

            # Test [A] Args modal -> populate 0080H with "HELLO 123"
            os.write(master, b"a")
            read_until(master, b"TARGET .COM & CMDLINE ARGS", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"HELLO 123\r")
            out_a = read_until(master, b"Args applied & reloaded",
                               timeout=15.0)
            out_a += drain_pty(master, idle_s=0.4, max_s=1.5)
            if b"Args applied & reloaded" not in strip_ansi(out_a):
                print(f"[-] Step 6: [A] Args reload failed. "
                      f"Buffer: {repr(strip_ansi(out_a)[-400:])}", flush=True)
                return False

            os.write(master, b"m")
            read_until(master, b"MEMORY DUMP ADDRESS", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"0080\r")
            out_m2 = read_until(master, b"HELLO 123", timeout=12.0)
            out_m2 += drain_pty(master, idle_s=0.35, max_s=1.2)
            if b"HELLO 123" not in strip_ansi(out_m2):
                print(f"[-] Step 6: Virtual 0080H missing 'HELLO 123'. "
                      f"Buffer: {repr(strip_ansi(out_m2)[-500:])}", flush=True)
                return False

            # Quit Z80DBG -> Quit SE.COM
            os.write(master, b"q")
            read_until(master, b"Editor keys", timeout=12.0)
            drain_pty(master, idle_s=0.35, max_s=1.2)
            os.write(master, b"\x11")
            out_q = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in strip_ansi(out_q):
                print(f"[-] Step 6: Failed returning to C>. "
                      f"Buffer: {repr(out_q[-300:])}", flush=True)
                return False
            print("[+] Step 6: Memory Dump, Tab switch, C output "
                  "('64 120 -7 0022'), and CP/M 0080H args verified.",
                  flush=True)

            print("[*] Step 7: Verifying 120x40 4-pane IDE layout in "
                  "Z80DBG.PRL...", flush=True)
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"SE\r")
            out_sp = read_until(master, b"Plugin System", timeout=25.0)
            drain_pty(master, idle_s=0.4, max_s=1.5)
            # Press '2' for 120x40 Modern Screen Mode
            os.write(master, b"2")
            read_until(master, b"120x40", timeout=12.0)
            drain_pty(master, idle_s=0.4, max_s=1.5)
            # Open ECZ3.ASM via 'o' -> type ECZ3.ASM + Enter
            os.write(master, b"o")
            read_until(master, b"Open File", timeout=15.0)
            drain_pty(master, idle_s=0.5, max_s=2.0)
            os.write(master, b"ECZ3.ASM\r")
            out_ed = read_until(master, b"Line    1/", timeout=25.0)
            out_ed += drain_pty(master, idle_s=0.8, max_s=3.0)
            if b"Line    1/" not in strip_ansi(out_ed):
                print(f"[-] Step 7: Failed opening ECZ3.ASM in 120x40 mode. "
                      f"Buffer: {repr(strip_ansi(out_ed)[-400:])}", flush=True)
                return False

            os.write(master, b"\x10")
            out_p7 = read_until(master, b"Z80DBG", timeout=15.0)
            if b"Z80DBG" not in strip_ansi(out_p7):
                print(f"[-] Step 7: Ctrl+P popup missing Z80DBG in 120x40. "
                      f"Buffer: {repr(strip_ansi(out_p7)[-400:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.35, max_s=1.2)
            os.write(master, b"\x1b[B")
            time.sleep(0.25)
            os.write(master, b"\x1b[B")
            drain_pty(master, idle_s=0.35, max_s=1.0)
            os.write(master, b"\r")
            out_w = read_until(master, b"PC TRACE RING (", timeout=50.0)
            out_w += drain_pty(master, idle_s=0.6, max_s=2.5)
            plain_w = strip_ansi(out_w)
            checks_w = [
                b"[120x40]",
                b"DISASSEMBLY (.SYM:",
                b"BREAKPOINTS (Active:",
                b"REG POINTER MEMORY (16B)",
                b"PC TRACE RING (",
                b" BC'",
                b" HL'",
            ]
            for chk in checks_w:
                if chk not in plain_w:
                    print(f"[-] Step 7: 120x40 IDE missing {chk!r}. "
                          f"Buffer: {repr(plain_w[-600:])}", flush=True)
                    return False

            # Run [R] in 120x40 mode to verify full-geometry Console renders
            # captured text (regression guard for Bug 2.1.60).
            os.write(master, b"r")
            out_wg = read_until(master, b"[EXITED: Ctrl+] Debug]",
                                timeout=25.0)
            out_wg += drain_pty(master, idle_s=0.5, max_s=2.0)
            plain_wg = strip_ansi(out_wg)
            if (b"SECZ80_P3 OK" not in plain_wg
                    or b"64 120 -7 0022" not in plain_wg):
                print(f"[-] Step 7: 120x40 Console missing captured "
                      f"text. Buffer: {repr(plain_wg[-600:])}", flush=True)
                return False
            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=12.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)

            os.write(master, b"q")
            read_until(master, b"Editor keys", timeout=12.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"\x11")
            read_until(master, b"C>", timeout=12.0)
            print("[+] Step 7: 120x40 4-pane IDE layout and CONSOLE OUTPUT "
                  "verified cleanly.", flush=True)

            elapsed = time.time() - t0
            print(f"[+] All Z80DBG.PRL Phase 3 tests PASSED in "
                  f"{elapsed:.2f}s!", flush=True)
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
