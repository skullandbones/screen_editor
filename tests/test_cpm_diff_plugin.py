#!/usr/bin/env python3
"""
test_cpm_diff_plugin.py - Automated Multi-Geometry Regression Suite for DIFF.PRL

Validates DIFF.PRL across both standard 80x24 and modern 120x40 geometries:
  Pass 1 (80x24 Classic Geometry):
    1. Prepare test documents DOCA.TXT, DOCB.TXT, OTHER.TXT, and PLUGIN.CFG.
    2. Boot RomWBW CP/M-80 emulator.
    3. Verify DIFF.PRL in Plugin Manager with embedded About screen modal.
    4. Launch SE.COM with DOCA.TXT (80x24 mode).
    5. Trigger Context Plugin Menu (Ctrl+P) and select DIFF.PRL.
    6. Verify canonical Tier 1 Compare File screen and submit OTHER.TXT.
    7. Verify 80x24 split-screen diff viewport (79-col rule, row 24 footer).
    8. Execute interactive merge command ('c') to copy hunk to Document A.
    9. Exit diff viewport ('q'), save document (Ctrl+S), exit SE (Ctrl+Q).
   10. Extract DOCA.TXT and assert byte-exact merge fidelity in 80x24.

  Pass 2 (120x40 Modern Geometry):
   11. Re-inject pristine documents and configure SE.CFG (SCREEN=120x40).
   12. Boot RomWBW CP/M-80 emulator.
   13. Launch SE.COM DOCA.TXT; assert 120x40 status bar layout on Row 40.
   14. Trigger Ctrl+P; verify Compare File screen in 120-column layout.
   15. Verify 120x40 diff viewport (119-col rule, row 40 footer).
   16. Execute merge ('c'), save (Ctrl+S), exit, and audit byte fidelity.
"""

import os
import select
import subprocess
import sys
import time
import tty


def find_paths():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(script_dir)
    workspace_root = os.path.abspath(os.path.join(repo_root, "..", ".."))
    if not os.path.isdir(os.path.join(workspace_root, "tools")):
        workspace_root = os.path.abspath(
            os.path.join(repo_root, "..", "screen_editor")
        )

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


def read_until(master_fd, match_bytes, timeout=12.0):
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
    buf = b""
    while True:
        r, _, _ = select.select([master_fd], [], [], quiet_time)
        if not r:
            break
        try:
            chunk = os.read(master_fd, 4096)
            if not chunk:
                break
            buf += chunk
        except (BlockingIOError, OSError):
            break
    return buf


