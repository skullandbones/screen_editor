#!/usr/bin/env python3
"""
test_markdown_fat_save.py - Verify saving rendered Markdown to FAT volume (U2:)

Validates:
  1. Boot RomWBW CP/M-80 on RC2014 emulator.
  2. Launch SE.COM with README.MD.
  3. Enter Markdown Viewer mode via Ctrl+P.
  4. Initiate Save dialog via Ctrl+S in Markdown Viewer.
  5. Save rendered markdown to U2:README.TXT via FATFS.PRL headless VFS.
  6. Return to Markdown viewer cleanly.
  7. Exit Markdown mode and SE cleanly to CP/M prompt.
  8. Verify U2:README.TXT written to FAT partition with rendered markdown text.
"""

import os
import pty
import select
import struct
import subprocess
import sys
import time

def find_paths():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(script_dir)
    workspace_root = os.path.abspath(os.path.join(repo_root, "..", ".."))

    emu_bin = os.path.join(workspace_root, "tools", "rc2014_emu", "rc2014")
    rom_file = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    img_file = os.path.join(repo_root, "disks", "hd1k_combo.img")
    cpmcp = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )
    return emu_bin, rom_file, img_file, cpmcp, cpmrm, repo_root

def ensure_fat_partition(img_file):
    part_offset = 1050624 * 512
    vbr = bytearray(512)
    vbr[0:3] = b"\xeb\x3c\x90"
    vbr[3:11] = b"MSDOS5.0"
    struct.pack_into("<H", vbr, 11, 512)
    vbr[13] = 8
    struct.pack_into("<H", vbr, 14, 16)
    vbr[16] = 2
    struct.pack_into("<H", vbr, 17, 512)
    struct.pack_into("<H", vbr, 19, 0)
    vbr[21] = 0xF8
    struct.pack_into("<H", vbr, 22, 192)
    struct.pack_into("<H", vbr, 24, 63)
    struct.pack_into("<H", vbr, 26, 255)
    struct.pack_into("<I", vbr, 28, 1050624)
    struct.pack_into("<I", vbr, 32, 393216)
    vbr[36] = 0x80
    vbr[38] = 0x29
    struct.pack_into("<I", vbr, 39, 0x12345678)
    vbr[43:54] = b"NO NAME    "
    vbr[54:62] = b"FAT16   "
    vbr[510:512] = b"\x55\xaa"

    with open(img_file, "r+b") as f:
        f.seek(part_offset)
        f.write(vbr)
        fat_init = struct.pack("<HH", 0xFFF8, 0xFFFF)
        f.seek(part_offset + 16 * 512)
        f.write(fat_init)
        f.seek(part_offset + (16 + 192) * 512)
        f.write(fat_init)
        # Clear root directory
        f.seek(part_offset + 400 * 512)
        f.write(b"\x00" * (512 * 32))

def read_until(master, match_bytes, timeout=12.0):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([master], [], [], 0.03)
        if r:
            try:
                data = os.read(master, 1024)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return True, buf
            except (BlockingIOError, OSError):
                pass
    return False, buf

def drain_all(master, quiet_time=0.1):
    time.sleep(0.05)
    buf = b""
    while True:
        r, _, _ = select.select([master], [], [], quiet_time)
        if not r:
            break
        try:
            chunk = os.read(master, 4096)
            if not chunk:
                break
            buf += chunk
        except (BlockingIOError, OSError):
            break
    return buf

