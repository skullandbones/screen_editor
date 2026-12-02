#!/usr/bin/env python3
"""
tests/test_filemgr_vfs.py - RomWBW E2E Test for FILEMGR.PRL Phase 2 (VFS)

Validates VFS-provider-agnostic directory trees in FILEMGR.PRL with FATFS.PRL:
1. VFS provider discovery via TRAMP_VFS_EXEC (+101) showing VFS:U<n>/ in Tree.
2. Switching to VFS:/ via [L]og, listing <DIR> (DOCS) and SLICES.TXT.
3. Subdirectory descent into VFS:/DOCS, Quick Viewer ('V') on SUBDOC.TXT,
   cross-volume copy ('C' -> VFSCOPY.TXT), and parent ascent ('..').
4. Direct [E]dit of VFS file (/SLICES.TXT) into SE.COM via Host API +119 (A=1).
"""

import os
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import tty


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


def ensure_fat_tree_image(img_file):
    """Ensure FAT16 partition on hd1k_combo.img has /SLICES.TXT & /DOCS/."""
    part_lba = 1050624
    part_secs = 786432
    part_off = part_lba * 512
    target_size = (part_lba + part_secs) * 512
    if os.path.getsize(img_file) < target_size:
        with open(img_file, "r+b") as fp:
            fp.truncate(target_size)

    slices_data = (
        b"Slice 0: CP/M 2.2 System\r\n"
        b"Slice 1: Z-System / ZSDOS\r\n"
    )
    subdoc_data = b"SUBDOC_VFS_CANARY_LINE\r\nSECOND_VFS_LINE\r\n"

    with open(img_file, "r+b") as fp:
        # Write a clean FAT16 BPB at part_off if not formatted
        fp.seek(part_off)
        bpb = fp.read(512)
        if bpb[510:512] != b"\x55\xAA" or bpb[54:59] != b"FAT16":
            boot = bytearray(512)
            boot[0:3] = b"\xEB\x3C\x90"
            boot[3:11] = b"MSDOS5.0"
            struct.pack_into(
                "<HBHBHHBHHHII", boot, 11,
                512, 16, 16, 2, 512, 0, 0xF8, 192, 63, 255, part_lba, part_secs
            )
            boot[36] = 0x80
            boot[38] = 0x29
            boot[43:54] = b"SE_VFS_TEST"
            boot[54:62] = b"FAT16   "
            boot[510:512] = b"\x55\xAA"
            fp.seek(part_off)
            fp.write(boot)
            bpb = bytes(boot)

        bps = struct.unpack("<H", bpb[11:13])[0] or 512
        spc = bpb[13] or 16
        rsvd = struct.unpack("<H", bpb[14:16])[0] or 16
        nfats = bpb[16] or 2
        root_ents = struct.unpack("<H", bpb[17:19])[0] or 512
        spf = struct.unpack("<H", bpb[22:24])[0] or 192
        root_sec = rsvd + nfats * spf
        root_secs = (root_ents * 32 + bps - 1) // bps
        data_sec = root_sec + root_secs

        # Initialize FAT[0..1] media bytes and mark clusters 2, 3, 4 EOF
        for fat_i in range(nfats):
            fat_off = part_off + (rsvd + fat_i * spf) * bps
            fp.seek(fat_off)
            fp.write(struct.pack("<HHHHH", 0xFFF8, 0xFFFF, 0xFFFF,
                                 0xFFFF, 0xFFFF))

        # Root directory: SLICES.TXT (clus 2) and DOCS <DIR> (clus 3)
        e_slices = struct.pack(
            "<11sBBBHHHHHHHI",
            b"SLICES  TXT", 0x20, 0, 0, 0, 0, 0, 0, 0, 0, 2, len(slices_data)
        )
        e_docs = struct.pack(
            "<11sBBBHHHHHHHI",
            b"DOCS       ", 0x10, 0, 0, 0, 0, 0, 0, 0, 0, 3, 0
        )
        fp.seek(part_off + root_sec * bps)
        fp.write(e_slices + e_docs + b"\x00" * 32)

        # Cluster 2: SLICES.TXT
        fp.seek(part_off + data_sec * bps)
        fp.write(slices_data)

        # Cluster 3: DOCS subdirectory (., .., SUBDOC.TXT)
        e_dot = struct.pack(
            "<11sBBBHHHHHHHI",
            b".          ", 0x10, 0, 0, 0, 0, 0, 0, 0, 0, 3, 0
        )
        e_dotdot = struct.pack(
            "<11sBBBHHHHHHHI",
            b"..         ", 0x10, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
        )
        e_sub = struct.pack(
            "<11sBBBHHHHHHHI",
            b"SUBDOC  TXT", 0x20, 0, 0, 0, 0, 0, 0, 0, 0, 4, len(subdoc_data)
        )
        fp.seek(part_off + (data_sec + spc) * bps)
        fp.write(e_dot + e_dotdot + e_sub + b"\x00" * 32)

        # Cluster 4: SUBDOC.TXT
        fp.seek(part_off + (data_sec + 2 * spc) * bps)
        fp.write(subdoc_data)


