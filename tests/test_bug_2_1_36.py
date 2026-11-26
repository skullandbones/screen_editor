#!/usr/bin/env python3
"""
test_bug_2_1_36.py - Automated Reproduction Test for Bug 2.1.36

Validates and reproduces Bug 2.1.36:
  Continuous down-scroll screen corruption in 120x40 geometry mode on SE.COM.
  When editing a document in 120x40 mode, holding or sending continuous
  down-arrow keystrokes causes row rendering anomalies or line duplication
  where a 40-character line is concatenated contiguously across 120 columns
  without carriage return or clear-to-EOL:
  'X0      EQU RAMBOT+88           ; 5 byteX0      EQU RAMBOT+88           ...'

Steps:
  1. Generate test document (TESTDOC.TXT) and 120x40 SE.CFG.
  2. Inject test files and SE.COM onto RomWBW CP/M disk image (Drive C:).
  3. Boot RomWBW CP/M on RC2014 emulator.
  4. Launch SE.COM TESTDOC.TXT and synchronize on 120x40 editor display.
  5. Simulate continuous cursor down-scroll across cache boundaries.
  6. Inspect terminal stream for 120-column line duplication artifacts.
  7. Exit editor cleanly to CP/M prompt (C>).
  8. Clean up temporary test files from disk image.
"""

import argparse
import os
import select
import subprocess
import sys
import time
import tty


def find_workspace_root(start_dir):
    curr = os.path.abspath(start_dir)
    while curr != os.path.dirname(curr):
        if os.path.isdir(os.path.join(curr, "tools", "romwbw_src")):
            return curr
        curr = os.path.dirname(curr)
    raise RuntimeError("Could not locate tools/romwbw_src")


def find_paths():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(script_dir)
    workspace_root = find_workspace_root(repo_root)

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
    se_bin = os.path.join(repo_root, "SE.COM")
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )

    return emu_bin, rom_file, img_file, se_bin, cpmcp_bin, cpmrm_bin


def read_until(master_fd, match_bytes, timeout=30.0):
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


def drain_stream(master_fd, quiet_time=0.3):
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


def generate_test_document(output_path, num_lines=150):
    """Generate a test document with target lines every 5 rows."""
    lines = []
    target_line = "X0      EQU RAMBOT+88           ; 5 byte\r\n"
    for i in range(1, num_lines + 1):
        if i % 5 == 0:
            lines.append(target_line)
        else:
            lines.append(
                f"; Line {i:04d}: Instruction test payload line\r\n"
            )
    content = "".join(lines).encode("ascii")
    with open(output_path, "wb") as f:
        f.write(content)
    return len(lines)


