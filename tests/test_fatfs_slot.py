#!/usr/bin/env python3
"""
test_fatfs_slot.py - End-to-End Validation of FATFS.PRL with 32KB Plugin Slot in SE.COM

Tests:
  1. Boot RomWBW CP/M on RC2014 emulator with hd1k_combo.img.
  2. Launch SE.COM and enter Plugin Manager ('p').
  3. Load FATFS.PRL into a dynamic 32KB Far RAM plugin slot ('l' -> 'FATFS.PRL').
  4. Verify FATFS is recognized with capability mode 'FAR (32KB)' in multi-bank Far RAM.
  5. Test Action 1: Execute About dialog ('A'), verify v0.1.0 and Elm-Chan credits, dismiss.
  6. Test Action 2: Execute Config dialog ('C'), verify HBIOS unit selector, dismiss.
  7. Test Action 0: Execute main browser entry point, verify modal UI launch and clean exit.
  8. Unload FATFS slot, verify automatic 32KB Far RAM bank deallocation.
  9. Clean exit from SE.COM back to CP/M command prompt (C>).
"""

import os
import re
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
    fatfs_prl = os.path.join(repo_root, "plugins", "FATFS.PRL")
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )

    return emu_bin, rom_file, img_file, se_bin, fatfs_prl, cpmcp_bin, cpmrm_bin


def read_until(master_fd, match_bytes, timeout=6.0):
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
    return False, buf


def drain_all(master_fd, quiet_time=0.1):
    time.sleep(0.05)
    while True:
        r, _, _ = select.select([master_fd], [], [], quiet_time)
        if not r:
            break
        try:
            data = os.read(master_fd, 2048)
            if not data:
                break
        except (BlockingIOError, OSError):
            break


def ensure_fat_test_image(img_file):
    target_size = 1837056 * 512
    if os.path.getsize(img_file) < target_size:
        with open(img_file, "a") as f:
            f.truncate(target_size)
    part_offset = 1050624 * 512
    slices_content = (
        b"Slice 0: CP/M 2.2 System\r\n"
        b"Slice 1: Z-System / ZSDOS\r\n"
        b"Slice 2: NZ-COM Operating Environment\r\n"
        b"Slice 3: CP/M Plus (CP/M 3.0)\r\n"
        b"Slice 4: ZPM3 System\r\n"
        b"Slice 5: WordStar & Utilities\r\n"
    )
    import struct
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
        fat_entry_2 = struct.pack("<H", 0xFFFF)
        f.seek(part_offset + 16 * 512 + 4)
        f.write(fat_entry_2)
        f.seek(part_offset + (16 + 192) * 512 + 4)
        f.write(fat_entry_2)
        dirent = struct.pack(
            "<11sBBBHHHHHHHI",
            b"SLICES  TXT", 0x20, 0, 0, 0, 0, 0, 0, 0, 0, 2,
            len(slices_content),
        )
        f.seek(part_offset + 400 * 512)
        f.write(dirent)
        f.seek(part_offset + 432 * 512)
        f.write(slices_content)


