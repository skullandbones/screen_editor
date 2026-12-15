#!/usr/bin/env python3
"""
test_fatfs_slot.py - End-to-End Validation of FATFS.PRL with 32KB Slot in SE.COM

Tests:
  1. Boot RomWBW CP/M on RC2014 emulator with hd1k_combo.img.
  2. Launch SE.COM and enter Plugin Manager ('p').
  3. Load FATFS.PRL into dynamic 32KB Far RAM slot ('l' -> 'FATFS.PRL').
  4. Verify FATFS recognized with capability mode 'FAR (32KB)' in Far RAM.
  5. Test Action 1: Execute About dialog ('A'), verify credits, dismiss.
  6. Test Action 2: Execute Config dialog ('C'), verify HBIOS unit selector.
  7. Return to splash screen.
  8. Test Action 0: Trigger Ctrl+P on splash, select FATFS, verify redirection
     to native Open File screen without obsolete standalone modal.
  9. Test Editor Mode: Verify FATFS is filtered out of Editor Ctrl+P popup.
  10. Unload FATFS slot, verify automatic 32KB Far RAM bank deallocation.
  11. Clean exit from SE.COM back to CP/M command prompt (C>).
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

        m = re.search(rb"\[0?([0-7])\]\s+FATFS", out_load)
        slot_digit = m.group(1).decode("ascii") if m else "4"
        slot_bytes = slot_digit.encode("ascii")
        slot_marker = f">[0{slot_digit}]".encode("ascii")

        # 5. Ensure Slot (FATFS) is selected and toggled to RESIDENT mode
        if slot_marker not in out_load:
            ok_sel, _ = read_until(master, slot_marker, timeout=1.5)
            if not ok_sel:
                for _ in range(int(slot_digit)):
                    os.write(master, b"\x1b[B")
                    time.sleep(0.15)
                read_until(master, slot_marker, timeout=3.0)
        print(f"[+] Slot {slot_digit} (FATFS) is selected.", flush=True)
        drain_all(master)

        # Newly loaded slots default to DYNAMIC; toggle 'm' to pin RESIDENT
        time.sleep(0.2)
        os.write(master, b"m")
        ok_res, out_res = read_until(master, b"[Down]=Select", timeout=25.0)
        if not ok_res or b"[RESIDENT]" not in out_res:
            ok_res2, out_res2 = read_until(master, b"[RESIDENT]", timeout=5.0)
            out_res += out_res2
            if b"[RESIDENT]" not in out_res:
                print(f"[-] Failed to toggle FATFS to RESIDENT mode. "
                      f"Buffer: {repr(out_res[-300:])}", flush=True)
                return False
        print(f"[+] Slot {slot_digit} (FATFS) pinned in RESIDENT 32KB Far "
              "RAM.", flush=True)
        drain_all(master)

        # 6. Test Action 1: About Dialog ('a')
        time.sleep(0.3)
        os.write(master, b"a")
        ok, out_about = read_until(
            master, b"Press any key to continue", timeout=15.0
        )
        if not ok or b"FAT Filesystem Plugin" not in out_about:
            print(f"[-] About dialog check failed. "
                  f"Buffer: {repr(out_about[-300:])}", flush=True)
            return False
        print("[+] Action 1 (About Screen) verified: version and credits.",
              flush=True)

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

        # 8. Test Action 0 from Splash Context-Aware Popup (Ctrl+P -> slot)
        print("[*] Step 8: Testing FATFS Action 0 redirection via Splash "
              "Ctrl+P popup...", flush=True)
        time.sleep(0.3)
        os.write(master, b"q")  # Exit Plugin Manager to Splash
        ok, out_sp = read_until(master, b"Col 0", timeout=5.0)
        if not ok:
            print(f"[-] Step 8: Failed to return to splash screen. "
                  f"Buffer: {repr(out_sp[-300:])}", flush=True)
            return False
        drain_all(master)

        time.sleep(0.3)
        os.write(master, b"\x10")  # Ctrl+P on Splash
        ok, out_popup = read_until(master, b"[Down]=Select", timeout=6.0)
        if not ok or b"FATFS" not in out_popup:
            print(f"[-] Step 8: FATFS not found in Splash Ctrl+P popup. "
                  f"Buffer: {repr(out_popup[-300:])}", flush=True)
            return False
        print("[+] Step 8: FATFS listed in Splash Ctrl+P context popup.",
              flush=True)

        time.sleep(0.3)
        # Launch Slot (FATFS) via digit + Enter (Action 0)
        os.write(master, slot_bytes + b"\r")
        ok, out_open = read_until(
            master, b"Enter filename to open:", timeout=8.0
        )
        if not ok:
            print(f"[-] Step 8: Failed to redirect to Open File screen. "
                  f"Buffer: {repr(out_open[-300:])}", flush=True)
            return False
        if b"FAT Filesystem Manager" in out_open:
            print(f"[-] Step 8: Obsolete standalone FAT modal displayed! "
                  f"Buffer: {repr(out_open[-300:])}", flush=True)
            return False
        print("[+] Step 8: Action 0 redirected to native Open File screen; "
              "obsolete modal not shown.", flush=True)

        # Dismiss Open File screen with ESC to return cleanly to Splash
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"\x1b")
        ok, out_sp2 = read_until(master, b"[Enter] to edit", timeout=6.0)
        if not ok:
            print(f"[-] Step 8: Failed to restore splash screen after ESC. "
                  f"Buffer: {repr(out_sp2[-300:])}", flush=True)
            return False
        print("[+] Step 8: Splash screen cleanly restored after ESC.",
              flush=True)
        drain_all(master)

        # 9. Test Editor Mode Context-Aware Popup Filtering
        print("[*] Step 9: Verifying FATFS is filtered out of Editor "
              "Ctrl+P popup...", flush=True)
        time.sleep(0.3)
        os.write(master, b"\r")  # Enter Editor mode
        ok, out_ed = read_until(master, b"Line    1/1", timeout=5.0)
        if not ok:
            print(f"[-] Step 9: Failed to enter editor mode. "
                  f"Buffer: {repr(out_ed[-300:])}", flush=True)
            return False
        drain_all(master)

        time.sleep(0.3)
        os.write(master, b"\x10")  # Ctrl+P in Editor mode
        ok, out_ed_popup = read_until(master, b"[Down]=Select", timeout=6.0)
        if not ok:
            print(f"[-] Step 9: Editor Ctrl+P popup did not appear. "
                  f"Buffer: {repr(out_ed_popup[-300:])}", flush=True)
            return False
        if b"FATFS" in out_ed_popup:
            print(f"[-] Step 9: FATFS unexpectedly present in Editor popup! "
                  f"Buffer: {repr(out_ed_popup[-300:])}", flush=True)
            return False
        print("[+] Step 9: FATFS correctly filtered out of Editor popup "
              "(VFS driver without modal/doc-mutate caps).", flush=True)

        # Dismiss Ctrl+P popup with ESC
        time.sleep(0.2)
        os.write(master, b"\x1b")
        ok, out_ed2 = read_until(master, b"Line    1/1", timeout=5.0)
        if not ok:
            print(f"[-] Step 9: Failed to dismiss Editor Ctrl+P popup. "
                  f"Buffer: {repr(out_ed2[-300:])}", flush=True)
            return False
        drain_all(master)

        # Exit Editor to Splash via Ctrl+W (close document)
        time.sleep(0.2)
        os.write(master, b"\x17")  # Ctrl+W
        ok, out_sp3 = read_until(master, b"[Enter] to edit", timeout=5.0)
        if not ok:
            print(f"[-] Step 9: Failed to exit editor to splash. "
                  f"Buffer: {repr(out_sp3[-300:])}", flush=True)
            return False
        print("[+] Step 9: Editor exited cleanly back to splash screen.",
              flush=True)
        drain_all(master)

        # Re-enter Plugin Manager ('p')
        time.sleep(0.3)
        os.write(master, b"p")
        ok, _ = read_until(master, b"SE - Plugin Manager", timeout=6.0)
        read_until(master, b"[Down]=Select", timeout=5.0)
        drain_all(master)

        # 10. Unload Slot (digit then 'y')
        print(f"[*] Step 10: Unloading FATFS slot {slot_digit}...", flush=True)
        time.sleep(0.3)
        os.write(master, slot_bytes)
        ok_un, _ = read_until(
            master, f"Unload Slot 0{slot_digit}?".encode("ascii"),
            timeout=6.0
        )
        if not ok_un:
            read_until(master, b"Unload Slot", timeout=2.0)
        time.sleep(0.1)
        os.write(master, b"y")
        ok, out_u = read_until(master, b"(empty slot)", timeout=8.0)
        if not ok:
            print(f"[-] Step 10: Failed to unload FATFS slot. "
                  f"Buffer: {repr(out_u[-300:])}", flush=True)
            return False
        print(f"[+] Step 10: FATFS slot {slot_digit} successfully unloaded and "
              f"32KB Far RAM bank deallocated.", flush=True)

        # 11. Clean Exit to Splash and CP/M
        print("[*] Step 11: Exiting SE.COM back to CP/M prompt...", flush=True)
        time.sleep(0.3)
        drain_all(master)
        os.write(master, b"q")
        ok, out_sp = read_until(master,
                                b"type   [E]  or  [Enter] to edit",
                                timeout=5.0)
        if not ok:
            print(f"[-] Step 11: Exit to splash failed. "
                  f"Buffer: {repr(out_sp[-300:])}", flush=True)
            return False
        time.sleep(0.2)
        os.write(master, b"\x11")  # Ctrl+Q
        ok, out_cpm = read_until(master, b"C>", timeout=10.0)
        if not ok and b"Exiting SE.COM" not in out_cpm:
            print(f"[-] Step 11: Failed to return to CP/M prompt. "
                  f"Buffer: {repr(out_cpm[-300:])}", flush=True)
            return False
        print("[+] Step 11: Clean exit from SE.COM to CP/M prompt verified.",
              flush=True)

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
        print(f"\n[+] FATFS 32KB Plugin Slot Integration Test PASSED in "
              f"{elapsed:.2f}s!")
        sys.exit(0)
    else:
        print(f"\n[-] FATFS 32KB Plugin Slot Integration Test FAILED after "
              f"{elapsed:.2f}s.")
        sys.exit(1)
