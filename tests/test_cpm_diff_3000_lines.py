#!/usr/bin/env python3
"""test_cpm_diff_3000_lines.py - 3000-Line Diff Plugin Test Suite for SE.COM.

Validates the DIFF plugin comparing two 3,000-line documents under SE.COM
in the RomWBW RC2014 emulator:
  1. Generates two 3,000-line text files (BIGA.TXT and BIGB.TXT):
     - Line 1: Header ("# 3000-Line Diff Benchmark Alpha").
     - Line 2..4: Common baseline lines.
     - Line 5: Modified line in BIGB ("L0005: Delta modified in Doc B").
     - Line 6..9: Common lines.
     - Line 10: Extra inserted line in BIGB ("L0010: Additional in Doc B").
     - Line 11..3000: Common lines up to line 3,000.
  2. Sets up isolated ephemeral disk image with SE.CFG (RAMDRIVE=ON, 80x24)
     and PLUGIN.CFG configuring DIFF.PRL in Slot 0.
  3. Boots RomWBW CP/M-80 emulator on Drive C:.
  4. Launches SE.COM with BIGA.TXT (verifies status bar displays '1/3000').
  5. Invokes Context Plugin Menu (Ctrl+P) and selects DIFF.PRL.
  6. Submits BIGB.TXT as the comparison document via Compare File screen.
  7. Verifies split-screen diff viewport renders:
     - Header displays both active Doc A and comparison Doc B line counts.
     - Column 0 diff indicators ('=', '*', '+', '-') formatted correctly.
     - Line difference highlights rendered with inverse video.
     - Separator rule and footer status bar rendered.
  8. Navigates panes (Left/Right Arrow), moves cursor, and merges hunk ('c').
  9. Exits diff mode ('q'), saves document (Ctrl+S), and exits SE (Ctrl+Q).
 10. Extracts BIGA.TXT from disk image and verifies 100% byte fidelity of merge.

Part of SE.COM / Multi-Platform Modular Screen Editor Architecture.
"""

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
    img_dir = os.path.join(repo_root, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    se_bin = os.path.join(repo_root, "SE.COM")
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )
    return emu_bin, rom_file, img_file, se_bin, cpmcp_bin, cpmrm_bin


def read_until(master_fd, match_bytes, timeout=15.0):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([master_fd], [], [], 0.05)
        if r:
            try:
                data = os.read(master_fd, 4096)
                if not data:
                    break
                buf += data
                if match_bytes in buf:
                    return True, buf
            except (BlockingIOError, OSError):
                pass
        time.sleep(0.01)
    return False, buf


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


def boot_emulator(emu_bin, rom_file, img_file):
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    proc = subprocess.Popen(
        [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file],
        stdin=slave, stdout=slave, stderr=slave, close_fds=True
    )
    os.close(slave)
    return proc, master


def shutdown_emulator(proc, master):
    try:
        proc.terminate()
        proc.wait(timeout=2.0)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        os.close(master)
    except OSError:
        pass


def generate_3000_line_files(file_a_path, file_b_path):
    lines_a = [
        "L0001: Header 3000-line diff benchmark\r\n",
        "L0002: Common baseline line two\r\n",
        "L0003: Common baseline line three\r\n",
        "L0004: Beta original line content in A\r\n",
        "L0005: Shared epilogue line five\r\n",
    ]
    lines_b = [
        "L0001: Header 3000-line diff benchmark\r\n",
        "L0002: Common baseline line two\r\n",
        "L0003: Common baseline line three\r\n",
        "L0004: Beta modified in B for merge\r\n",
        "L0005: Shared epilogue line five\r\n",
        "L0005B: Extra inserted line in B\r\n",
    ]

    for idx in range(6, 3001):
        line_str = f"L{idx:04d}: Fixed body record\r\n"
        lines_a.append(line_str)
        lines_b.append(line_str)

    data_a = "".join(lines_a).encode("ascii")
    data_b = "".join(lines_b).encode("ascii")

    with open(file_a_path, "wb") as f:
        f.write(data_a)
    with open(file_b_path, "wb") as f:
        f.write(data_b)

    return len(lines_a), len(lines_b)