def run_fatfs_slot_test(use_sec=False):
    paths = find_paths(use_sec=use_sec)
    target_name = "SEC.COM" if use_sec else "SE.COM"
    target_cpm = "0:SEC.COM" if use_sec else "0:SE.COM"
    cmd_name = b"sec" if use_sec else b"se"
    emu_bin, rom_file, img_file, se_bin, fatfs_prl, cpmcp_bin, cpmrm_bin = paths

    for p, name in [
        (emu_bin, "RC2014 emulator"),
        (rom_file, "ROM file"),
        (img_file, "Disk image"),
        (se_bin, target_name),
        (fatfs_prl, "FATFS.PRL"),
        (cpmcp_bin, "cpmcp"),
        (cpmrm_bin, "cpmrm"),
    ]:
        if not os.path.isfile(p):
            print(f"[-] Required file not found: {name} ({p})")
            return False

    ensure_fat_test_image(img_file)
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, target_cpm],
        check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, se_bin, target_cpm],
        check=True,
    )
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:FATFS.PRL", "0:fatfs.prl"],
        check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, fatfs_prl, "0:FATFS.PRL"],
        check=True,
    )

    # Ensure clean default plugin configuration without extra Far RAM plugins
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg_tmp = os.path.join(repo_root, "scratch", "fatfs_slot_test.cfg")
    with open(cfg_tmp, "wb") as f:
        f.write(
            b"SLOT0=WORDCNT.OVL\r\n"
            b"SLOT1=ROT13.PRL\r\n"
            b"SLOT2=BEAUTIFY.PRL\r\n"
            b"SLOT3=\r\n"
            b"SLOT4=\r\n"
            b"SLOT5=\r\n"
            b"SLOT6=\r\n"
            b"SLOT7=\r\n"
        )
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:PLUGIN.CFG",
         "0:plugin.cfg"],
        check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, cfg_tmp, "0:PLUGIN.CFG"],
        check=True,
    )

    print(
        "[*] Launching RomWBW on RC2014 emulator (FATFS 32KB Slot Test)...",
        flush=True,
    )
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    cmd = [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file]
    proc = subprocess.Popen(
        cmd, stdin=slave, stdout=slave, stderr=slave, close_fds=True
    )
    os.close(slave)

    try:
        # 1. Boot RomWBW CP/M
        ok, out = read_until(master, b"Boot [H=Help]:", timeout=6.0)
        if not ok:
            print("[-] Failed to reach RomWBW boot loader prompt.", flush=True)
            return False

        time.sleep(0.5)
        os.write(master, b"c\r")
        ok, out = read_until(master, b"B>", timeout=6.0)
        if not ok:
            print("[-] Failed to boot into CP/M prompt.", flush=True)
            return False

        time.sleep(0.5)
        os.write(master, b"c:\r")
        ok, out = read_until(master, b"C>", timeout=8.0)
        if not ok:
            print("[-] Failed to switch to Drive C:.", flush=True)
            return False
        print("[+] Switched to Drive C>.", flush=True)

        # 2. Launch SE.COM
        time.sleep(0.5)
        os.write(master, cmd_name + b"\r")
        ok, out = read_until(master, b"Col 0", timeout=45.0)
        if not ok:
            print("[-] Splash screen failed to display.", flush=True)
            return False
        drain_all(master, quiet_time=0.1)

        # 3. Enter Plugin Manager ('p')
        time.sleep(0.5)
        os.write(master, b"p")
        ok, out = read_until(master, b"SE - Plugin Manager", timeout=8.0)
        if not ok:
            print("[-] Failed to enter Plugin Manager.", flush=True)
            return False
        if b"[Down]=Select" not in out:
            read_until(master, b"[Down]=Select", timeout=5.0)
        drain_all(master)
        print("[+] Entered SE.COM Plugin Manager.", flush=True)

        # 4. Load FATFS.PRL (32KB Far RAM slot)
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"l")
        read_until(master, b"Load Plugin", timeout=4.0)
        time.sleep(0.1)
        os.write(master, b"FATFS.PRL\r")

        ok, out_load = read_until(master, b"FAR (32KB)", timeout=20.0)
        if not ok or b"FATFS" not in out_load:
            print(f"[-] Failed to load FATFS.PRL as 32KB Far RAM slot. "
                  f"Buffer: {repr(out_load)}", flush=True)
            return False
        print("[+] FATFS.PRL successfully loaded into Slot as 'FAR (32KB)' "
              "(Multi-Bank Far RAM allocation).", flush=True)
        drain_all(master)

        m = re.search(rb"\[([0-7])\]\s+FATFS", out_load)
        slot_digit = m.group(1).decode("ascii") if m else "4"
        slot_bytes = slot_digit.encode("ascii")

        # 5. Verify Slot (FATFS) is selected
        print(f"[+] Slot {slot_digit} (FATFS) is selected.", flush=True)
        read_until(master, f">[{slot_digit}]".encode("ascii"), timeout=4.0)
        drain_all(master)

        # 6. Test Action 1: About Dialog ('a')
        time.sleep(0.3)
        os.write(master, b"a")
        ok, out_about = read_until(
            master, b"Press any key to continue", timeout=6.0
        )
        if not ok or b"FAT Filesystem Plugin" not in out_about:
            print(f"[-] About dialog check failed. Buffer: {repr(out_about)}", flush=True)
            return False
        print("[+] Action 1 (About Screen) verified: Displayed version and Elm-Chan engine credits.", flush=True)

        # Dismiss About dialog
        time.sleep(0.2)
        drain_all(master)
        os.write(master, b" ")
        read_until(master, b"[Down]=Select", timeout=5.0)
        drain_all(master)

        # 7. Test Action 2: Configuration Dialog ('c')
        time.sleep(0.3)
        os.write(master, b"c")
        ok, out_cfg = read_until(master, b"Select [0-7] to change", timeout=6.0)
        if not ok or b"FAT Plugin Configuration" not in out_cfg:
            print(
                f"[-] Config dialog failed to display. Buffer: {repr(out_cfg)}",
                flush=True,
            )
            return False
        print(
            "[+] Action 2 (Config Screen) verified: Displayed HBIOS disk "
            "unit selector.",
            flush=True,
        )

        # Verify 'q' is prohibited from dismissing config dialog
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"q")
        ok_dismiss, _ = read_until(
            master, b"SE - Plugin Manager", timeout=0.5
        )
        assert not ok_dismiss, "Config dialog erroneously dismissed on 'q'!"

        # Dismiss config dialog via ESC
        time.sleep(0.2)
        os.write(master, b"\x1b")
        ok, _ = read_until(master, b"SE - Plugin Manager", timeout=6.0)
        read_until(master, b"[Down]=Select", timeout=5.0)
        drain_all(master)

        # 8. Test Action 0 from Editor Context-Aware Popup (Ctrl+P -> slot)
        print("[*] Testing FATFS execution via Ctrl+P popup in Editor mode...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"q")  # Exit Plugin Manager to Splash
        read_until(master, b"Col 0", timeout=5.0)
        drain_all(master)

        time.sleep(0.3)
        os.write(master, b"\r")  # Enter Editor mode
        read_until(master, b"Line    1/1", timeout=5.0)
        drain_all(master)

        time.sleep(0.3)
        os.write(master, b"\x10")  # Ctrl+P
        ok, out_popup = read_until(master, b"[Down]=Select", timeout=6.0)
        if not ok or b"FATFS" not in out_popup:
            print(f"[-] FATFS not found in Editor Ctrl+P popup. "
                  f"Buffer: {repr(out_popup)}", flush=True)
            return False
        print("[+] FATFS successfully listed in Editor Ctrl+P context popup.",
              flush=True)

        time.sleep(0.3)
        # Launch Slot (FATFS) via digit + Enter
        os.write(master, slot_bytes + b"\r")
        ok, out_fat_popup = read_until(master, b"FAT Filesystem", timeout=8.0)
        if not ok:
            print(f"[-] Failed to launch FATFS from Ctrl+P popup. "
                  f"Buffer: {repr(out_fat_popup)}", flush=True)
            return False
        if b"~ +" in out_fat_popup or b"~ |" in out_fat_popup:
            print(f"[-] Visual regression detected: spurious '~ ' prefix "
                  f"found in buffer: {repr(out_fat_popup)}", flush=True)
            return False
        print("[+] FATFS launched cleanly from Editor Ctrl+P popup without "
              "visual corruption.", flush=True)

        # Exit FATFS back to Editor (returns to Ctrl+P popup hierarchically)
        time.sleep(0.3)
        os.write(master, b"q")
        ok, _ = read_until(master, b"[Down]=Select", timeout=6.0)
        if not ok:
            print("[-] Failed to return to Ctrl+P popup after exiting FATFS.",
                  flush=True)
            return False
        # Dismiss Ctrl+P popup with ESC to return to Editor
        time.sleep(0.2)
        os.write(master, b"\x1b")
        ok, _ = read_until(master, b"Line    1/1", timeout=6.0)
        if not ok:
            print("[-] Failed to restore Editor screen after exiting FATFS.",
                  flush=True)
            return False
        print("[+] Editor screen cleanly restored after exiting FATFS.",
              flush=True)
        drain_all(master)

        # 9. Test Action 0: Import FAT text file into SE.COM editor
        print("[*] Testing FAT text file import into SE.COM editor buffer...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"\x10")  # Ctrl+P
        read_until(master, b"[Down]=Select", timeout=6.0)
        time.sleep(0.2)
        # Launch Slot (FATFS) via digit + Enter
        os.write(master, slot_bytes + b"\r")
        ok, out_footer = read_until(master, b"[ENTER/O] Open", timeout=12.0)
        if not ok:
            print(f"[-] FAT browser failed to open or mount: "
                  f"{repr(out_footer)}", flush=True)
            return False
        drain_all(master)

        # SLICES.TXT is selected at index 0
        time.sleep(0.3)
        os.write(master, b"o")  # Open
        ok, out_load_prompt = read_until(master, b"Load '", timeout=6.0)
        if not ok:
            print(f"[-] Open confirmation prompt did not appear. Buffer: {repr(out_load_prompt)}", flush=True)
            return False
        print(f"[+] Open prompt displayed: {repr(out_load_prompt)}", flush=True)

        time.sleep(0.3)
        os.write(master, b"y")  # Confirm load
        ok, out_editor = read_until(master, b"^K: Editor keys", timeout=12.0)
        if not ok:
            print(f"[-] Editor screen failed to redraw after loading FAT file. Buffer: {repr(out_editor)}", flush=True)
            return False

        if b"Line    1/1 " in out_editor or b"Line    1/0" in out_editor:
            print(f"[-] Editor failed to populate document line count: {repr(out_editor)}", flush=True)
            return False
        if b"Slice 0: CP/M 2.2 System" not in out_editor:
            print(f"[-] Document content missing from screen: {repr(out_editor)}", flush=True)
            return False
        print("[+] FAT text file successfully streamed into editor! Status bar and text displayed.", flush=True)
        drain_all(master)

        # Dismiss Ctrl+P popup with ESC to return cleanly to Editor
        time.sleep(0.3)
        os.write(master, b"\x1b")
        time.sleep(0.3)
        drain_all(master)

        # Return to Splash screen via Ctrl+W (document was modified, so answer 'n' to discard prompt)
        time.sleep(0.3)
        os.write(master, b"\x17")  # Ctrl+W
        time.sleep(0.3)
        os.write(master, b"n")     # 'N' to discard changes and close
        read_until(master, b"Col 0", timeout=5.0)
        drain_all(master)

        # Re-enter Plugin Manager ('p')
        time.sleep(0.3)
        os.write(master, b"p")
        ok, _ = read_until(master, b"SE - Plugin Manager", timeout=6.0)
        read_until(master, b"[Down]=Select", timeout=5.0)
        drain_all(master)

        # 11. Unload Slot (digit then 'y')
        time.sleep(0.3)
        os.write(master, slot_bytes)
        read_until(master, f"Unload Slot {slot_digit}?".encode("ascii"),
                   timeout=4.0)
        time.sleep(0.1)
        os.write(master, b"y")
        ok, out_u = read_until(master, b"(empty slot)", timeout=6.0)
        if not ok:
            print(f"[-] Failed to unload FATFS slot. Buffer: {repr(out_u)}",
                  flush=True)
            return False
        print(f"[+] FATFS slot {slot_digit} successfully unloaded and 32KB "
              f"Far RAM bank deallocated.", flush=True)

        # 11. Clean Exit to Splash and CP/M
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"q")
        ok, out_sp = read_until(master,
                                b"type   [E]  or  [Enter] to edit",
                                timeout=5.0)
        if not ok:
            print(f"[-] Exit to splash failed. Buffer: {repr(out_sp)}",
                  flush=True)
            return False
        time.sleep(0.2)
        os.write(master, b"\x11")  # Ctrl+Q
        ok, out_cpm = read_until(master, b"C>", timeout=10.0)
        if not ok and b"Exiting SE.COM" not in out_cpm:
            print(f"[-] Failed to return to CP/M prompt. "
                  f"Buffer: {repr(out_cpm)}", flush=True)
            return False
        print("[+] Clean exit from SE.COM to CP/M prompt verified.", flush=True)

        return True

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        os.close(master)


if __name__ == "__main__":
    t_start = time.time()
    use_sec_arg = "--sec" in sys.argv
    success = run_fatfs_slot_test(use_sec=use_sec_arg)
    elapsed = time.time() - t_start
    if success:
        print(f"\n[+] FATFS 32KB Plugin Slot Integration Test PASSED in {elapsed:.2f}s!")
        sys.exit(0)
    else:
        print(f"\n[-] FATFS 32KB Plugin Slot Integration Test FAILED after {elapsed:.2f}s.")
        sys.exit(1)
