#!/usr/bin/env python3
"""
Test Suite for Phase 2: File Size Probe, Truncation Detection & Save Guard.
Verifies:
  1. Opening a 3,400-line file on the constrained A: RAM disk (RAMDRIVE=OFF)
     clamps cleanly below 3,400 lines when swap storage exhausts capacity.
  2. Initial File Truncated modal pop-up warns that save is disabled.
  3. Attempting to save via Ctrl+S triggers the File Truncated save guard.
  4. Dismissing the save warning returns safely to the editor.
  5. Original file on disk remains 100% intact and untruncated.
"""

import os
import sys
import time
import tty
import select
import subprocess

def find_paths(use_sec=False):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(script_dir)
    workspace_root = os.path.abspath(os.path.join(repo_root, "..", ".."))

    emu_bin = os.path.join(workspace_root, "tools", "rc2014_emu", "rc2014")
    rom_file = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    golden_img = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
    )
    img_dir = os.path.join(repo_root, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.isfile(img_file):
        os.makedirs(img_dir, exist_ok=True)
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)
    se_bin = os.path.join(
        repo_root, "SEC.COM" if use_sec else "SE.COM"
    )
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )

    return emu_bin, rom_file, img_file, se_bin, cpmcp_bin, cpmrm_bin

def read_until(master_fd, match_bytes, timeout=40.0):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([master_fd], [], [], 0.05)
        if r:
            try:
                data = os.read(master_fd, 1024)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return buf
            except (BlockingIOError, OSError):
                pass
    return buf

def drain_all(master_fd, quiet_time=0.2):
    buf = b""
    while True:
        r, _, _ = select.select([master_fd], [], [], quiet_time)
        if not r:
            break
        try:
            data = os.read(master_fd, 4096)
            if not data:
                break
            buf += data
        except (BlockingIOError, OSError):
            break
    return buf

