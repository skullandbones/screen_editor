#!/usr/bin/env python3
"""
tests/test_secz80_prl_hello.py - Automated RomWBW E2E Test for HELLO.C

Validates that SECZ80.PRL compiles standard C programs using:
- #include <stdio.h>
- int main(int argc, char *argv[]) array-of-pointer parameter syntax
- printf() with %d, %s, %u, %x, %X, %c, %% format specifiers
- CP/M 0080H command-line argument parsing into argc and argv[]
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

HELLO_C = (
    "#include <stdio.h>\r\n"
    "\r\n"
    "int main(int argc, char *argv[])\r\n"
    "{\r\n"
    "    int i;\r\n"
    "\r\n"
    "    printf(\"Hello, World from CP/M!\\r\\n\");\r\n"
    "\r\n"
    "    if (argc > 1) {\r\n"
    "        printf(\"Command line arguments:\\r\\n\");\r\n"
    "        for (i = 1; i < argc; i++) {\r\n"
    "            printf(\"  argv[%d] = %s\\r\\n\", i, argv[i]);\r\n"
    "        }\r\n"
    "    }\r\n"
    "\r\n"
    "    return 0;\r\n"
    "}\r\n"
)

PFMT_C = (
    "#include <stdio.h>\r\n"
    "int main(int argc, char **argv) {\r\n"
    "    printf(\"fmt:%c:%d:%u:%x:%X:%%:%s\\r\\n\",\r\n"
    "           'Z', -42, 65000, 26, 26, argv[1]);\r\n"
    "    if (argc > 1) {\r\n"
    "        printf(\"ch0:%c\\r\\n\", argv[1][0]);\r\n"
    "    }\r\n"
    "    return 0;\r\n"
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


def compile_and_assemble(master, base_name, step_num):
    """Open <base>.C in SE.COM, compile with SECZ80.PRL, assemble Z80ASM."""
    src_name = f"{base_name}.C"
    asm_name = f"{base_name}.ASM"
    com_name = f"{base_name}.COM"

    drain_pty(master, idle_s=0.15, max_s=0.5)
    os.write(master, f"SE {src_name}\r".encode("ascii"))
    out_se = read_until(master, b"^K: Editor keys", timeout=25.0)
    if b"^K: Editor keys" not in out_se:
        print(f"[-] Step {step_num}: SE.COM failed to open {src_name}. "
              f"Buffer: {repr(out_se[-300:])}", flush=True)
        return False
    drain_pty(master, idle_s=0.5, max_s=2.0)

    os.write(master, b"\x10")
    out_pm = read_until(master, b"SECZ80", timeout=12.0)
    if b"SECZ80" not in out_pm:
        print(f"[-] Step {step_num}: SECZ80 missing in Ctrl+P popup. "
              f"Buffer: {repr(out_pm[-300:])}", flush=True)
        return False
    drain_pty(master)

    os.write(master, b"\r")
    out_rep = read_until(
        master,
        [b"SECZ80 C COMPILER REPORT", b"ERROR(S)"],
        timeout=35.0,
    )
    out_rep += drain_pty(master, idle_s=0.4, max_s=2.0)
    # Verify 50x7 Compiling Wait modal preceded Build Report
    wait_c_pos = out_rep.find(b"SECZ80 C COMPILER")
    rep_c_pos = out_rep.find(b"SECZ80 C COMPILER REPORT")
    exp_comp = f"Compiling {src_name} -> {asm_name}".encode("ascii")
    if (wait_c_pos == -1 or rep_c_pos == -1 or wait_c_pos >= rep_c_pos or
            b"\x1b[8;16H" not in out_rep or
            exp_comp not in out_rep or
            b"Compiling C source to Z80 ASM..." not in out_rep or
            b"Please wait..." not in out_rep):
        print(f"[-] Step {step_num}: Compiling Wait modal missing on "
              f"{src_name}. Buffer: {repr(out_rep[:400])}", flush=True)
        return False
    if (b"SECZ80 C COMPILER REPORT" not in out_rep or
            f"{asm_name} (OK)".encode("ascii") not in out_rep or
            b"Errors : 0" not in out_rep):
        print(f"[-] Step {step_num}: SECZ80.PRL failed on {src_name}. "
              f"Buffer: {repr(out_rep[-350:])}", flush=True)
        return False

    os.write(master, b"o")
    out_op = read_until(master, b"^K: Editor keys", timeout=25.0)
    out_op += drain_pty(master, idle_s=0.5, max_s=2.0)
    if asm_name.encode("ascii") not in out_op:
        print(f"[-] Step {step_num}: [O] failed to load {asm_name}. "
              f"Buffer: {repr(out_op[-300:])}", flush=True)
        return False

    os.write(master, b"\x10")
    out_pm2 = read_until(master, b"Z80ASM", timeout=12.0)
    if b"Z80ASM" not in out_pm2:
        print(f"[-] Step {step_num}: Z80ASM missing in Ctrl+P popup. "
              f"Buffer: {repr(out_pm2[-300:])}", flush=True)
        return False
    drain_pty(master)
    os.write(master, b"\x1b[B")
    drain_pty(master, idle_s=0.25, max_s=0.8)
    os.write(master, b"\r")
    out_z = read_until(
        master,
        [b"Z80 ASSEMBLER REPORT", b"ERROR(S)"],
        timeout=65.0,
    )
    out_z += drain_pty(master, idle_s=0.4, max_s=2.0)
    # Verify 50x7 Assembling Wait modal (Pass 1 + Pass 2) preceded Report
    wait_a_pos = out_z.find(b"Z80 ASSEMBLER (Z80ASM)")
    rep_a_pos = out_z.find(b"Z80 ASSEMBLER REPORT")
    exp_asm = f"Assembling {asm_name} -> {com_name}".encode("ascii")
    if (wait_a_pos == -1 or rep_a_pos == -1 or wait_a_pos >= rep_a_pos or
            b"\x1b[8;16H" not in out_z or
            exp_asm not in out_z or
            b"Pass 1: Collecting symbols..." not in out_z or
            b"Pass 2: Generating binary..." not in out_z or
            b"Please wait..." not in out_z):
        print(f"[-] Step {step_num}: Assembling Wait modal missing on "
              f"{asm_name}. Buffer: {repr(out_z[:400])}", flush=True)
        return False
    if (b"Z80 ASSEMBLER REPORT" not in out_z or
            f"{com_name} (OK)".encode("ascii") not in out_z or
            b"Errors : 0" not in out_z):
        print(f"[-] Step {step_num}: Z80ASM.PRL failed on {asm_name}. "
              f"Buffer: {repr(out_z[-350:])}", flush=True)
        return False

    os.write(master, b"\r")
    read_until(master, asm_name.encode("ascii"), timeout=12.0)
    drain_pty(master, idle_s=0.3, max_s=1.2)
    os.write(master, b"\x11")
    out_ex = read_until(master, b"C>", timeout=12.0)
    if b"C>" not in out_ex:
        print(f"[-] Step {step_num}: Failed exiting SE.COM. "
              f"Buffer: {repr(out_ex[-250:])}", flush=True)
        return False
    return True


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

    print("[*] Step 1: Preparing workspace disk image with HELLO.C and "
          "PFMT.C...", flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmpdir = tempfile.mkdtemp(prefix="se_secz80_hello_")
    try:
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        cfg_data = (
            b"SLOT0=SECZ80.PRL,DYNAMIC\r\n"
            b"SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
        )
        cfg_data += b"\x1a" * (256 - len(cfg_data))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_data)

        hello_path = os.path.join(tmpdir, "HELLO.C")
        with open(hello_path, "wb") as fp:
            fp.write(HELLO_C.encode("ascii"))

        pfmt_path = os.path.join(tmpdir, "PFMT.C")
        with open(pfmt_path, "wb") as fp:
            fp.write(PFMT_C.encode("ascii"))

        for stale in ("HELLO.ASM", "HELLO.COM", "PFMT.ASM", "PFMT.COM"):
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
            (hello_path, "HELLO.C"),
            (pfmt_path, "PFMT.C"),
        ]
        for src, dst in files:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, src, dst):
                print(f"[-] Step 1: Failed injecting {dst}.", flush=True)
                return False
        print("[+] Step 1: Disk image ready with HELLO.C and PFMT.C.",
              flush=True)

        print("[*] Step 2: Booting RomWBW emulator to C>...", flush=True)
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
            out = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in out:
                print(f"[-] Step 2: C> prompt missing. "
                      f"Buffer: {repr(out[-250:])}", flush=True)
                return False
            print("[+] Step 2: RomWBW CP/M booted at C>.", flush=True)

            print("[*] Step 3: Compiling HELLO.C -> HELLO.ASM -> HELLO.COM "
                  "in SE.COM...", flush=True)
            if not compile_and_assemble(master, "HELLO", 3):
                return False
            print("[+] Step 3: HELLO.C compiled and assembled (0 errors).",
                  flush=True)

            print("[*] Step 4: Executing HELLO without arguments...",
                  flush=True)
            drain_pty(master)
            os.write(master, b"HELLO\r")
            out_h0 = read_until(master, b"C>", timeout=12.0)
            if (b"Hello, World from CP/M!" not in out_h0 or
                    b"Command line arguments:" in out_h0):
                print(f"[-] Step 4: HELLO (no args) output mismatch. "
                      f"Buffer: {repr(out_h0[-350:])}", flush=True)
                return False
            print("[+] Step 4: HELLO (no args) output verified.", flush=True)

            print("[*] Step 5: Executing HELLO FOO BAR 42 with arguments...",
                  flush=True)
            drain_pty(master)
            os.write(master, b"HELLO FOO BAR 42\r")
            out_h1 = read_until(master, b"C>", timeout=12.0)
            expected = [
                b"Hello, World from CP/M!",
                b"Command line arguments:",
                b"  argv[1] = FOO",
                b"  argv[2] = BAR",
                b"  argv[3] = 42",
            ]
            for item in expected:
                if item not in out_h1:
                    print(f"[-] Step 5: Missing {item!r} in HELLO output. "
                          f"Buffer: {repr(out_h1[-350:])}", flush=True)
                    return False
            print("[+] Step 5: HELLO FOO BAR 42 argc/argv output verified.",
                  flush=True)

            print("[*] Step 6: Compiling PFMT.C and verifying printf formats "
                  "and argv[1][0]...", flush=True)
            if not compile_and_assemble(master, "PFMT", 6):
                return False
            drain_pty(master)
            os.write(master, b"PFMT ALPHA\r")
            out_pf = read_until(master, b"C>", timeout=12.0)
            if (b"fmt:Z:-42:65000:1a:1A:%:ALPHA" not in out_pf or
                    b"ch0:A" not in out_pf):
                print(f"[-] Step 6: PFMT output mismatch. "
                      f"Buffer: {repr(out_pf[-350:])}", flush=True)
                return False
            print("[+] Step 6: PFMT printf formats and argv[1][0] verified.",
                  flush=True)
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
        print(f"[+] All SECZ80 HELLO.C & printf tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