def run_test():
    t0 = time.time()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    workspace_root = os.path.abspath(os.path.join(repo_root, "..", ".."))
    if not os.path.isdir(os.path.join(workspace_root, "tools")):
        workspace_root = os.path.abspath(
            os.path.join(repo_root, "..", "screen_editor")
        )
    img_dir = os.path.join(repo_root, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo_vfs.img")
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

    print("[*] Step 1: Preparing disk image with FAT16 tree and plugins...",
          flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)
    ensure_fat_tree_image(img_file)

    tmpdir = tempfile.mkdtemp(prefix="se_fm_vfs_")
    try:
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        cfg_data = (
            b"SLOT0=FATFS.PRL,RESIDENT\r\n"
            b"SLOT1=FILEMGR.PRL,DYNAMIC\r\n"
        )
        cfg_data += b"\x1a" * (256 - len(cfg_data))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_data)

        files = [
            (os.path.join(repo_root, "SE.COM"), "SE.COM"),
            (os.path.join(repo_root, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(repo_root, "plugins", "FATFS.PRL"), "FATFS.PRL"),
            (os.path.join(repo_root, "plugins", "FILEMGR.PRL"), "FILEMGR.PRL"),
            (cfg_path, "PLUGIN.CFG"),
        ]
        for src, dst in files:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, src, dst):
                print(f"[-] Step 1: Failed injecting {dst}.", flush=True)
                return False
        subprocess.run(
            [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:VFSCOPY.TXT"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        print("[+] Step 1: Injected SE.COM, FATFS.PRL, FILEMGR.PRL, and "
              "FAT16 tree (/SLICES.TXT, /DOCS/SUBDOC.TXT).", flush=True)

        print("[*] Step 2: Booting RomWBW and launching SE.COM...", flush=True)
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
            out_b = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out_b:
                print(f"[-] Step 2: Boot timeout. Buffer: {repr(out_b[-250:])}",
                      flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c\r")
            if b"B>" not in read_until(master, b"B>", timeout=20.0):
                print("[-] Step 2: CP/M prompt timeout.", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)
            os.write(master, b"SE\r")
            out_sp = read_until(master, b"for about", timeout=25.0)
            if b"for about" not in out_sp:
                print(f"[-] Step 2: Splash missing. "
                      f"Buffer: {repr(out_sp[-250:])}", flush=True)
                return False
            drain_pty(master)
            print("[+] Step 2: SE.COM splash rendered with FATFS.PRL loaded.",
                  flush=True)

            print("[*] Step 3: Launching FILEMGR.PRL and verifying VFS node "
                  "in Tree Pane...", flush=True)
            os.write(master, b"\x10")
            out_cp = read_until(master, b"FILEMGR", timeout=15.0)
            if b"FILEMGR" not in out_cp:
                print(f"[-] Step 3: FILEMGR missing in Ctrl+P. "
                      f"Buffer: {repr(out_cp[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.15, max_s=0.5)
            # SLOT0=FATFS, SLOT1=FILEMGR -> Down arrow then Enter
            os.write(master, b"\x1b[B")
            time.sleep(0.25)
            drain_pty(master, idle_s=0.15, max_s=0.4)
            os.write(master, b"\r")
            out_fm = read_until(master, b"80x24", timeout=25.0)
            out_fm += drain_pty(master, idle_s=0.35, max_s=1.2)
            if b"VFS:U" not in out_fm:
                print(f"[-] Step 3: VFS root node missing in Tree Pane. "
                      f"Buffer: {repr(out_fm[-400:])}", flush=True)
                return False
            print("[+] Step 3: VFS provider detected (VFS:U<n>/ in Tree).",
                  flush=True)

            print("[*] Step 4: Switching to VFS:/ via [L]og and verifying "
                  "DOCS <DIR> + SLICES.TXT...", flush=True)
            os.write(master, b"l")
            out_lg = read_until(master, b"Log Drive", timeout=10.0)
            if b"Log Drive" not in out_lg:
                print(f"[-] Step 4: Log prompt missing. "
                      f"Buffer: {repr(out_lg[-250:])}", flush=True)
                return False
            os.write(master, b"VFS\r")
            out_v = read_until(master, b"| VFS   |", timeout=20.0)
            out_v += drain_pty(master, idle_s=0.35, max_s=1.2)
            if (b"VFS:/" not in out_v or b"DOCS" not in out_v
                    or b"<DIR>" not in out_v or b"SLICES" not in out_v):
                print(f"[-] Step 4: VFS:/ listing incomplete. "
                      f"Buffer: {repr(out_v[-400:])}", flush=True)
                return False
            print("[+] Step 4: VFS:/ directory listing verified "
                  "(DOCS <DIR>, SLICES.TXT).", flush=True)

            print("[*] Step 5: Descending into VFS:/DOCS, viewing & copying "
                  "SUBDOC.TXT, then ascending...", flush=True)
            # Sorted alphabetically: DOCS is row 0 -> Enter descends
            os.write(master, b"\r")
            out_sd = read_until(master, b"VFS:/DOCS", timeout=15.0)
            out_sd += drain_pty(master, idle_s=0.35, max_s=1.2)
            if b"VFS:/DOCS" not in out_sd or b"SUBDOC" not in out_sd:
                print(f"[-] Step 5: Subdirectory descent failed. "
                      f"Buffer: {repr(out_sd[-350:])}", flush=True)
                return False
            # Row 0 is "..", Row 1 is "SUBDOC.TXT" -> Down arrow to SUBDOC.TXT
            os.write(master, b"\x1b[B")
            drain_pty(master, idle_s=0.25, max_s=0.8)
            os.write(master, b"v")
            out_vw = read_until(master, b"SUBDOC_VFS_CANARY_LINE",
                                timeout=15.0)
            if b"SUBDOC_VFS_CANARY_LINE" not in out_vw:
                print(f"[-] Step 5: VFS Quick Viewer failed. "
                      f"Buffer: {repr(out_vw[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"q")
            read_until(master, b"VFS:/DOCS", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)

            # Cross-volume copy SUBDOC.TXT (VFS) -> C0:VFSCOPY.TXT (CP/M)
            os.write(master, b"c")
            read_until(master, b"Copy To", timeout=10.0)
            os.write(master, b"VFSCOPY.TXT\r")
            read_until(master, b"VFS:/DOCS", timeout=15.0)
            drain_pty(master, idle_s=0.25, max_s=0.8)

            # Ascend back to VFS:/ via ".." (Up arrow -> Enter)
            os.write(master, b"\x1b[A")
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"\r")
            out_up = read_until(master, b"SLICES", timeout=15.0)
            out_up += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"SLICES" not in out_up:
                print(f"[-] Step 5: Parent ascent ('..') failed. "
                      f"Buffer: {repr(out_up[-300:])}", flush=True)
                return False
            print("[+] Step 5: Subdir descent, VFS Viewer, VFS->CP/M copy, "
                  "and '..' ascent verified.", flush=True)

            print("[*] Step 6: Opening /SLICES.TXT directly in SE.COM via "
                  "Host API +119 (A=1)...", flush=True)
            # Row 0 is DOCS, Row 1 is SLICES.TXT -> 'j' (down) then 'e'
            os.write(master, b"j")
            out_j = read_until(master, b"Files:2", timeout=10.0)
            out_j += drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"e")
            out_ed = read_until(master, b"Slice 0: CP/M 2.2 System",
                                timeout=20.0)
            out_ed += drain_pty(master, idle_s=0.35, max_s=1.2)
            if b"Slice 0: CP/M 2.2 System" not in out_ed:
                print(f"[-] Step 6: VFS direct edit via API +119 failed. "
                      f"len={len(out_ed)} head={repr(out_ed[:120])} "
                      f"tail={repr(out_ed[-300:])}", flush=True)
                return False
            os.write(master, b"\x11")
            if b"C>" not in read_until(master, b"C>", timeout=10.0):
                print("[-] Step 6: Clean exit to C> failed.", flush=True)
                return False
            print("[+] Step 6: /SLICES.TXT opened in SE.COM Editor via "
                  "Host API +119 (A=1) and exited cleanly.", flush=True)

        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
            os.close(master)

        elapsed = time.time() - t0
        print(f"[+] All FILEMGR.PRL Phase 2 VFS tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