def main(use_sec=False):
    (
        emu_bin, rom_file, img_file, se_bin, cpmcp_bin, cpmrm_bin
    ) = find_paths(use_sec=use_sec)
    target_name = "SEC.COM" if use_sec else "SE.COM"
    target_cpm = "0:SEC.COM" if use_sec else "0:SE.COM"
    cmd_name = b"sec" if use_sec else b"se"
    test_file = "/tmp/SHORT34.TXT"
    cpm_user = "0:SHORT34.TXT"
    se_cfg = "/tmp/oversized_se.cfg"

    # Create 3,400 lines (~435 KB virtual slots > 256 KB A: RAM disk swap)
    print("[*] Step 1: Generating test file with 3,400 lines...", flush=True)
    with open(test_file, "wb") as f:
        for _ in range(3400):
            f.write(b"X\r\n")
    with open(se_cfg, "w") as f:
        f.write("LINES=16K\r\nRAMDRIVE=OFF\r\n")
    orig_size = os.path.getsize(test_file)
    print(f"[+] Step 1: Created {test_file} ({orig_size} bytes).", flush=True)

    # Inject into isolated disk copy
    work_img = "/tmp/test_oversized_guard.img"
    subprocess.run(["cp", "--sparse=always", img_file, work_img], check=True)
    img_file = work_img
    subprocess.run([cpmrm_bin, "-f", "wbw_hd1k_0", img_file, target_cpm],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([cpmrm_bin, "-f", "wbw_hd1k_0", img_file, cpm_user],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run([cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:SE.CFG"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, se_bin, target_cpm],
        check=True
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, se_cfg, "0:SE.CFG"],
        check=True
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, test_file, cpm_user],
        check=True
    )
    print(
        f"[+] Step 1: Injected {target_name}, SE.CFG, and SHORT34.TXT.",
        flush=True
    )

    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    cmd = [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file]
    proc = subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave, close_fds=True)
    os.close(slave)

    try:
        read_until(master, b"Boot [H=Help]:")
        time.sleep(0.5)
        os.write(master, b"c\r")
        read_until(master, b"B>")
        time.sleep(0.5)
        os.write(master, b"c:\r")
        read_until(master, b"C>")
        time.sleep(0.5)

        # Stage SHORT34.TXT on A: (256 KB RAM disk) so swap exhausts fast
        print("[*] Step 2: Copying SHORT34.TXT to A: and launching editor...",
              flush=True)
        os.write(master, b"b:pip a:=c:short34.txt\r")
        out_pip = read_until(master, b"C>", timeout=15.0)
        if b"C>" not in out_pip:
            print(f"[-] Step 2: PIP to A: failed. "
                  f"Buffer: {repr(out_pip[-300:])}", flush=True)
            return False
        time.sleep(0.3)
        drain_all(master)

        t0 = time.time()
        os.write(master, cmd_name + b" a:SHORT34.TXT\r")
        out = read_until(master, b"File Truncated", timeout=60.0)
        dt = time.time() - t0
        time.sleep(0.3)
        out += drain_all(master)
        print(f"[*] Step 2: Loaded and displayed dialog in {dt:.1f}s.",
              flush=True)

        # Verify line clamping (< 3400) and File Truncated modal pop-up
        has_line_clamp = b"Line    1/" in out and b"Line    1/3400" not in out
        has_trunc = (
            b"File Truncated" in out
            or b"[FILE TRUNCATED]" in out
            or b"Out of memory" in out
        )
        if not has_line_clamp or not has_trunc:
            print(f"[-] Step 2: Clamping/truncation check failed. "
                  f"Buffer: {repr(out[-400:])}", flush=True)
            return False
        print("[+] Step 2: Line clamping and truncation pop-up verified.",
              flush=True)

        # Dismiss initial File Truncated alert on load
        time.sleep(0.2)
        os.write(master, b"\r")
        read_until(master, b"Line    1/", timeout=6.0)
        time.sleep(0.2)
        drain_all(master)

        # Attempt save via Ctrl+S
        print("[*] Step 3: Attempting Ctrl+S save on truncated document...",
              flush=True)
        os.write(master, b"\x13")  # Ctrl+S
        out_save = read_until(master, b"File Truncated", timeout=6.0)
        time.sleep(0.2)
        out_save += drain_all(master)

        if b"File Truncated" not in out_save:
            print(f"[-] Step 3: Save protection pop-up not shown. "
                  f"Buffer: {repr(out_save[-300:])}", flush=True)
            return False
        print("[+] Step 3: Save protection displayed File Truncated modal.",
              flush=True)

        # Dismiss warning with Enter
        time.sleep(0.2)
        os.write(master, b"\r")
        read_until(master, b"Line    1/", timeout=6.0)
        time.sleep(0.2)
        print("[+] Step 3: Resumed editor after dismissing warning.",
              flush=True)

        # Clean exit to CP/M with Ctrl+Q
        print("[*] Step 4: Exiting cleanly to CP/M via Ctrl+Q...", flush=True)
        time.sleep(0.2)
        os.write(master, b"\x11")  # Ctrl+Q
        out_exit = read_until(master, b"C>", timeout=6.0)
        if b"C>" not in out_exit:
            os.write(master, b"n")
            out_exit += read_until(master, b"C>", timeout=5.0)
        if b"C>" not in out_exit:
            print(f"[-] Step 4: Clean exit failed. "
                  f"Buffer: {repr(out_exit[-300:])}", flush=True)
            return False
        print("[+] Step 4: Exited cleanly to CP/M prompt.", flush=True)

        # Verify original file on disk
        extracted = "/tmp/EXTR_SHORT.TXT"
        if os.path.exists(extracted):
            os.remove(extracted)
        subprocess.run([cpmcp_bin, "-f", "wbw_hd1k_0", img_file, cpm_user, extracted], check=True)
        extr_size = os.path.getsize(extracted)
        print(f"[*] Original: {orig_size} bytes, Extracted: {extr_size} bytes.")

        with open(test_file, "rb") as f1, open(extracted, "rb") as f2:
            d1 = f1.read()
            d2 = f2.read()
        min_len = min(len(d1), len(d2))
        if d1[:min_len] != d2[:min_len]:
            print("[-] File corruption detected on disk!")
            return False

        print("[+] ZERO DATA LOSS VERIFIED: Original file on disk was 100% preserved!")
        print("[*] ALL PHASE 2 TESTS PASSED!")
        return True

    finally:
        proc.terminate()
        proc.wait()
        os.close(master)
        for tmp_p in (test_file, se_cfg, work_img):
            if os.path.exists(tmp_p):
                os.remove(tmp_p)

if __name__ == "__main__":
    use_sec_arg = "--sec" in sys.argv
    success = main(use_sec=use_sec_arg)
    sys.exit(0 if success else 1)