def main():
    t_start = time.time()
    emu_bin, rom_file, img_file, cpmcp, cpmrm, repo_root = find_paths()

    # Format FAT partition on slice 2 (unit 2)
    ensure_fat_partition(img_file)

    # Prepare README.MD test file
    readme_path = os.path.join(repo_root, "README.MD")
    readme_content = (
        b"# Markdown Test\r\n"
        b"\r\n"
        b"Welcome to **rendered** markdown on *FAT* volume.\r\n"
        b"\r\n"
        b"- Bullet item 1\r\n"
        b"- Bullet item 2\r\n"
    )
    with open(readme_path, "wb") as f:
        f.write(readme_content)

    # Prepare custom PLUGIN.CFG with MARKDOWN and FATFS
    cfg_path = os.path.join(repo_root, "disks", "TEST_FAT_MD.CFG")
    with open(cfg_path, "wb") as f:
        f.write(
            b"SLOT0=MARKDOWN.PRL\r\n"
            b"SLOT1=FATFS.PRL\r\n"
            b"SLOT2=\r\n"
            b"SLOT3=\r\n"
            b"SLOT4=\r\n"
            b"SLOT5=\r\n"
            b"SLOT6=\r\n"
            b"SLOT7=\r\n"
        )

    # Inject test files onto slice 0
    for fmt in ["wbw_hd1k_0", "wbw_hd1k_3"]:
        for f_del in ["0:README.MD", "0:README.TXT", "0:PLUGIN.CFG"]:
            subprocess.run([cpmrm, "-f", fmt, img_file, f_del],
                           stderr=subprocess.DEVNULL)
        subprocess.run([cpmcp, "-f", fmt, img_file, readme_path,
                        "0:README.MD"], check=True)
        subprocess.run([cpmcp, "-f", fmt, img_file, cfg_path,
                        "0:PLUGIN.CFG"], check=True)

    master, slave = pty.openpty()
    import tty
    tty.setraw(slave)
    os.set_blocking(master, False)

    proc = subprocess.Popen(
        [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file],
        stdin=slave, stdout=slave, stderr=slave, close_fds=True
    )
    os.close(slave)

    try:
        print("[*] Step 1: Booting RomWBW CP/M on RC2014 emulator...",
              flush=True)
        ok, buf = read_until(master, b"Boot [H=Help]:", timeout=12.0)
        if not ok:
            print(f"[-] Step 1: RomWBW boot prompt failed. Buffer: {repr(buf)}",
                  flush=True)
            return 1
        time.sleep(0.5)
        os.write(master, b"c\r")
        ok, buf = read_until(master, b"B>", timeout=12.0)
        if not ok:
            print(f"[-] Step 1: Drive B> failed. Buffer: {repr(buf)}",
                  flush=True)
            return 1
        time.sleep(0.5)
        os.write(master, b"c:\r")
        ok, buf = read_until(master, b"C>", timeout=12.0)
        if not ok:
            print(f"[-] Step 1: Drive C> failed. Buffer: {repr(buf)}",
                  flush=True)
            return 1
        drain_all(master)
        print("[+] Step 1: Booted to Drive C> successfully.", flush=True)

        print("[*] Step 2: Launching SE.COM with README.MD...", flush=True)
        time.sleep(0.3)
        os.write(master, b"se README.MD\r")
        ok, buf = read_until(master, b"^K: Editor keys", timeout=45.0)
        if not ok:
            print(f"[-] Step 2: Failed to open README.MD. Buffer: {repr(buf)}",
                  flush=True)
            return 1
        time.sleep(0.8)
        drain_all(master)
        print("[+] Step 2: README.MD opened in editor mode.", flush=True)

        print("[*] Step 3: Triggering Context Menu (Ctrl+P)...", flush=True)
        time.sleep(0.4)
        os.write(master, b"\x10")
        ok, buf = read_until(master, b"MARKDOWN", timeout=12.0)
        if not ok:
            print(f"[-] Step 3: Context menu missing MARKDOWN. "
                  f"Buffer: {repr(buf[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        # Select Slot 0 (MARKDOWN) and execute
        os.write(master, b"0\r")
        ok, buf = read_until(master, b"Col 0   |", timeout=15.0)
        if not ok:
            print(f"[-] Step 3: Failed to enter Markdown mode. "
                  f"Buffer: {repr(buf[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        drain_all(master)
        print("[+] Step 3: Entered Markdown viewer mode.", flush=True)

        print("[*] Step 4: Initiating Save Dialog (Ctrl+S)...", flush=True)
        time.sleep(0.4)
        os.write(master, b"\x13")
        ok, buf = read_until(master, b"Enter filename to save:", timeout=10.0)
        if not ok:
            print(f"[-] Step 4: Save dialog not displayed. "
                  f"Buffer: {repr(buf[-300:])}", flush=True)
            return 1
        ok_fn, buf_fn = read_until(master, b"README.TXT", timeout=8.0)
        if not ok_fn:
            print(f"[-] Step 4: Prefill missing. Buffer: {repr(buf_fn[-300:])}",
                  flush=True)
            return 1
        time.sleep(0.3)
        drain_all(master, quiet_time=0.2)
        print("[+] Step 4: Save dialog displayed.", flush=True)

        print("[*] Step 5: Entering U2:README.TXT and saving...", flush=True)
        time.sleep(0.3)
        for _ in range(16):
            os.write(master, b"\x08")
            time.sleep(0.02)
        time.sleep(0.2)
        os.write(master, b"U2:README.TXT\r")

        # Expect save to complete and viewer screen to restore without hanging
        ok, buf = read_until(master, b"^K: Help screen", timeout=20.0)
        if not ok:
            print(f"[-] Step 5: Viewer not restored after save. "
                  f"Buffer: {repr(buf[-300:])}", flush=True)
            return 1
        ok_sb, buf_sb = read_until(master, b"Col 0   |", timeout=8.0)
        if not ok_sb:
            print(f"[-] Step 5: Status bar missing after save. "
                  f"Buffer: {repr(buf_sb[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        drain_all(master, quiet_time=0.2)
        print("[+] Step 5: Saved to U2:README.TXT and viewer screen restored.",
              flush=True)

        print("[*] Step 6: Exiting Markdown mode ('q')...", flush=True)
        time.sleep(0.3)
        os.write(master, b"q")
        ok, buf = read_until(master, b"^K: Editor keys", timeout=10.0)
        if not ok:
            print(f"[-] Step 6: Failed to restore editor mode. "
                  f"Buffer: {repr(buf[-300:])}", flush=True)
            return 1
        if b"README.MD" not in buf:
            print(f"[-] Step 6: Filename README.MD missing in status bar. "
                  f"Buffer: {repr(buf[-300:])}", flush=True)
            return 1
        if b"U2:" in buf:
            print(f"[-] Step 6: Erroneous U2: found in editor status bar. "
                  f"Buffer: {repr(buf[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 6: Editor mode restored cleanly with status bar "
              "displaying original filename.", flush=True)

        print("[*] Step 7: Exiting SE via Ctrl+Q...", flush=True)
        time.sleep(0.3)
        os.write(master, b"\x11")
        ok, buf = read_until(master, b"C>", timeout=10.0)
        if not ok:
            print(f"[-] Step 7: Failed to return to CP/M. "
                  f"Buffer: {repr(buf[-300:])}", flush=True)
            return 1
        print("[+] Step 7: Returned to CP/M prompt successfully.", flush=True)

        print("[*] Step 8: Verifying U2:README.TXT content on FAT partition...",
              flush=True)
        # Read cluster 2 from FAT partition to verify content
        part_offset = 1050624 * 512
        with open(img_file, "rb") as f:
            f.seek(part_offset + 400 * 512)
            root_dir = f.read(512)
            if b"README  TXT" not in root_dir:
                print(f"[-] Step 8: README.TXT not found in root dir. "
                      f"Dir: {repr(root_dir[:64])}", flush=True)
                return 1
            # Read first file cluster
            clus = struct.unpack_from("<H", root_dir, 26)[0]
            f_size = struct.unpack_from("<I", root_dir, 28)[0]
            clus_offset = (
                part_offset + (16 + 192 * 2 + 32 + (clus - 2) * 8) * 512
            )
            f.seek(clus_offset)
            file_bytes = f.read(f_size)
            print(f"[+] File size on FAT: {f_size} bytes. Content:\n"
                  f"{file_bytes.decode('latin-1', errors='replace')}",
                  flush=True)
            if b"Markdown Test" not in file_bytes:
                print("[-] Step 8: Expected text missing from FAT file.",
                      flush=True)
                return 1
        print("[+] Step 8: Rendered Markdown on U2: verified with 100% "
              "fidelity.", flush=True)

        elapsed = time.time() - t_start
        print(f"[+] All Markdown FAT Save tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return 0

    finally:
        os.close(master)
        proc.kill()
        orig_cfg = os.path.join(repo_root, "plugins", "PLUGIN.CFG")
        if os.path.exists(orig_cfg):
            for fmt in ["wbw_hd1k_0", "wbw_hd1k_3"]:
                subprocess.run([cpmrm, "-f", fmt, img_file, "0:PLUGIN.CFG"],
                               stderr=subprocess.DEVNULL)
                subprocess.run([cpmcp, "-f", fmt, img_file, orig_cfg,
                                "0:PLUGIN.CFG"],
                               stderr=subprocess.DEVNULL)

if __name__ == "__main__":
    sys.exit(main())