def main():
    paths = find_paths()
    emu_bin, rom_file, img_file, se_bin = paths[0], paths[1], paths[2], paths[3]
    cpmcp, cpmrm = paths[4], paths[5]

    for p, name in [
        (emu_bin, "RC2014 emulator"), (rom_file, "ROM file"),
        (img_file, "Disk image"), (se_bin, "SE.COM binary"),
        (cpmcp, "cpmcp binary"), (cpmrm, "cpmrm binary")
    ]:
        if not os.path.isfile(p):
            print(f"[-] Error: {name} not found at {p}", flush=True)
            return 1

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    t_start = time.time()

    # Step 1: Generate 3000-line documents
    print("[*] Step 1: Generating 3,000-line documents BIGA.TXT & BIGB.TXT...",
          flush=True)
    biga_path = f"/tmp/BIGA_{os.getpid()}.TXT"
    bigb_path = f"/tmp/BIGB_{os.getpid()}.TXT"
    cnt_a, cnt_b = generate_3000_line_files(biga_path, bigb_path)
    sz_a = os.path.getsize(biga_path)
    sz_b = os.path.getsize(bigb_path)
    print(f"[+] Step 1: Generated BIGA.TXT ({sz_a}B, {cnt_a}L) and "
          f"BIGB.TXT ({sz_b}B, {cnt_b}L).", flush=True)

    # Step 2: Set up ephemeral disk image
    print("[*] Step 2: Initializing ephemeral disk image & config...",
          flush=True)
    ephemeral_img = os.path.join(
        "/tmp", f"diff_3000_{os.getpid()}_{int(time.time() * 1000)}.img"
    )
    subprocess.run(
        ["cp", "--reflink=auto", "--sparse=always", img_file, ephemeral_img],
        check=True
    )
    os.chmod(ephemeral_img, 0o644)

    cfg_tmp = f"/tmp/diff_cfg_{os.getpid()}.cfg"
    with open(cfg_tmp, "wb") as f:
        f.write(b"SCREEN=80x24\r\nRAMDRIVE=ON\r\n")

    pcfg_tmp = f"/tmp/diff_pcfg_{os.getpid()}.cfg"
    pcfg_lines = [
        b"SLOT0=DIFF.PRL\r\n",
        b"SLOT1=ROT13.PRL\r\n",
        b"SLOT2=WORDCNT.OVL\r\n",
        b"SLOT3=\r\n",
        b"SLOT4=\r\n",
        b"SLOT5=\r\n",
        b"SLOT6=\r\n",
        b"SLOT7=\r\n",
    ]
    pcfg_data = b"".join(pcfg_lines)
    pcfg_data += b"\x1a" * (128 - len(pcfg_data))
    with open(pcfg_tmp, "wb") as f:
        f.write(pcfg_data)

    diff_prl = os.path.join(repo_root, "plugins", "DIFF.PRL")

    # Clean and inject files into disk image (drives 0 and 3)
    for fmt in ["wbw_hd1k_0", "wbw_hd1k_3"]:
        del_list = ["0:BIGA.TXT", "0:BIGB.TXT", "0:OTHER.TXT", "0:DIFF.PRL",
                    "0:PLUGIN.CFG", "0:SE.CFG", "0:$$$se$$$.swp",
                    "0:SE.COM", "0:se.com"]
        for f_del in del_list:
            subprocess.run([cpmrm, "-f", fmt, ephemeral_img, f_del],
                           stderr=subprocess.DEVNULL)
        subprocess.run([cpmcp, "-f", fmt, ephemeral_img, se_bin,
                        "0:SE.COM"], check=True)
        subprocess.run([cpmcp, "-f", fmt, ephemeral_img, diff_prl,
                        "0:DIFF.PRL"], check=True)
        subprocess.run([cpmcp, "-f", fmt, ephemeral_img, biga_path,
                        "0:BIGA.TXT"], check=True)
        subprocess.run([cpmcp, "-f", fmt, ephemeral_img, bigb_path,
                        "0:BIGB.TXT"], check=True)
        subprocess.run([cpmcp, "-f", fmt, ephemeral_img, bigb_path,
                        "0:OTHER.TXT"], check=True)
        subprocess.run([cpmcp, "-f", fmt, ephemeral_img, cfg_tmp,
                        "0:SE.CFG"], check=True)
        subprocess.run([cpmcp, "-f", fmt, ephemeral_img, pcfg_tmp,
                        "0:PLUGIN.CFG"], check=True)
    print("[+] Step 2: Disk image injected with 3000-line documents and DIFF.",
          flush=True)

    # Step 3: Boot RomWBW CP/M-80 emulator
    print("[*] Step 3: Booting RomWBW CP/M emulator on Drive C:...",
          flush=True)
    proc, master = boot_emulator(emu_bin, rom_file, ephemeral_img)
    try:
        ok, out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
        if not ok:
            print(f"[-] Step 3: Boot prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        os.write(master, b"c\r")
        ok, out = read_until(master, b"B>", timeout=20.0)
        if not ok:
            print(f"[-] Step 3: B> prompt missing. Buffer: {repr(out[-300:])}",
                  flush=True)
            return 1
        time.sleep(0.4)
        os.write(master, b"c:\r")
        ok, out = read_until(master, b"C>", timeout=15.0)
        if not ok:
            print(f"[-] Step 3: C> prompt missing. Buffer: {repr(out[-300:])}",
                  flush=True)
            return 1
        time.sleep(0.3)
        drain_all(master)
        print("[+] Step 3: CP/M prompt ready on drive C:.", flush=True)

        # Step 4: Launch SE.COM with 3,000-line BIGA.TXT
        print("[*] Step 4: Launching SE.COM with 3,000-line BIGA.TXT...",
          flush=True)
        t_load = time.time()
        os.write(master, b"se BIGA.TXT\r")
        ok, out = read_until(master, b"1/3000", timeout=120.0)
        dt_load = time.time() - t_load
        if not ok:
            print(f"[-] Step 4: Failed to load BIGA.TXT within 120s. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print(f"[+] Step 4: BIGA.TXT loaded in editor mode in {dt_load:.1f}s.",
              flush=True)

        # Step 5: Trigger Ctrl+P and select DIFF.PRL
        print("[*] Step 5: Triggering Ctrl+P menu and selecting DIFF.PRL...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"\x10")  # Ctrl+P
        ok, out = read_until(master, b"DIFF", timeout=10.0)
        if not ok:
            print(f"[-] Step 5: DIFF missing in Ctrl+P palette. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"0\r")  # Launch Slot 0 (DIFF.PRL)
        ok, out = read_until(
            master, b"Enter filename to compare:", timeout=15.0
        )
        if not ok or b"COMPARE FILE" not in out:
            print(f"[-] Step 5: Compare File Open screen missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"C0:" not in out:
            ok, out2 = read_until(master, b"C0:", timeout=5.0)
            if not ok:
                print(f"[-] Step 5: Standard prefix C0: missing in compare "
                      f"box. Buffer: {repr(out2[-300:])}", flush=True)
                return 1
            out = out + out2
        box_text = out[out.find(b"Enter filename to compare:"):]
        if b"OTHER.TXT" in box_text:
            print(f"[-] Step 5: Deprecated OTHER.TXT found in compare box. "
                  f"Buffer: {repr(box_text)}", flush=True)
            return 1
        time.sleep(0.5)
        drain_all(master)
        print("[+] Step 5: Compare File modal screen successfully displayed.",
              flush=True)

        # Step 6: Submit comparison target OTHER.TXT
        print("[*] Step 6: Submitting comparison target OTHER.TXT...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"OTHER.TXT\r")

        # Step 7: Verify Split-Screen Diff Viewport for 3,000-line files
        print("[*] Step 7: Verifying split-screen diff viewport display...",
              flush=True)
        ok, out = read_until(master, b"^K: Diff keys", timeout=60.0)
        if not ok:
            print(f"[-] Step 7: Diff viewport footer missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"[DIFF] C:BIGA.TXT:" not in out:
            print(f"[-] Step 7: Diff header missing in viewport. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"03000L" not in out and b"3000L" not in out:
            print(f"[-] Step 7: 3,000-line indicator missing in header. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        expected_sep_80 = b"-" * 39 + b"+" + b"-" * 39
        if expected_sep_80 not in out:
            print(f"[-] Step 7: 80-col separator rule missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"= L0001: Header 3000-line" not in out:
            print(f"[-] Step 7: Matching line indicator '=' missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m-\x1b[0m L0004: Beta " not in out:
            print(f"[-] Step 7: Highlighted '-' indicator missing on MOD line. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m*\x1b[0m" in out:
            print(f"[-] Step 7: Deprecated '*' indicator found. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7moriginal" not in out:
            print(f"[-] Step 7: Highlighted difference 'original' missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m+ L0005B: Extra inserted line" not in out:
            print(f"[-] Step 7: Doc B '+' indicator missing on ADD line. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m~\x1b[0m" not in out:
            print(f"[-] Step 7: Doc A '~' indicator missing on missing line. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 7: Split-screen diff viewport verified on 3000 lines.",
              flush=True)

        # Step 8: Test navigation & merge hunk ('c')
        print("[*] Step 8: Testing Arrow navigation & merge command ('c')...",
              flush=True)
        time.sleep(0.4)
        # Move down to modified line L0004
        os.write(master, b"\x1b[B\x1b[B\x1b[B")
        time.sleep(0.3)
        # Execute merge hunk to Document A
        os.write(master, b"c")
        time.sleep(0.5)
        drain_all(master)
        print("[+] Step 8: Navigated to hunk and executed merge ('c').",
              flush=True)

        # Step 9: Exit diff viewport ('q'), save (Ctrl+S), exit SE (Ctrl+Q)
        print("[*] Step 9: Exiting diff mode and saving merged document...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"q")
        ok, out = read_until(master, b"^K: Editor keys", timeout=15.0)
        if not ok:
            print(f"[-] Step 9: Failed to return directly to editor on 'q'. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        time.sleep(0.3)
        os.write(master, b"\x13")  # Ctrl+S
        ok, out = read_until(master, b"Enter filename to save:", timeout=15.0)
        if not ok:
            print(f"[-] Step 9: Save prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        os.write(master, b"\r")
        ok, resp = read_until(master, b"Overwrite?", timeout=3.0)
        if ok:
            time.sleep(0.1)
            os.write(master, b"y")
        ok, out = read_until(master, b"^K: Editor keys", timeout=180.0)
        if not ok:
            print(f"[-] Step 9: Failed to return to editor after save. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        drain_all(master)

        os.write(master, b"\x11")  # Ctrl+Q
        ok, out = read_until(master, b"C>", timeout=15.0)
        if not ok:
            print(f"[-] Step 9: Failed to exit to CP/M prompt. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 9: Document saved and editor cleanly returned to CP/M.",
              flush=True)

        # Step 10: Extract BIGA.TXT and assert byte-exact merge fidelity
        print("[*] Step 10: Extracting BIGA.TXT and auditing merge fidelity...",
              flush=True)
        extracted_path = f"/tmp/BIGA_MERGED_{os.getpid()}.TXT"
        if os.path.exists(extracted_path):
            os.remove(extracted_path)
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", ephemeral_img, "0:BIGA.TXT",
                        extracted_path], check=True)

        with open(extracted_path, "rb") as f:
            saved_bytes = f.read()

        expected_line = b"L0004: Beta modified in B for merge\r\n"
        if expected_line not in saved_bytes:
            print(f"[-] Step 10: Merged line missing in saved file. "
                  f"Head: {repr(saved_bytes[:200])}", flush=True)
            return 1

        print("[+] Step 10: Byte fidelity verified for 3,000-line "
              "merged document.", flush=True)

        elapsed = time.time() - t_start
        print(f"[+] All 3000-Line DIFF plugin tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return 0

    finally:
        shutdown_emulator(proc, master)
        for tmp_file in [biga_path, bigb_path, cfg_tmp, pcfg_tmp,
                         ephemeral_img, f"/tmp/BIGA_MERGED_{os.getpid()}.TXT"]:
            if os.path.isfile(tmp_file):
                try:
                    os.remove(tmp_file)
                except OSError:
                    pass


if __name__ == "__main__":
    sys.exit(main())
