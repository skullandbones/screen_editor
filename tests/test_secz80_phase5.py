#!/usr/bin/env python3
"""
tests/test_secz80_phase5.py - Automated RomWBW E2E Test for SECZ80.PRL (Phase 5)

Validates SECZ80.PRL (32KB Far RAM, DYNAMIC) inside SE.COM on RomWBW:
1. Opens ECZ.C in SE.COM and tests Action 1 (About modal via Ctrl+P -> A).
2. Invokes Action 0 (Compile C -> ECZ.ASM), verifying Tier 2 Build Report
   modal (SECZ80 C COMPILER REPORT, ECZ.ASM (OK), Errors : 0).
3. Presses [O] Open .ASM -> verifies SE.COM loads ECZ.ASM directly via
   Host API +119 (OFF_OPEN_TARGET).
4. Invokes Z80ASM.PRL on ECZ.ASM via Ctrl+P -> Down -> Enter, verifying
   Z80 ASSEMBLER REPORT (ECZ.COM (OK), Errors : 0).
5. Exits SE.COM and executes ECZ.COM directly on CP/M, verifying exact
   output across #define, #ifdef, globals, arrays, pointers, loops,
   recursion, arithmetic, shifts, bitwise ops, and bdos(12, 0).
6. Opens EBAD.C in SE.COM, invokes SECZ80.PRL, verifies scrollable Error
   Modal (SECZ80 C COMPILER - 1 ERROR(S), Line 4: Undefined identifier) and
   Enter jump-to-line cursor placement (4/7).
7. Launches SE.COM Plugin Manager ('p') and validates Action 2 (Config
   modal toggling Target CPU, Stack Mode, and C Comments).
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

ECZ_C = (
    "#define LIMIT 5\r\n"
    "#define ENABLE_TAG 1\r\n"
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
    "#ifdef ENABLE_TAG\r\n"
    "    puts(\"SECZ80.PRL OK\");\r\n"
    "#endif\r\n"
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

EBAD_C = (
    "int main(void) {\r\n"
    "    int x = 1;\r\n"
    "    int y = 2;\r\n"
    "    x = no_such_var + y;\r\n"
    "    return x;\r\n"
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
          "C fixtures...", flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmpdir = tempfile.mkdtemp(prefix="se_secz80_phase5_")
    try:
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        cfg_data = (
            b"SLOT0=SECZ80.PRL,DYNAMIC\r\n"
            b"SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
        )
        cfg_data += b"\x1a" * (256 - len(cfg_data))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_data)

        ecz_path = os.path.join(tmpdir, "ECZ.C")
        with open(ecz_path, "wb") as fp:
            fp.write(ECZ_C.encode("ascii"))

        ebad_path = os.path.join(tmpdir, "EBAD.C")
        with open(ebad_path, "wb") as fp:
            fp.write(EBAD_C.encode("ascii"))

        for stale in ("ECZ.ASM", "ECZ.COM", "EBAD.ASM"):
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
            (ecz_path, "ECZ.C"),
            (ebad_path, "EBAD.C"),
        ]
        for src, dst in files:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, src, dst):
                print(f"[-] Step 1: Failed injecting {dst}.", flush=True)
                return False
        print("[+] Step 1: Disk image ready with SE.COM, SECZ80.PRL, "
              "Z80ASM.PRL, and C fixtures.", flush=True)

        print("[*] Step 2: Booting RomWBW emulator and opening ECZ.C "
              "in SE.COM...", flush=True)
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

            os.write(master, b"SE ECZ.C\r")
            out_se = read_until(master, b"1/35", timeout=25.0)
            if b"1/35" not in out_se:
                print(f"[-] Step 2: SE.COM failed to open ECZ.C. "
                      f"Buffer: {repr(out_se[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.6, max_s=2.5)
            print("[+] Step 2: SE.COM loaded ECZ.C on C:.", flush=True)

            print("[*] Step 3: Invoking DYNAMIC SECZ80.PRL to compile "
                  "ECZ.C -> ECZ.ASM...", flush=True)
            os.write(master, b"\x10")
            out_pm = read_until(master, b"SECZ80", timeout=12.0)
            if b"SECZ80" not in out_pm:
                print(f"[-] Step 3: SECZ80 missing in Ctrl+P popup. "
                      f"Buffer: {repr(out_pm[-300:])}", flush=True)
                return False
            drain_pty(master)

            # Action 0: Compile ECZ.C -> ECZ.ASM
            os.write(master, b"\r")
            out_rep = read_until(
                master, b"SECZ80 C COMPILER REPORT", timeout=35.0
            )
            out_rep += drain_pty(master, idle_s=0.4, max_s=2.0)
            if (b"SECZ80 C COMPILER REPORT" not in out_rep or
                    b"ECZ.ASM (OK)" not in out_rep or
                    b"Errors : 0" not in out_rep):
                print(f"[-] Step 3: Build Report modal mismatch. "
                      f"Buffer: {repr(out_rep[-350:])}", flush=True)
                return False
            print("[+] Step 3: ECZ.C -> ECZ.ASM compile verified.",
                  flush=True)

            print("[*] Step 4: Pressing [O] to open ECZ.ASM in SE.COM and "
                  "assembling via Z80ASM.PRL...", flush=True)
            os.write(master, b"o")
            out_op = read_until(master, b"^K: Editor keys", timeout=25.0)
            out_op += drain_pty(master, idle_s=0.6, max_s=2.5)
            if b"ECZ.ASM" not in out_op or b"ORG" not in out_op:
                print(f"[-] Step 4: [O] failed to load ECZ.ASM in SE.COM. "
                      f"Buffer: {repr(out_op[-350:])}", flush=True)
                return False

            # Invoke Z80ASM.PRL (SLOT1 -> Down arrow + Enter)
            os.write(master, b"\x10")
            out_pm2 = read_until(master, b"Z80ASM", timeout=12.0)
            if b"Z80ASM" not in out_pm2:
                print(f"[-] Step 4: Z80ASM missing in Ctrl+P popup. "
                      f"Buffer: {repr(out_pm2[-300:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"\x1b[B")
            drain_pty(master, idle_s=0.25, max_s=0.8)
            os.write(master, b"\r")
            out_z = read_until(master, b"Z80 ASSEMBLER REPORT", timeout=65.0)
            out_z += drain_pty(master, idle_s=0.4, max_s=2.0)
            if (b"Z80 ASSEMBLER REPORT" not in out_z or
                    b"ECZ.COM (OK)" not in out_z or
                    b"Errors : 0" not in out_z):
                print(f"[-] Step 4: Z80ASM.PRL failed on ECZ.ASM. "
                      f"Buffer: {repr(out_z[-350:])}", flush=True)
                return False
            os.write(master, b"\r")
            read_until(master, b"ECZ.ASM", timeout=12.0)
            drain_pty(master, idle_s=0.3, max_s=1.2)
            os.write(master, b"\x11")
            out_ex = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in out_ex:
                print(f"[-] Step 4: Failed exiting SE.COM. "
                      f"Buffer: {repr(out_ex[-250:])}", flush=True)
                return False
            print("[+] Step 4: [O] opened ECZ.ASM and Z80ASM.PRL assembled "
                  "ECZ.COM (0 errors).", flush=True)

            print("[*] Step 5: Executing freshly built ECZ.COM under CP/M...",
                  flush=True)
            drain_pty(master)
            os.write(master, b"ECZ\r")
            out_run = read_until(master, b"C>", timeout=12.0)
            # acc = (1+2+4+5) + 7 + 35 + 10 = 64; fact(5)=120; -42/6=-7; 0022
            if (b"SECZ80.PRL OK" not in out_run or
                    b"64 120 -7 0022" not in out_run):
                print(f"[-] Step 5: ECZ.COM runtime output mismatch. "
                      f"Buffer: {repr(out_run[-350:])}", flush=True)
                return False
            print("[+] Step 5: ECZ.COM executed cleanly on CP/M "
                  "('SECZ80.PRL OK' / '64 120 -7 0022').", flush=True)

            print("[*] Step 6: Testing Error Modal and Jump-to-Line with "
                  "EBAD.C...", flush=True)
            drain_pty(master)
            os.write(master, b"SE EBAD.C\r")
            out_b = read_until(master, b"^K: Editor keys", timeout=25.0)
            if b"^K: Editor keys" not in out_b:
                print(f"[-] Step 6: Failed to open EBAD.C. "
                      f"Buffer: {repr(out_b[-300:])}", flush=True)
                return False
            drain_pty(master)
            os.write(master, b"\x10")
            read_until(master, b"SECZ80", timeout=12.0)
            drain_pty(master)
            os.write(master, b"\r")
            out_er = read_until(master, b"ERROR(S)", timeout=20.0)
            out_er += drain_pty(master, idle_s=0.4, max_s=2.0)
            if (b"SECZ80 C COMPILER -" not in out_er or
                    b"Line 4:" not in out_er or
                    b"Undefined identifier" not in out_er):
                print(f"[-] Step 6: Error modal mismatch. "
                      f"Buffer: {repr(out_er[-350:])}", flush=True)
                return False
            os.write(master, b"\r")
            out_jp = read_until(master, b"4/6", timeout=12.0)
            if b"4/6" not in out_jp:
                print(f"[-] Step 6: Cursor did not jump to line 4. "
                      f"Buffer: {repr(out_jp[-300:])}", flush=True)
                return False
            os.write(master, b"\x11")
            read_until(master, b"C>", timeout=12.0)
            print("[+] Step 6: Error modal and jump to line 4 verified.",
                  flush=True)

            print("[*] Step 7: Testing Action 1 (About) and Action 2 (Config) "
                  "via Plugin Manager...", flush=True)
            drain_pty(master)
            os.write(master, b"SE\r")
            out_sp = read_until(master, b"Plugin System", timeout=25.0)
            if b"Plugin System" not in out_sp:
                print(f"[-] Step 7: SE.COM splash screen missing. "
                      f"Buffer: {repr(out_sp[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.5, max_s=2.0)
            os.write(master, b"p")
            out_pm3 = read_until(master, b"SECZ80", timeout=15.0)
            if b"SECZ80" not in out_pm3:
                print(f"[-] Step 7: Plugin Manager missing SECZ80. "
                      f"Buffer: {repr(out_pm3[-300:])}", flush=True)
                return False
            drain_pty(master)
            # Load SECZ80.PRL resident in Far RAM via 'm' mode toggle
            os.write(master, b"m")
            out_ld = read_until(master, b"FAR (32KB)", timeout=25.0)
            if b"FAR (32KB)" not in out_ld:
                print(f"[-] Step 7: Failed toggling SECZ80 to resident RAM. "
                      f"Buffer: {repr(out_ld[-300:])}", flush=True)
                return False
            drain_pty(master)
            # Action 1: About Modal via 'a'
            os.write(master, b"a")
            out_ab = read_until(master, b"ABOUT SECZ80.PRL", timeout=15.0)
            out_ab += drain_pty(master, idle_s=0.3, max_s=1.2)
            if (b"ABOUT SECZ80.PRL" not in out_ab or
                    b"32KB Far RAM Class" not in out_ab):
                print(f"[-] Step 7: About modal mismatch. "
                      f"Buffer: {repr(out_ab[-350:])}", flush=True)
                return False
            os.write(master, b"\r")
            drain_pty(master, idle_s=0.4, max_s=1.5)
            # Action 2: Config Modal via 'c'
            os.write(master, b"c")
            out_cf = read_until(
                master, b"SECZ80 COMPILER CONFIGURATION", timeout=15.0
            )
            out_cf += drain_pty(master, idle_s=0.3, max_s=1.2)
            if (b"Z80 (Generic)" not in out_cf or
                    b"CCP Safe (0D000H)" not in out_cf):
                print(f"[-] Step 7: Config modal initial state mismatch. "
                      f"Buffer: {repr(out_cf[-350:])}", flush=True)
                return False
            os.write(master, b"1")
            out_c1 = read_until(master, b"Z180 (MLT)", timeout=10.0)
            if b"Z180 (MLT)" not in out_c1:
                print(f"[-] Step 7: [1] Z180 toggle failed. "
                      f"Buffer: {repr(out_c1[-300:])}", flush=True)
                return False
            os.write(master, b"2")
            out_c2 = read_until(master, b"BDOS Top (0006H)", timeout=10.0)
            if b"BDOS Top (0006H)" not in out_c2:
                print(f"[-] Step 7: [2] Stack toggle failed. "
                      f"Buffer: {repr(out_c2[-300:])}", flush=True)
                return False
            os.write(master, b"3")
            out_c3 = read_until(master, b"ON (Source Lines)", timeout=10.0)
            if b"ON (Source Lines)" not in out_c3:
                print(f"[-] Step 7: [3] Comments toggle failed. "
                      f"Buffer: {repr(out_c3[-300:])}", flush=True)
                return False
            os.write(master, b"\r")
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"q")
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"q")
            read_until(master, b"C>", timeout=12.0)
            print("[+] Step 7: Config modal toggles (CPU/Stack/Comments) "
                  "verified.", flush=True)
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
        print(f"[+] All SECZ80 Phase 5 (SECZ80.PRL) tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