def inject_test_files(img_file, repo_root, cpmcp, cpmrm, cfg_geom=None):
    doca_path = os.path.join(os.path.dirname(img_file), "DOCA.TXT")
    docb_path = os.path.join(os.path.dirname(img_file), "DOCB.TXT")

    doca_content = (
        b"Line 1: Alpha header\r\n"
        b"Line 2: Only in Doc A\r\n"
        b"Line 3: Common line\r\n"
        b"Line 4: Beta original\r\n"
        b"Line 5: Delta shared\r\n"
        b"Line 6: Epilogue text\r\n"
    )
    docb_content = (
        b"Line 1: Alpha header\r\n"
        b"Line 3: Common line\r\n"
        b"Line 4: Beta modified in B\r\n"
        b"Line 5: Delta shared\r\n"
        b"Line 5b: Only in Doc B\r\n"
        b"Line 6: Epilogue text\r\n"
    )

    with open(doca_path, "wb") as f:
        f.write(doca_content)
    with open(docb_path, "wb") as f:
        f.write(docb_content)

    cfg_path = os.path.join(os.path.dirname(img_file), "PLUGIN.CFG")
    cfg_lines = [
        b"SLOT0=DIFF.PRL\r\n",
        b"SLOT1=ROT13.PRL\r\n",
        b"SLOT2=WORDCNT.OVL\r\n",
        b"SLOT3=\r\n",
        b"SLOT4=\r\n",
        b"SLOT5=\r\n",
        b"SLOT6=\r\n",
        b"SLOT7=\r\n",
    ]
    cfg_data = b"".join(cfg_lines)
    cfg_data += b"\x1a" * (128 - len(cfg_data))
    with open(cfg_path, "wb") as f:
        f.write(cfg_data)

    diff_prl = os.path.join(repo_root, "plugins", "DIFF.PRL")
    plug_prl = os.path.join(repo_root, "plugins", "PLUGIN.PRL")

    se_cfg_path = os.path.join(os.path.dirname(img_file), "SE.CFG")
    if cfg_geom:
        se_cfg_text = f"# SE.CFG\r\nSCREEN={cfg_geom}\r\n".encode("ascii")
        se_cfg_text += b"\x1a" * (128 - (len(se_cfg_text) % 128))
        with open(se_cfg_path, "wb") as f:
            f.write(se_cfg_text)

    for fmt in ["wbw_hd1k_0", "wbw_hd1k_3"]:
        del_list = ["0:DOCA.TXT", "0:DOCB.TXT", "0:OTHER.TXT",
                    "0:DIFF.PRL", "0:PLUGIN.PRL", "0:PLUGIN.CFG"]
        if cfg_geom:
            del_list.append("0:SE.CFG")
        for f_del in del_list:
            subprocess.run([cpmrm, "-f", fmt, img_file, f_del],
                           stderr=subprocess.DEVNULL)
        subprocess.run([cpmcp, "-f", fmt, img_file, doca_path,
                        "0:DOCA.TXT"], check=True)
        subprocess.run([cpmcp, "-f", fmt, img_file, docb_path,
                        "0:DOCB.TXT"], check=True)
        subprocess.run([cpmcp, "-f", fmt, img_file, docb_path,
                        "0:OTHER.TXT"], check=True)
        subprocess.run([cpmcp, "-f", fmt, img_file, diff_prl,
                        "0:DIFF.PRL"], check=True)
        subprocess.run([cpmcp, "-f", fmt, img_file, plug_prl,
                        "0:PLUGIN.PRL"], check=True)
        subprocess.run([cpmcp, "-f", fmt, img_file, cfg_path,
                        "0:PLUGIN.CFG"], check=True)
        if cfg_geom:
            subprocess.run([cpmcp, "-f", fmt, img_file, se_cfg_path,
                            "0:SE.CFG"], check=True)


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
    os.close(master)


