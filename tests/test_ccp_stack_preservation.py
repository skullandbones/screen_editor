#!/usr/bin/env python3
"""
Test Suite: CP/M CCP Stack Preservation & Headroom Verification

Validates that neither the static stack pointer configuration nor the
runtime execution stack in SE.COM, SE_NEXT.COM, and SEC.COM splats over
the CP/M 2.2 Console Command Processor (0xD000..0xD7FF).
"""

import os
import pty
import select
import subprocess
import sys
import time
import tty

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
CHECK_CCP_SCRIPT = os.path.join(PROJECT_DIR, "check_ccp.py")
DISKS_DIR = os.path.join(PROJECT_DIR, "disks")
LOCAL_IMAGE = os.path.join(DISKS_DIR, "hd1k_combo.img")


def resolve_tools_dir(start_dir):
    env_tools = os.environ.get("TOOLS_DIR") or os.environ.get("TOOL_DIR")
    if env_tools:
        cand = os.path.abspath(os.path.expanduser(env_tools))
        if os.path.isdir(os.path.join(cand, "romwbw_src")):
            return cand
        if os.path.isdir(os.path.join(cand, "tools", "romwbw_src")):
            return os.path.join(cand, "tools")
        up2 = os.path.abspath(os.path.join(cand, "..", ".."))
        if os.path.isdir(os.path.join(up2, "romwbw_src")):
            return up2
    curr = os.path.abspath(start_dir)
    while curr != os.path.dirname(curr):
        cand = os.path.join(curr, "tools")
        if os.path.isdir(os.path.join(cand, "romwbw_src")):
            return cand
        curr = os.path.dirname(curr)
    return os.path.abspath(os.path.join(start_dir, "..", "..", "tools"))


def read_until(master, match_bytes, timeout=10.0):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([master], [], [], 0.05)
        if r:
            try:
                data = os.read(master, 1024)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return buf
            except (BlockingIOError, OSError):
                break
    return buf


def drain_all(master, quiet_time=0.1):
    time.sleep(0.05)
    while True:
        r, _, _ = select.select([master], [], [], quiet_time)
        if not r:
            break
        try:
            data = os.read(master, 2048)
            if not data:
                break
        except (BlockingIOError, OSError):
            break