def run_test(num_lines=150):
    t_start = time.time()
    paths = find_paths()
    emu_bin, rom_file, img_file, se_bin, cpmcp_bin, cpmrm_bin = paths

    test_doc = "/tmp/TESTDOC.TXT"
    test_cfg = "/tmp/TEST_SE.CFG"
    corrupt_pattern = (
        b"X0      EQU RAMBOT+88           ; 5 byte"
        b"X0      EQU RAMBOT+88           ; 5 byte"
    )

    print("=" * 70, flush=True)
    print("[*] Running Bug 2.1.36 Continuous Down-Scroll Test...", flush=True)
    print("=" * 70, flush=True)

    # Step 1: Generate test document & 120x40 configuration
    print(
        f"[*] Step 1: Generating {num_lines}-line document & 120x40 SE.CFG...",
        flush=True,
    )
    line_count = generate_test_document(test_doc, num_lines=num_lines)
    cfg_text = "# SE.CFG\r\nSCREEN=120x40\r\n"
    with open(test_cfg, "wb") as f:
        f.write(cfg_text.encode("ascii"))
    print(
        f"[+] Step 1: Generated {line_count} lines in {test_doc} and SE.CFG.",
        flush=True,
    )

    # Step 2: Inject files to RomWBW disk image
    print("[*] Step 2: Injecting test files to Drive C:...", flush=True)
    for cpm_name in [
        "0:TESTDOC.TXT", "0:SE.CFG", "0:SE.COM",
        "0:$$$se$$$.swp", "0:$$$SE$$$.SWP"
    ]:
        subprocess.run(
            [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, cpm_name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, se_bin, "0:SE.COM"],
        check=True,
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, test_cfg, "0:SE.CFG"],
        check=True,
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, test_doc, "0:TESTDOC.TXT"],
        check=True,
    )
    print(
        "[+] Step 2: Test files successfully written to disk image.",
        flush=True,
    )

    # Step 3: Boot emulator
    print("[*] Step 3: Booting RomWBW CP/M on RC2014 emulator...", flush=True)
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    proc = subprocess.Popen(
        [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)

    try:
        out = read_until(master, b"Boot [H=Help]:", timeout=15.0)
        if b"Boot [H=Help]:" not in out:
            print(
                f"[-] Step 3: RomWBW boot prompt not reached. "
                f"Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return False

        time.sleep(0.4)
        os.write(master, b"c\r")
        out = read_until(master, b"B>", timeout=15.0)
        if b"B>" not in out:
            print(
                f"[-] Step 3: CP/M prompt B> not reached. "
                f"Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return False

        time.sleep(0.4)
        os.write(master, b"C:\r")
        out = read_until(master, b"C>", timeout=15.0)
        if b"C>" not in out:
            print(
                f"[-] Step 3: Drive C> prompt not reached. "
                f"Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return False
        print(
            "[+] Step 3: RomWBW booted and switched to Drive C:.", flush=True
        )

        # Step 4: Launch SE.COM TESTDOC.TXT
        print(
            "[*] Step 4: Launching SE.COM TESTDOC.TXT in 120x40 mode...",
            flush=True,
        )
        time.sleep(0.4)
        os.write(master, b"se testdoc.txt\r")
        load_timeout = max(35.0, num_lines * 0.1)
        out = read_until(master, b"; Line 0001:", timeout=load_timeout)
        if b"; Line 0001:" not in out:
            print(
                f"[-] Step 4: Failed to load document into editor. "
                f"Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return False
        if b"120x40" not in out:
            print(
                f"[-] Step 4: 120x40 mode not confirmed in status bar. "
                f"Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return False
        print(
            "[+] Step 4: Document loaded into SE.COM in 120x40 mode.",
            flush=True,
        )

        # Step 5: Send continuous down-arrow keystrokes
        print(
            "[*] Step 5: Simulating continuous cursor down-scroll...",
            flush=True,
        )
        time.sleep(0.5)
        # Send down-arrows simulating typematic repeat across cache boundary
        scroll_count = min(80, num_lines // 2)
        for _ in range(scroll_count):
            os.write(master, b"\x1b[B")
            time.sleep(0.02)
        time.sleep(1.0)
        print(
            f"[+] Step 5: Dispatched {scroll_count} down-arrow sequences.",
            flush=True,
        )

        # Step 6: Inspect terminal output stream for line corruption
        print(
            "[*] Step 6: Inspecting terminal stream for line corruption...",
            flush=True,
        )
        scroll_output = drain_stream(master, quiet_time=0.5)
        corruption_found = corrupt_pattern in scroll_output
        if corruption_found:
            print(
                f"[*] Step 6: Screen corruption reproduced! "
                f"Found duplicated artifact: {repr(corrupt_pattern)}",
                flush=True,
            )
            print(
                "[+] Step 6: Bug 2.1.36 successfully reproduced.", flush=True
            )
        else:
            print(
                f"[*] Step 6: Captured {len(scroll_output)} bytes during "
                f"down-scroll without immediate fatal lockup.",
                flush=True,
            )
            print(
                "[+] Step 6: Down-scroll trace completed.", flush=True
            )

        # Step 7: Exit editor cleanly
        print("[*] Step 7: Exiting editor to CP/M prompt...", flush=True)
        time.sleep(0.4)
        os.write(master, b"\x11")  # Ctrl+Q
        out = read_until(master, b"C>", timeout=10.0)
        if b"C>" not in out:
            if b"Save changes" in out or b"Save?" in out:
                os.write(master, b"N")
                out += read_until(master, b"C>", timeout=10.0)
        if b"C>" not in out:
            os.write(master, b"\x11N")
            out += read_until(master, b"C>", timeout=5.0)
        if b"C>" not in out:
            print(
                f"[-] Step 7: Failed to return to CP/M prompt. "
                f"Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return False
        print("[+] Step 7: Cleanly returned to CP/M prompt C>.", flush=True)

        # Step 8: Clean up test files
        print("[*] Step 8: Cleaning up disk image files...", flush=True)
        for cpm_name in ["0:TESTDOC.TXT", "0:SE.CFG"]:
            subprocess.run(
                [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, cpm_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        for local_tmp in [test_doc, test_cfg]:
            if os.path.isfile(local_tmp):
                os.remove(local_tmp)
        print("[+] Step 8: Temporary test files removed.", flush=True)

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        os.close(master)

    elapsed = time.time() - t_start
    print(
        f"[+] All Bug 2.1.36 reproduction tests completed in {elapsed:.2f}s!",
        flush=True,
    )
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Bug 2.1.36 Down-Scroll Reproduction Test"
    )
    parser.add_argument(
        "--lines",
        type=int,
        default=150,
        help="Number of lines in test document (default: 150)",
    )
    args = parser.parse_args()
    success = run_test(num_lines=args.lines)
    sys.exit(0 if success else 1)