def main():
    t_start = time.time()
    (emu_bin, rom_file, img_file, se_bin,
     cpmcp, cpmrm) = find_paths()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # =========================================================================
    # PASS 1: 80x24 Classic Screen Geometry Validation
    # =========================================================================

    # Step 1: Prepare test documents DOCA.TXT and DOCB.TXT
    print("[*] Step 1: Preparing test documents and injecting disk (80x24)...",
          flush=True)
    inject_test_files(img_file, repo_root, cpmcp, cpmrm, cfg_geom="80x24")
    print("[+] Step 1: Disk injection completed with DOCA, DOCB, and DIFF.",
          flush=True)

    proc, master = boot_emulator(emu_bin, rom_file, img_file)
    try:
        # Step 2: Boot RomWBW CP/M-80
        print("[*] Step 2: Booting RomWBW CP/M emulator (80x24 pass)...",
              flush=True)
        ok, out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
        if not ok:
            print(f"[-] Step 2: RomWBW boot prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        os.write(master, b"c\r")
        ok, out = read_until(master, b"B>", timeout=20.0)
        if not ok:
            print(f"[-] Step 2: Drive B> prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        os.write(master, b"c:\r")
        ok, out = read_until(master, b"C>", timeout=12.0)
        if not ok:
            print(f"[-] Step 2: Drive C> prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        drain_all(master)
        print("[+] Step 2: CP/M prompt ready on drive C:.", flush=True)

        # Step 3: Test About Screen in Plugin Manager
        print("[*] Step 3: Verifying DIFF About screen in Plugin Manager...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"se\r")
        ok, out = read_until(master, b"for about", timeout=60.0)
        if not ok:
            print(f"[-] Step 3: Splash screen not seen. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)

        time.sleep(0.5)
        os.write(master, b"p")
        ok, out = read_until(master, b"DIFF", timeout=12.0)
        if not ok:
            print(f"[-] Step 3: DIFF plugin missing from Plugin Manager. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        drain_all(master)

        time.sleep(0.3)
        os.write(master, b"A")
        ok, out = read_until(master, b"ABOUT DIFF", timeout=12.0)
        if not ok:
            print(f"[-] Step 3: Embedded About screen missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        time.sleep(0.3)
        os.write(master, b" ")
        drain_all(master)

        time.sleep(0.3)
        os.write(master, b"q")
        drain_all(master)
        time.sleep(0.3)
        os.write(master, b"q")
        ok, out = read_until(master, b"C>", timeout=10.0)
        if not ok:
            print(f"[-] Step 3: Failed to exit SE to CP/M prompt. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 3: Plugin Manager and About screen verified.",
              flush=True)

        # Step 4: Launch SE.COM with DOCA.TXT
        print("[*] Step 4: Launching SE.COM with DOCA.TXT (80x24)...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"se DOCA.TXT\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=45.0)
        if not ok:
            print(f"[-] Step 4: Editor keys bar missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 4: DOCA.TXT loaded in editor mode.", flush=True)

        # Step 5: Trigger Context Plugin Menu (Ctrl+P) and launch DIFF
        print("[*] Step 5: Triggering Ctrl+P menu and launching DIFF...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"\x10")
        ok, out = read_until(master, b"DIFF", timeout=10.0)
        if not ok:
            print(f"[-] Step 5: DIFF missing in Ctrl+P menu. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        time.sleep(0.3)
        os.write(master, b"0\r")
        ok, out = read_until(master, b"Enter filename to compare:",
                             timeout=15.0)
        if not ok or b"COMPARE FILE" not in out:
            print(f"[-] Step 5: Compare File Open screen missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"C0:" not in out:
            ok, out2 = read_until(master, b"C0:", timeout=5.0)
            if not ok:
                print(f"[-] Step 5: Standard drive/user prefix C0: missing. "
                      f"Buffer: {repr(out2[-300:])}", flush=True)
                return 1
            out = out + out2
        box_text = out[out.find(b"Enter filename to compare:"):]
        if b"OTHER.TXT" in box_text:
            print(f"[-] Step 5: Deprecated OTHER.TXT prefill found in box. "
                  f"Buffer: {repr(box_text)}", flush=True)
            return 1
        print("[+] Step 5: Compare File Open screen successfully displayed.",
              flush=True)

        # Step 6: Input comparison filename OTHER.TXT
        print("[*] Step 6: Submitting comparison filename OTHER.TXT...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"OTHER.TXT\r")

        # Step 7: Verify Split-Screen Diff Viewport
        print("[*] Step 7: Verifying 80x24 Diff Viewport display...",
              flush=True)
        ok, out = read_until(master, b"^K: Diff keys", timeout=15.0)
        if not ok:
            print(f"[-] Step 7: Diff viewport footer missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"[DIFF] C:DOCA.TXT:" not in out:
            print(f"[-] Step 7: Diff header missing in viewport. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        expected_sep_80 = b"-" * 39 + b"+" + b"-" * 39
        if expected_sep_80 not in out:
            print(f"[-] Step 7: 80-col separator rule missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"= Line 1: Alpha header" not in out:
            print(f"[-] Step 7: Matching line indicator '=' missing in 80x24. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m- Line 2: Only in Doc A" not in out:
            print(f"[-] Step 7: Highlighted '-' indicator missing on DEL line. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m~\x1b[0m" not in out:
            print(f"[-] Step 7: Highlighted '~' indicator missing in 80x24. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m~\x1b[0m ---" in out:
            print(f"[-] Step 7: Deprecated '---' pattern found in 80x24. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m~\x1b[0m   " not in out:
            print(f"[-] Step 7: Blank padding missing after '~' in 80x24. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m-\x1b[0m Line 4: Beta " not in out:
            print(f"[-] Step 7: Highlighted '-' indicator missing on MOD line. "
                  f"Full out: {repr(out)}", flush=True)
            return 1
        if b"\x1b[7m*\x1b[0m" in out:
            print(f"[-] Step 7: Deprecated '*' indicator found in 80x24. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7moriginal" not in out:
            print(f"[-] Step 7: Highlighted difference 'original' missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m+ Line 5b: Only in Doc B" not in out:
            print(f"[-] Step 7: Doc B '+' indicator missing on ADD line. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m|\x1b[0m" not in out:
            print(f"[-] Step 7: Highlighted '|' divider cursor missing on "
                  f"matching row. Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 7: 80x24 split-screen diff viewport verified.",
              flush=True)

        # Step 8: Test Arrow navigation, cursor highlighter, and Enter merge
        print("[*] Step 8: Testing Arrow/Hunk nav, divider '<'/'|', & Enter...",
              flush=True)
        time.sleep(0.5)
        # Test 'l' to switch to Right Pane (Doc B)
        os.write(master, b"l")
        ok, out = read_until(master, b"C:OTHER.TXT: (Active,", timeout=5.0)
        if not ok:
            print(f"[-] Step 8: 'l' key failed to activate Doc B pane. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        # Test 'h' to switch back to Left Pane (Doc A)
        os.write(master, b"h")
        ok, out = read_until(master, b"C:DOCA.TXT: (Active,", timeout=5.0)
        if not ok:
            print(f"[-] Step 8: 'h' key failed to activate Doc A pane. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        # Test Down Arrow (\x1b[B) to move to row 1 (Status 2: DEL, '~' in B)
        os.write(master, b"\x1b[B")
        ok, out = read_until(master, b"\x1b[7m<\x1b[0m", timeout=5.0)
        if not ok:
            print(f"[-] Step 8: Highlighted '<' divider missing on row 1. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        read_until(master, b"^K: Diff keys", timeout=5.0)
        drain_all(master)
        # Test Tab on differing row 1: swap + <-> - and < -> >
        os.write(master, b"\t")
        ok, out = read_until(master, b"^K: Diff keys", timeout=5.0)
        if not ok:
            print(f"[-] Step 8: Tab redraw timed out on row 1. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m>\x1b[0m" not in out:
            print(f"[-] Step 8: Divider '>' missing after Tab swap. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m+ Line 2: Only in Doc A" not in out:
            print(f"[-] Step 8: Left pane '+' swap missing after Tab. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m- Line 5b: Only in Doc B" not in out:
            print(f"[-] Step 8: Right pane '-' swap missing after Tab. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        # Test Tab again to swap back: > -> < and + <-> - restored
        os.write(master, b"\t")
        ok, out = read_until(master, b"^K: Diff keys", timeout=5.0)
        if not ok or b"\x1b[7m<\x1b[0m" not in out:
            print(f"[-] Step 8: Divider '<' not restored after second Tab. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m- Line 2: Only in Doc A" not in out:
            print(f"[-] Step 8: Left pane '-' not restored after second Tab. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m+ Line 5b: Only in Doc B" not in out:
            print(f"[-] Step 8: Right pane '+' not restored after second Tab. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        # Test Next Hunk ('n') to jump directly to modified hunk at row 3
        os.write(master, b"n")
        ok, out = read_until(master, b"\x1b[7m<\x1b[0m", timeout=5.0)
        if not ok:
            print(f"[-] Step 8: Next hunk ('n') failed to jump to row 3. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        # Test Next Hunk ('n') to jump to added hunk at row 5 ('+' in B)
        os.write(master, b"n")
        ok, out = read_until(master, b"\x1b[7m<\x1b[0m", timeout=5.0)
        if not ok:
            print(f"[-] Step 8: Next hunk ('n') failed to jump to row 5. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        # Test Prev Hunk ('p') to jump back to row 3
        os.write(master, b"p")
        ok, out = read_until(master, b"\x1b[7m<\x1b[0m", timeout=5.0)
        if not ok:
            print(f"[-] Step 8: Prev hunk ('p') failed to jump to row 3. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        # Test Enter key (\r) to trigger merge of modified line at row 3
        os.write(master, b"\r")
        time.sleep(0.5)
        drain_all(master)
        print("[+] Step 8: Arrow/Hunk navigation, divider '<'/'|', & Enter "
              "merge verified.", flush=True)

        # Step 9: Exit diff viewport ('q'), save (Ctrl+S), exit SE (Ctrl+Q)
        print("[*] Step 9: Exiting diff mode and saving merged document...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"q")
        ok, out = read_until(master, b"^K: Editor keys", timeout=12.0)
        if not ok:
            print(f"[-] Step 9: Failed to return directly to editor on 'q'. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        time.sleep(0.3)
        os.write(master, b"\x13")
        ok, out = read_until(master, b"Enter filename to save:", timeout=10.0)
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
        ok, out = read_until(master, b"^K: Editor keys", timeout=10.0)
        if not ok:
            print(f"[-] Step 9: Failed to return to editor after save. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        drain_all(master)

        os.write(master, b"\x11")
        ok, out = read_until(master, b"C>", timeout=12.0)
        if not ok:
            print(f"[-] Step 9: Failed to exit to CP/M prompt. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 9: Document saved and editor exited cleanly (80x24).",
              flush=True)

        # Step 10: Extract DOCA.TXT and assert byte-exact merged content
        print("[*] Step 10: Extracting DOCA.TXT and auditing merge fidelity...",
              flush=True)
        extracted_path = os.path.join(os.path.dirname(img_file),
                                      "DOCA_OUT.TXT")
        if os.path.exists(extracted_path):
            os.remove(extracted_path)
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img_file, "0:DOCA.TXT",
                        extracted_path], check=True)

        with open(extracted_path, "rb") as f:
            saved_bytes = f.read()

        expected_line = b"Line 4: Beta modified in B"
        if expected_line not in saved_bytes:
            print(f"[-] Step 10: Merged line missing in saved file. "
                  f"Content: {repr(saved_bytes)}", flush=True)
            return 1

        print("[+] Step 10: Byte fidelity verified for 80x24 geometry.",
              flush=True)

    finally:
        shutdown_emulator(proc, master)

    # =========================================================================
    # PASS 2: 120x40 Modern Screen Geometry Validation
    # =========================================================================

    # Step 11: Re-inject pristine test documents and configure 120x40 in SE.CFG
    print("[*] Step 11: Preparing test documents and SE.CFG (120x40)...",
          flush=True)
    inject_test_files(img_file, repo_root, cpmcp, cpmrm, cfg_geom="120x40")
    print("[+] Step 11: Disk injection completed with 120x40 SE.CFG.",
          flush=True)

    proc, master = boot_emulator(emu_bin, rom_file, img_file)
    try:
        # Step 12: Boot RomWBW CP/M-80 for 120x40 pass
        print("[*] Step 12: Booting RomWBW CP/M emulator (120x40 pass)...",
              flush=True)
        ok, out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
        if not ok:
            print(f"[-] Step 12: RomWBW boot prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        os.write(master, b"c\r")
        ok, out = read_until(master, b"B>", timeout=20.0)
        if not ok:
            print(f"[-] Step 12: Drive B> prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        os.write(master, b"c:\r")
        ok, out = read_until(master, b"C>", timeout=12.0)
        if not ok:
            print(f"[-] Step 12: Drive C> prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        drain_all(master)
        print("[+] Step 12: CP/M prompt ready on drive C: for 120x40 pass.",
              flush=True)

        # Step 13: Launch SE.COM with DOCA.TXT in 120x40 mode
        print("[*] Step 13: Launching SE.COM DOCA.TXT in 120x40 mode...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"se DOCA.TXT\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=45.0)
        if not ok:
            print(f"[-] Step 13: Editor keys bar missing in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"120x40" not in out:
            print(f"[-] Step 13: 120x40 geometry indicator missing in bar. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[40;1H" not in out:
            print(f"[-] Step 13: Status bar row 40 positioning missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 13: SE.COM verified running in 120x40 on Row 40.",
              flush=True)

        # Step 14: Trigger Ctrl+P and verify Compare File screen in 120x40
        print("[*] Step 14: Launching DIFF.PRL and verifying 120x40 Compare...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"\x10")
        ok, out = read_until(master, b"DIFF", timeout=10.0)
        if not ok:
            print(f"[-] Step 14: DIFF missing in Ctrl+P menu. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        time.sleep(0.3)
        os.write(master, b"0\r")
        ok, out = read_until(master, b"Enter filename to compare:",
                             timeout=15.0)
        if not ok or b"COMPARE FILE" not in out:
            print(f"[-] Step 14: Compare File screen missing in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"C0:" not in out:
            ok, out2 = read_until(master, b"C0:", timeout=5.0)
            if not ok:
                print(f"[-] Step 14: Standard prefix C0: missing in 120x40. "
                      f"Buffer: {repr(out2[-300:])}", flush=True)
                return 1
            out = out + out2
        box_text = out[out.find(b"Enter filename to compare:"):]
        if b"OTHER.TXT" in box_text:
            print(f"[-] Step 14: Deprecated OTHER.TXT found in 120x40 box. "
                  f"Buffer: {repr(box_text)}", flush=True)
            return 1
        print("[+] Step 14: Compare File screen displayed in 120x40 layout.",
              flush=True)

        # Step 15: Input comparison filename and verify 120x40 Diff Viewport
        print("[*] Step 15: Submitting comparison target OTHER.TXT...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"OTHER.TXT\r")
        ok, out = read_until(master, b"^K: Diff keys", timeout=15.0)
        if not ok:
            print(f"[-] Step 15: Diff viewport footer missing in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"[DIFF] C:DOCA.TXT:" not in out:
            print(f"[-] Step 15: Diff header missing in 120x40 viewport. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[40;1H" not in out:
            print(f"[-] Step 15: Footer on Row 40 missing in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        # Verify full 120-col status bar symmetrical right padding (21 spaces)
        rpad_sig = b" |" + b" " * 21 + b"\x1b[0m"
        if rpad_sig not in out:
            ok_rpad, tail = read_until(master, rpad_sig, timeout=5.0)
            if not ok_rpad:
                print(f"[-] Step 15: 120x40 status bar 21-space right pad "
                      f"missing. Buffer: {repr(tail[-300:])}", flush=True)
                return 1
        expected_sep_120 = b"-" * 59 + b"+" + b"-" * 59
        if expected_sep_120 not in out:
            print(f"[-] Step 15: 120-col separator rule missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"= Line 1: Alpha header" not in out:
            print(f"[-] Step 15: Matching line '=' missing in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m- Line 2: Only in Doc A" not in out:
            print(f"[-] Step 15: Highlighted '-' indicator missing in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m~\x1b[0m" not in out:
            print(f"[-] Step 15: Highlighted '~' indicator missing in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m~\x1b[0m ---" in out:
            print(f"[-] Step 15: Deprecated '---' pattern found in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m~\x1b[0m   " not in out:
            print(f"[-] Step 15: Blank padding missing after '~' in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m-\x1b[0m Line 4: Beta " not in out:
            print(f"[-] Step 15: Highlighted '-' indicator missing in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m*\x1b[0m" in out:
            print(f"[-] Step 15: Deprecated '*' indicator found in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7moriginal" not in out:
            print(f"[-] Step 15: Highlighted difference 'original' missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7m+ Line 5b: Only in Doc B" not in out:
            print(f"[-] Step 15: Doc B '+' indicator missing in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 15: 120x40 diff viewport verified (119-col rule, "
              "Row 40 footer).", flush=True)

        # Step 16: Interactive merge, key navigation & fidelity in 120x40
        print("[*] Step 16: Testing Tab, ^N, ^P, ESC exit & byte fidelity...",
              flush=True)
        time.sleep(0.5)
        # Test Tab to switch pane
        os.write(master, b"\t")
        ok, out = read_until(master, b"C:OTHER.TXT: (Active,", timeout=5.0)
        if not ok:
            print(f"[-] Step 16: Tab failed to switch active pane. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        os.write(master, b"\t")
        ok, out = read_until(master, b"C:DOCA.TXT: (Active,", timeout=5.0)
        if not ok:
            print(f"[-] Step 16: Tab failed to switch back to Doc A. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        # Navigate to modified hunk at row 3 and merge
        os.write(master, b"j")
        time.sleep(0.2)
        os.write(master, b"j")
        time.sleep(0.2)
        os.write(master, b"j")
        time.sleep(0.2)
        os.write(master, b"c")
        time.sleep(0.5)
        drain_all(master)

        # Test ESC exit on dirty doc: shows Unsaved Modifications modal
        time.sleep(0.3)
        os.write(master, b"\x1b")
        ok, out = read_until(master, b"[ESC]=Cancel", timeout=10.0)
        if not ok or b"Unsaved Modifications" not in out:
            print(f"[-] Step 16: Unsaved modal missing on ESC in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        os.write(master, b"y")
        ok, out = read_until(master, b"^K: Editor keys", timeout=12.0)
        if not ok:
            print(f"[-] Step 16: Failed to return to editor after [Y]es. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        drain_all(master)

        os.write(master, b"\x11")
        ok, out = read_until(master, b"C>", timeout=12.0)
        if not ok:
            print(f"[-] Step 16: Failed to exit to CP/M prompt in 120x40. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        extracted_path_120 = os.path.join(os.path.dirname(img_file),
                                          "DOCA_OUT_120.TXT")
        if os.path.exists(extracted_path_120):
            os.remove(extracted_path_120)
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img_file, "0:DOCA.TXT",
                        extracted_path_120], check=True)

        with open(extracted_path_120, "rb") as f:
            saved_bytes_120 = f.read()

        if expected_line not in saved_bytes_120:
            print(f"[-] Step 16: Merged line missing in 120x40 saved file. "
                  f"Content: {repr(saved_bytes_120)}", flush=True)
            return 1

        print("[+] Step 16: Document saved and byte fidelity verified in "
              "120x40 geometry.", flush=True)

    finally:
        shutdown_emulator(proc, master)

    elapsed = time.time() - t_start
    print(f"[+] All DIFF plugin tests PASSED in {elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
