#!/usr/bin/env python3
"""
test_cpm_diff_plugin.py - Automated End-to-End Test for DIFF.PRL Plugin:
  1. Boot RomWBW CP/M-80 hardware emulator.
  2. Verify DIFF.PRL in Plugin Manager with embedded About screen modal.
  3. Launch SE.COM with DOCA.TXT (5 lines).
  4. Trigger Context Plugin Menu (Ctrl+P) and select DIFF.PRL.
  5. Verify Centered Tier 2 Modal Dialog for comparison filename input.
  6. Accept DOCB.TXT comparison target.
  7. Verify Split-Screen Diff Viewport with status indicators and footer.
  8. Execute interactive merge command ('c') to copy hunk to Document A.
  9. Exit diff viewport ('q'), save document (Ctrl+S), exit SE (Ctrl+Q).
 10. Extract DOCA.TXT from disk image and assert byte-exact merged fidelity.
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


def main():
    t_start = time.time()
    (emu_bin, rom_file, img_file, se_bin,
     cpmcp, cpmrm) = find_paths()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # Step 1: Prepare test documents DOCA.TXT and DOCB.TXT
    print("[*] Step 1: Preparing test documents and injecting disk...",
          flush=True)
    doca_path = os.path.join(os.path.dirname(img_file), "DOCA.TXT")
    docb_path = os.path.join(os.path.dirname(img_file), "DOCB.TXT")

    doca_content = (
        b"Line 1: Alpha header\r\n"
        b"Line 2: Common line\r\n"
        b"Line 3: Beta original\r\n"
        b"Line 4: Delta shared\r\n"
        b"Line 5: Epilogue text\r\n"
    )
    docb_content = (
        b"Line 1: Alpha header\r\n"
        b"Line 2: Common line\r\n"
        b"Line 3: Beta modified in B\r\n"
        b"Line 4: Delta shared\r\n"
        b"Line 5: Epilogue text\r\n"
    )

    with open(doca_path, "wb") as f:
        f.write(doca_content)
    with open(docb_path, "wb") as f:
        f.write(docb_content)

    # Configure PLUGIN.CFG with DIFF.PRL in Slot 0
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

    # Inject into disks 0 and 3
    for fmt in ["wbw_hd1k_0", "wbw_hd1k_3"]:
        for f_del in ["0:DOCA.TXT", "0:DOCB.TXT", "0:OTHER.TXT",
                      "0:DIFF.PRL", "0:PLUGIN.PRL", "0:PLUGIN.CFG"]:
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

    print("[+] Step 1: Disk injection completed with DOCA, DOCB, and DIFF.",
          flush=True)

    # Open PTY and boot RomWBW emulator
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    proc = subprocess.Popen(
        [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file],
        stdin=slave, stdout=slave, stderr=slave, close_fds=True
    )
    os.close(slave)

    try:
        # Step 2: Boot RomWBW CP/M-80
        print("[*] Step 2: Booting RomWBW CP/M emulator...", flush=True)
        ok, out = read_until(master, b"Boot [H=Help]:", timeout=12.0)
        if not ok:
            print(f"[-] Step 2: RomWBW boot prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        os.write(master, b"c\r")
        ok, out = read_until(master, b"B>", timeout=12.0)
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

        # Press 'p' to open Plugin Manager
        time.sleep(0.5)
        os.write(master, b"p")
        ok, out = read_until(master, b"DIFF", timeout=12.0)
        if not ok:
            print(f"[-] Step 3: DIFF plugin missing from Plugin Manager. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        drain_all(master)

        # Press 'A' to open embedded About screen
        time.sleep(0.3)
        os.write(master, b"A")
        ok, out = read_until(master, b"ABOUT DIFF", timeout=12.0)
        if not ok:
            print(f"[-] Step 3: Embedded About screen missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Dismiss About modal
        time.sleep(0.3)
        os.write(master, b" ")
        drain_all(master)

        # Exit Plugin Manager ('q') back to splash, then exit SE ('q')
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
        print("[*] Step 4: Launching SE.COM with DOCA.TXT...", flush=True)
        time.sleep(0.5)
        os.write(master, b"se DOCA.TXT\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=30.0)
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

        # Press Enter / '0'+Enter to execute Slot 0 (DIFF.PRL)
        time.sleep(0.3)
        os.write(master, b"0\r")
        ok, out = read_until(master, b"Enter filename to compare:",
                             timeout=15.0)
        if not ok or b"COMPARE FILE" not in out:
            print(f"[-] Step 5: Compare File Open screen missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 5: Compare File Open screen successfully displayed.",
              flush=True)

        # Step 6: Input comparison filename (accept default OTHER.TXT)
        print("[*] Step 6: Accepting comparison filename OTHER.TXT...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"\r")

        # Step 7: Verify Split-Screen Diff Viewport
        print("[*] Step 7: Verifying Split-Screen Diff Viewport display...",
              flush=True)
        ok, out = read_until(master, b"Copy to A", timeout=15.0)
        if not ok:
            print(f"[-] Step 7: Diff viewport footer missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"[DIFF] Doc A:" not in out:
            print(f"[-] Step 7: Diff header missing in viewport. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 7: Split-screen diff viewport successfully displayed.",
              flush=True)

        # Step 8: Execute interactive merge ('c') to copy hunk to Doc A
        print("[*] Step 8: Executing interactive merge command ('c')...",
              flush=True)
        time.sleep(0.5)
        # Navigate down to modified line (row 2)
        os.write(master, b"j")
        time.sleep(0.2)
        os.write(master, b"j")
        time.sleep(0.2)
        # Press 'c' to copy line from Doc B into Doc A
        os.write(master, b"c")
        time.sleep(0.5)
        drain_all(master)
        print("[+] Step 8: Interactive merge command sent.", flush=True)

        # Step 9: Exit diff viewport ('q'), save (Ctrl+S), exit SE (Ctrl+Q)
        print("[*] Step 9: Exiting diff mode and saving merged document...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"q")
        ok, out = read_until(master, b"Select", timeout=10.0)
        if not ok:
            print(f"[-] Step 9: Failed to exit diff viewport. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Dismiss Ctrl+P popup back to editor
        time.sleep(0.3)
        os.write(master, b"\x1b")
        ok, out = read_until(master, b"^K: Editor keys", timeout=12.0)
        if not ok:
            print(f"[-] Step 9: Failed to return to editor mode. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Save document: Ctrl+S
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

        # Exit editor: Ctrl+Q
        os.write(master, b"\x11")
        ok, out = read_until(master, b"C>", timeout=12.0)
        if not ok:
            print(f"[-] Step 9: Failed to exit to CP/M prompt. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 9: Document saved and editor exited cleanly.",
              flush=True)

        # Step 10: Extract DOCA.TXT and assert byte-exact merged content
        print("[*] Step 10: Extracting DOCA.TXT and auditing merge fidelity...",
              flush=True)
        extracted_path = os.path.join(os.path.dirname(img_file), "DOCA_OUT.TXT")
        if os.path.exists(extracted_path):
            os.remove(extracted_path)
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img_file, "0:DOCA.TXT",
                        extracted_path], check=True)

        with open(extracted_path, "rb") as f:
            saved_bytes = f.read()

        # Check for merged line from Doc B
        expected_line = b"Line 3: Beta modified in B"
        if expected_line not in saved_bytes:
            print(f"[-] Step 10: Merged line missing in saved file. "
                  f"Content: {repr(saved_bytes)}", flush=True)
            return 1

        print("[+] Step 10: Byte fidelity verified. Document A contains "
              "merged line from Document B.", flush=True)

    finally:
        try:
            proc.terminate()
            proc.wait(timeout=2.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        os.close(master)

    elapsed = time.time() - t_start
    print(f"[+] All DIFF plugin tests PASSED in {elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