def run_test():
    start_time = time.time()
    print("[*] Starting CP/M CCP Stack Preservation Verification...",
          flush=True)

    # Step 1: Audit SE.COM stack boundary
    print("[*] Step 1: Auditing SE.COM stack boundary in check_ccp.py...",
          flush=True)
    se_bin = os.path.join(PROJECT_DIR, "SE.COM")
    cmd_se = [sys.executable, CHECK_CCP_SCRIPT, se_bin]
    res_se = subprocess.run(cmd_se, capture_output=True, text=True,
                            cwd=PROJECT_DIR)
    if res_se.returncode != 0:
        print(f"[-] Step 1: check_ccp.py failed on SE.COM: "
              f"Buffer: {repr(res_se.stdout)}", flush=True)
        return False
    if "Stack has not splatted over CCP" not in res_se.stdout:
        print(f"[-] Step 1: Expected stack preservation banner on SE.COM. "
              f"Buffer: {repr(res_se.stdout)}", flush=True)
        return False
    print("[+] Step 1: SE.COM stack boundary verified below CCP boundary.",
          flush=True)

    # Step 2: Audit SE_NEXT.COM stack boundary
    print("[*] Step 2: Auditing SE_NEXT.COM stack boundary...", flush=True)
    next_bin = os.path.join(PROJECT_DIR, "SE_NEXT.COM")
    cmd_next = [sys.executable, CHECK_CCP_SCRIPT, next_bin]
    res_next = subprocess.run(cmd_next, capture_output=True, text=True,
                              cwd=PROJECT_DIR)
    if res_next.returncode != 0:
        print(f"[-] Step 2: check_ccp.py failed on SE_NEXT.COM: "
              f"Buffer: {repr(res_next.stdout)}", flush=True)
        return False
    if "Stack has not splatted over CCP" not in res_next.stdout:
        print(f"[-] Step 2: Expected stack preservation on SE_NEXT.COM. "
              f"Buffer: {repr(res_next.stdout)}", flush=True)
        return False
    print("[+] Step 2: SE_NEXT.COM stack verified below CCP boundary.",
          flush=True)

    # Step 3: Audit SEC.COM stack boundary
    print("[*] Step 3: Auditing SEC.COM stack boundary...", flush=True)
    sec_bin = os.path.join(PROJECT_DIR, "SEC.COM")
    cmd_sec = [sys.executable, CHECK_CCP_SCRIPT, sec_bin]
    res_sec = subprocess.run(cmd_sec, capture_output=True, text=True,
                             cwd=PROJECT_DIR)
    if res_sec.returncode != 0:
        print(f"[-] Step 3: check_ccp.py failed on SEC.COM: "
              f"Buffer: {repr(res_sec.stdout)}", flush=True)
        return False
    if "Stack has not splatted over CCP" not in res_sec.stdout:
        print(f"[-] Step 3: Expected stack preservation on SEC.COM. "
              f"Buffer: {repr(res_sec.stdout)}", flush=True)
        return False
    print("[+] Step 3: SEC.COM stack verified below CCP boundary.",
          flush=True)

    # Step 4: Negative test for simulated stack overrun into CCP
    print("[*] Step 4: Testing negative detection when stack penetrates CCP...",
          flush=True)
    cmd_fail = [sys.executable, CHECK_CCP_SCRIPT, "--ccp-base", "0xCF00",
                sec_bin]
    res_fail = subprocess.run(cmd_fail, capture_output=True, text=True,
                              cwd=PROJECT_DIR)
    if res_fail.returncode == 0:
        print(f"[-] Step 4: check_ccp.py must fail when stack exceeds CCP. "
              f"Buffer: {repr(res_fail.stdout)}", flush=True)
        return False
    if "splats over CCP" not in res_fail.stdout:
        print(f"[-] Step 4: Missing expected overflow message. "
              f"Buffer: {repr(res_fail.stdout)}", flush=True)
        return False
    print("[+] Step 4: Negative detection of stack penetration verified.",
          flush=True)

    # Step 5: Runtime CP/M emulator CCP integrity verification
    print("[*] Step 5: Verifying runtime CCP preservation in emulator...",
          flush=True)
    tools_dir = resolve_tools_dir(PROJECT_DIR)
    if not tools_dir:
        print("[-] Step 5: Tools directory not found.", flush=True)
        return False

    emu_bin = os.path.join(tools_dir, "rc2014_emu", "rc2014")
    rom_file = os.path.join(tools_dir, "romwbw_src", "Binary",
                            "RC2014_std.rom")
    if not os.path.isfile(emu_bin) or not os.path.isfile(rom_file):
        print("[-] Step 5: Emulator binary or ROM not found.", flush=True)
        return False

    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    cmd_emu = [emu_bin, "-b", "-r", rom_file, "-1", "-S", LOCAL_IMAGE]
    proc = subprocess.Popen(cmd_emu, stdin=slave, stdout=slave, stderr=slave,
                            close_fds=True)
    os.close(slave)

    try:
        out = read_until(master, b"Boot [H=Help]:", timeout=8.0)
        if b"Boot [H=Help]:" not in out:
            print(f"[-] Step 5: Boot prompt not detected. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
            return False

        time.sleep(0.5)
        os.write(master, b"c\r")
        out = read_until(master, b"B>", timeout=8.0)
        if b"B>" not in out:
            print(f"[-] Step 5: CP/M boot failed. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
            return False

        time.sleep(0.5)
        os.write(master, b"c:\r")
        out = read_until(master, b"C>", timeout=12.0)
        if b"C>" not in out:
            print(f"[-] Step 5: Drive C: switch failed. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
            return False

        # Launch SEC.COM with document parameter
        time.sleep(0.5)
        os.write(master, b"sec 2.TXT\r")
        out = read_until(master, b"Line    1/2", timeout=30.0)
        if b"Line    1/2" not in out or b"First line of two" not in out:
            print(f"[-] Step 5: SEC 2.TXT document display failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False

        # Clean exit to CP/M with Ctrl+Q
        drain_all(master)
        time.sleep(0.2)
        os.write(master, b"\x11")
        out = read_until(master, b"C>", timeout=8.0)
        if b"C>" not in out:
            print(f"[-] Step 5: Clean exit to CP/M failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False

        # Issue directory command to ensure CCP command processor is intact
        time.sleep(0.2)
        os.write(master, b"dir 2.txt\r")
        out = read_until(master, b"C>", timeout=6.0)
        if b"TXT" not in out:
            print(f"[-] Step 5: CCP command execution failed after exit. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False

        print("[+] Step 5: Runtime CCP preservation and command integrity "
              "verified.", flush=True)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        os.close(master)

    elapsed = time.time() - start_time
    print(f"[+] All CP/M CCP Stack Preservation tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return True


if __name__ == "__main__":
    if not run_test():
        sys.exit(1)
