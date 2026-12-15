#!/usr/bin/env python3
"""
Automated Test for Bug 2.15:
Target Filename Missing from Open and Save Progress Pop-ups.

Verifies:
  1. File Load Progress Modal displays centered target filename:
     "|                 File: C:2.TXT                  |"
  2. File Save Progress Modal displays centered target filename:
     "|                 File: C:2.TXT                  |"
  3. Block Insert Progress Modal displays centered target filename:
     "|                File: C:INS1.TXT                |"
  4. Block Save Progress Modal displays centered target filename:
     "|               File: C:BLKSGL.TXT               |"
  5. User Area File Load Progress Modal displays centered user filename:
     "|              File: C1:U1FILE.TXT               |"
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
    se_bin = os.path.join(repo_root, "SEC.COM" if use_sec else "SE.COM")
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )

    return (
        repo_root, emu_bin, rom_file, img_file, se_bin, cpmcp_bin, cpmrm_bin
    )


def read_until(master_fd, match_bytes, timeout=8.0):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([master_fd], [], [], 0.03)
        if r:
            try:
                data = os.read(master_fd, 1024)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return True, buf
            except (BlockingIOError, OSError):
                pass
        time.sleep(0.01)
    return False, buf


def drain_all(master_fd, timeout=0.2):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([master_fd], [], [], 0.02)
        if r:
            try:
                data = os.read(master_fd, 1024)
                if not data:
                    break
                buf += data
            except (BlockingIOError, OSError):
                break
        else:
            break
    return buf


def setup_disk_files(repo_root, cpmcp_bin, cpmrm_bin, img_file):
    # Ensure 2.TXT exists on user 0
    two_path = os.path.join(repo_root, "examples", "2.TXT")
    if not os.path.isfile(two_path):
        with open(two_path, "w", encoding="ascii") as f:
            f.write("Line 1 of 2.TXT\r\nLine 2 of 2.TXT\r\n")
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, two_path, "0:2.TXT"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

    # Ensure INS1.TXT exists on user 0
    ins1_path = os.path.join(repo_root, "INS1.TXT")
    with open(ins1_path, "w", encoding="ascii") as f:
        f.write("INSERTED LINE 1\r\n")
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, ins1_path, "0:INS1.TXT"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

    # Ensure U1FILE.TXT exists on user 1
    u1_path = os.path.join(repo_root, "U1FILE.TXT")
    with open(u1_path, "w", encoding="ascii") as f:
        f.write("USER 1 LINE 1\r\nUSER 1 LINE 2\r\n")
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, u1_path, "1:U1FILE.TXT"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

    # Remove stale BLKSGL.TXT if present
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:BLKSGL.TXT"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def cleanup_disk_files(repo_root, cpmrm_bin, img_file):
    for f in ["INS1.TXT", "U1FILE.TXT", "BLKSGL.TXT"]:
        host_f = os.path.join(repo_root, f)
        if os.path.isfile(host_f):
            try:
                os.remove(host_f)
            except OSError:
                pass
        subprocess.run(
            [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{f}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "1:U1FILE.TXT"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def main(use_sec=False):
    paths = find_paths(use_sec=use_sec)
    (
        repo_root, emu_bin, rom_file, img_file, se_bin, cpmcp_bin, cpmrm_bin
    ) = paths
    target_name = "SEC.COM" if use_sec else "SE.COM"
    cmd_name = b"sec" if use_sec else b"se"

    for p, name in [
        (emu_bin, "RC2014 emulator"),
        (rom_file, "ROM file"),
        (img_file, "Disk image"),
        (se_bin, f"{target_name} binary"),
        (cpmcp_bin, "cpmcp binary"),
        (cpmrm_bin, "cpmrm binary"),
    ]:
        if not os.path.isfile(p):
            print(f"[-] Error: {name} not found at {p}")
            sys.exit(1)

    print("=" * 65)
    print("  Bug 2.15: Target Filename in Progress Pop-up Regression Test   ")
    print("=" * 65)

    setup_disk_files(repo_root, cpmcp_bin, cpmrm_bin, img_file)

    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    cmd = [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file]
    proc = subprocess.Popen(
        cmd, stdin=slave, stdout=slave, stderr=slave, close_fds=True
    )
    os.close(slave)

    try:
        # Boot RomWBW
        ok, _ = read_until(master, b"Boot [H=Help]:", timeout=8.0)
        if not ok:
            print("[-] RomWBW boot prompt not seen")
            return 1
        time.sleep(0.5)
        os.write(master, b"c\r")
        read_until(master, b"B>", timeout=6.0)
        time.sleep(0.5)
        os.write(master, b"c:\r")
        read_until(master, b"C>", timeout=8.0)
        time.sleep(0.5)

        # ---------------------------------------------------------------------
        # Subtest 1: Open File Load Progress Modal
        # ---------------------------------------------------------------------
        print("[*] Subtest 1: Testing File Load Progress Modal with 2.TXT...")
        os.write(master, cmd_name + b" 2.TXT\r")
        ok, load_out = read_until(master, b"Line    1/2", timeout=45.0)
        load_out += drain_all(master)
        if not ok:
            print(f"[-] Failed to load 2.TXT into editor: {repr(load_out)}")
            return 1

        exp_load_line = b"|                 File: C:2.TXT                  |"
        if b"Opening File" not in load_out and b"Loading File" not in load_out:
            print("[-] 'Opening File' title missing from load progress modal.")
            return 1
        if exp_load_line not in load_out:
            print(f"[-] Expected line '{exp_load_line.decode()}' not found.")
            print(f"    Buffer snippet: {repr(load_out[:500])}")
            return 1
        print(f"[+] Subtest 1 PASSED: Found '{exp_load_line.decode()}'.")

        # ---------------------------------------------------------------------
        # Subtest 2: File Save Progress Modal
        # ---------------------------------------------------------------------
        print("[*] Subtest 2: Testing File Save Progress Modal...")
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"\x13")  # Ctrl+S
        ok, out = read_until(master, b"Enter filename to save:", timeout=6.0)
        if not ok:
            print("[-] Failed to open Save dialog with Ctrl+S.")
            return 1
        time.sleep(0.2)
        drain_all(master)

        os.write(master, b"\r")  # Accept pre-filled 2.TXT
        # If 2.TXT already exists, SE prompts: File already exists. Overwrite?
        ok_ow, ow_out = read_until(master, b"Overwrite?", timeout=6.0)
        if ok_ow:
            time.sleep(0.2)
            os.write(master, b"y")  # Confirm overwrite
        ok, save_out = read_until(master, b"Line    1/2", timeout=20.0)
        save_out = ow_out + save_out + drain_all(master)
        if not ok:
            print(f"[-] Failed to complete file save: {repr(save_out)}")
            return 1

        exp_save_line = b"|                 File: C:2.TXT                  |"
        if b"Saving File" not in save_out:
            print("[-] 'Saving File' title missing from save progress modal.")
            return 1
        if exp_save_line not in save_out:
            print(f"[-] Expected line '{exp_save_line.decode()}' not found.")
            print(f"    Buffer snippet: {repr(save_out[:500])}")
            return 1
        print(f"[+] Subtest 2 PASSED: Found '{exp_save_line.decode()}'.")

        # ---------------------------------------------------------------------
        # Subtest 3: Block Insert Progress Modal
        # ---------------------------------------------------------------------
        print("[*] Subtest 3: Testing Block Insert Progress Modal...")
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"\x02")  # Ctrl+B (Start block)
        time.sleep(0.2)
        drain_all(master)

        os.write(master, b"\x0f")  # Ctrl+O (Block Insert)
        ok, out = read_until(master, b"Enter filename to insert:", timeout=6.0)
        if not ok:
            print("[-] Failed to open Block Insert prompt.")
            return 1
        time.sleep(0.2)
        drain_all(master)

        os.write(master, b"INS1.TXT\r")
        ok, ins_out = read_until(
            master, b"Please wait for completion", timeout=15.0
        )
        ins_out += drain_all(master)
        if not ok:
            print(f"[-] Block Insert modal failed to appear: {repr(ins_out)}")
            return 1

        exp_ins_line = b"|                File: C:INS1.TXT                |"
        if b"Inserting File" not in ins_out and b"Loading File" not in ins_out:
            print(
                "[-] 'Inserting File' title missing from insert modal."
            )
            print(f"    ins_out ({len(ins_out)} bytes): {repr(ins_out)}")
            return 1
        if exp_ins_line not in ins_out:
            print(f"[-] Expected line '{exp_ins_line.decode()}' not found.")
            print(f"    Buffer snippet: {repr(ins_out)}")
            return 1
        print(f"[+] Subtest 3 PASSED: Found '{exp_ins_line.decode()}'.")

        # Wait for insert to complete and return to editor
        read_until(master, b"INSERTED LINE 1", timeout=15.0)

        # ---------------------------------------------------------------------
        # Subtest 4: Block Save Progress Modal
        # ---------------------------------------------------------------------
        print("[*] Subtest 4: Testing Block Save Progress Modal...")
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"\x13")  # Ctrl+S with active block -> Block Save
        ok, out = read_until(master, b"Enter filename to save:", timeout=6.0)
        if not ok:
            print("[-] Failed to open Block Save prompt.")
            return 1
        time.sleep(0.2)
        drain_all(master)

        os.write(master, b"BLKSGL.TXT\r")
        ok, bsave_out = read_until(
            master, b"Please wait for completion", timeout=15.0
        )
        bsave_out += drain_all(master)
        if not ok:
            print(f"[-] Block Save modal failed to appear: {repr(bsave_out)}")
            return 1

        exp_bsave_line = b"|               File: C:BLKSGL.TXT               |"
        if b"Saving File" not in bsave_out:
            print("[-] 'Saving File' title missing from block save modal.")
            return 1
        if exp_bsave_line not in bsave_out:
            print(f"[-] Expected line '{exp_bsave_line.decode()}' not found.")
            print(f"    Buffer snippet: {repr(bsave_out)}")
            return 1
        print(f"[+] Subtest 4 PASSED: Found '{exp_bsave_line.decode()}'.")

        # Wait for save to complete and editor to return to main loop
        ok_ret, ret_out = read_until(master, b"INSERTED LINE 1", timeout=15.0)
        time.sleep(0.5)
        drain_all(master)

        # ---------------------------------------------------------------------
        # Subtest 5: User Area File Load Progress Modal
        # ---------------------------------------------------------------------
        print("[*] Subtest 5: Testing User Area File Load Progress Modal...")
        # Exit to CP/M
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"\x11")  # Ctrl+Q
        ok_sc, sc_buf = read_until(master, b"Save changes?", timeout=8.0)
        if ok_sc:
            time.sleep(0.3)
            os.write(master, b"n")  # Don't save
        else:
            print(
                f"[-] 'Save changes?' prompt not seen. Buffer: {repr(sc_buf)}"
            )
        ok_cpm, cpm_buf = read_until(master, b"C>", timeout=8.0)
        if not ok_cpm:
            print(
                f"[-] Failed to exit to CP/M prompt before Subtest 5. "
                f"Buffer: {repr(cpm_buf)}"
            )
            return 1
        time.sleep(0.5)
        drain_all(master)

        # Launch editor binary with User 1 file: <cmd> 1C:U1FILE.TXT
        os.write(master, cmd_name + b" 1C:U1FILE.TXT\r")
        ok, u1_out = read_until(
            master, b"Please wait for completion", timeout=45.0
        )
        u1_out += drain_all(master)
        if not ok:
            print(f"[-] Failed to load 1C:U1FILE.TXT: {repr(u1_out)}")
            return 1

        exp_u1_line = b"|              File: C1:U1FILE.TXT               |"
        if b"Opening File" not in u1_out and b"Loading File" not in u1_out:
            print("[-] 'Opening File' title missing from user area modal.")
            return 1
        if exp_u1_line not in u1_out:
            print(f"[-] Expected line '{exp_u1_line.decode()}' not found.")
            print(f"    Buffer snippet: {repr(u1_out)}")
            return 1
        print(f"[+] Subtest 5 PASSED: Found '{exp_u1_line.decode()}'.")

        read_until(master, b"Line    1/2", timeout=30.0)

        # Exit to CP/M
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"\x11")  # Ctrl+Q
        ok_sc, _ = read_until(master, b"Save changes?", timeout=3.0)
        if ok_sc:
            time.sleep(0.2)
            os.write(master, b"n")
        read_until(master, b"C>", timeout=6.0)

        print("\n" + "=" * 65)
        print("  [SUCCESS] All 5 Progress Modal Filename Subtests PASSED!")
        print("=" * 65)
        return 0

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except Exception:
            proc.kill()
        cleanup_disk_files(repo_root, cpmrm_bin, img_file)


if __name__ == "__main__":
    use_sec_arg = "--sec" in sys.argv
    sys.exit(main(use_sec=use_sec_arg))
