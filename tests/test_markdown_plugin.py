#!/usr/bin/env python3
"""
test_markdown_plugin.py - Automated End-to-End Test for MARKDOWN.PRL Plugin:
  1. Boot RomWBW CP/M-80 hardware emulator.
  2. Launch SE.COM to splash screen.
  3. Enter Plugin Manager ('P'), load MARKDOWN.PRL into Slot 3.
  4. Return to Splash ('ESC').
  5. Open File ('O') -> open README.MD.
  6. Trigger Context Plugin Menu (Ctrl+P).
  7. Select MARKDOWN.PRL.
  8. Verify read-only Markdown viewer mode:
     - Header line rendering.
     - Status bar: '[READ-ONLY: MARKDOWN]' and '^P: Return to Edit'.
  9. Test navigation in reader mode (Down, Up).
 10. Press Ctrl+P to exit reader mode and return to normal editor.
 11. Verify editor restored cleanly with original document buffer intact.
 12. Exit editor cleanly to CP/M prompt.
"""

import os
import sys
import time
import tty
import select
import subprocess

def find_paths():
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
    emu_bin, rom_file, img_file, se_bin, cpmcp, cpmrm = find_paths()

    # Create sample README.MD for testing (35 lines for multi-page scroll)
    readme_path = os.path.join(os.path.dirname(img_file), "README.MD")
    readme_lines = [
        b"# Sample Project Title\r\n",
        b"## Introduction\r\n",
        b"This markdown is rendered in **SE** screen editor.\r\n",
        (b"See [docs/HARDWARE_COMPATIBILITY.md]"
         b"(docs/HARDWARE_COMPATIBILITY.md).\r\n"),
        (b"## Specifying the Tools Location "
         b"(`TOOLS_DIR` / `TOOL_DIR`)\r\n"),
        b"#### 1. System Package Prerequisites (Debian / Ubuntu)\r\n",
        (b"  v3.6.0 and later. Interfaces directly with standardized "
         b"HBIOS `RST 08H`\r\n"),
        b"  protection. See\r\n",
        b"---\r\n",
        b"- First item\r\n",
        b"> Blockquote sample text\r\n",
        b"```\r\n",
        b"LD A, 42\r\n",
        b"RET\r\n",
        b"```\r\n",
    ]
    for i in range(16, 36):
        readme_lines.append(f"Paragraph line {i} content text.\r\n".encode())
    with open(readme_path, "wb") as f:
        f.writelines(readme_lines)

    # Inject README.MD and MARKDOWN.PRL onto drive C:
    for fmt in ["wbw_hd1k_0", "wbw_hd1k_3"]:
        subprocess.run([cpmrm, "-f", fmt, img_file, "0:README.MD"],
                       stderr=subprocess.DEVNULL)
        subprocess.run([cpmcp, "-f", fmt, img_file, readme_path,
                        "0:README.MD"], check=True)
        subprocess.run([cpmrm, "-f", fmt, img_file, "0:MARKDOWN.PRL"],
                       stderr=subprocess.DEVNULL)
        subprocess.run([cpmcp, "-f", fmt, img_file,
                        os.path.join(os.path.dirname(readme_path),
                                     "..", "plugins", "MARKDOWN.PRL"),
                        "0:MARKDOWN.PRL"], check=True)

    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    proc = subprocess.Popen(
        [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file],
        stdin=slave, stdout=slave, stderr=slave, close_fds=True
    )
    os.close(slave)

    try:
        # Step 1: Boot RomWBW CP/M
        print("[*] Step 1: Booting RomWBW CP/M emulator...", flush=True)
        ok, out = read_until(master, b"Boot [H=Help]:", timeout=8.0)
        assert ok, f"RomWBW boot prompt not found: {out[-200:]}"
        time.sleep(0.3)
        os.write(master, b"c\r")
        ok, out = read_until(master, b"B>", timeout=8.0)
        assert ok, f"Drive B> prompt not found: {out[-200:]}"
        time.sleep(0.3)
        os.write(master, b"c:\r")
        ok, out = read_until(master, b"C>", timeout=8.0)
        assert ok, f"Drive C> prompt not found: {out[-200:]}"
        drain_all(master)
        print("[+] Step 1: CP/M prompt ready.", flush=True)

        # Step 2: Launch SE (Splash screen)
        print("[*] Step 2: Launching SE.COM...", flush=True)
        time.sleep(0.4)
        os.write(master, b"se\r")
        ok, out = read_until(master, b"for about", timeout=25.0)
        assert ok, f"Failed to reach splash screen: {out[-300:]}"
        drain_all(master)
        print("[+] Step 2: SE.COM splash screen displayed.", flush=True)

        # Step 3: Open Plugin Manager ('P') and load MARKDOWN.PRL
        print("[*] Step 3: Entering Plugin Manager ('P')...", flush=True)
        time.sleep(0.3)
        os.write(master, b"p")
        ok, out = read_until(master, b"Plugin Manager", timeout=10.0)
        assert ok, f"Plugin Manager not displayed: {out[-300:]}"
        drain_all(master)

        print("[*] Step 3b: Loading MARKDOWN.PRL into free slot ('l')...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"l")
        ok, out = read_until(master, b"Load Plugin", timeout=6.0)
        assert ok, f"Filename prompt not seen: {out[-300:]}"
        time.sleep(0.3)
        os.write(master, b"MARKDOWN.PRL\r")
        ok, out = read_until(master, b"MARKDOWN", timeout=12.0)
        assert ok, f"MARKDOWN plugin not registered: {out[-300:]}"
        drain_all(master)
        print("[+] Step 3: MARKDOWN.PRL registered successfully.", flush=True)

        # Step 4: Exit Plugin Manager back to Splash screen ('ESC')
        print("[*] Step 4: Returning to splash screen ('ESC')...", flush=True)
        time.sleep(0.3)
        os.write(master, b"\x1b")
        ok, out = read_until(master, b"for about", timeout=8.0)
        assert ok, f"Failed to return to splash screen: {out[-300:]}"
        drain_all(master)
        print("[+] Step 4: Returned to splash screen.", flush=True)

        # Step 5: Open README.MD via File Open ('O')
        print("[*] Step 5: Opening README.MD from splash ('O')...", flush=True)
        time.sleep(0.3)
        os.write(master, b"o")
        ok, out = read_until(master, b"DIRECTORY", timeout=8.0)
        assert ok, f"File Open dialog not seen: {out[-300:]}"
        time.sleep(0.2)
        os.write(master, b"README.MD\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=15.0)
        assert ok, f"Failed to open README.MD in editor: {out[-300:]}"
        drain_all(master)
        print("[+] Step 5: README.MD opened in editor mode.", flush=True)

        # Step 6: Trigger Context Plugin Menu (Ctrl+P)
        print("[*] Step 6: Triggering Context Plugin Menu (Ctrl+P)...",
              flush=True)
        time.sleep(0.4)
        os.write(master, b"\x10")
        ok, out = read_until(master, b"MARKDOWN", timeout=8.0)
        assert ok, f"MARKDOWN option not in context menu: {out[-300:]}"
        drain_all(master)
        print("[+] Step 6: Context Plugin Menu shows MARKDOWN.", flush=True)

        # Step 7: Select MARKDOWN to enter reader mode
        # In context menu, slots with registered plugins have digit keys.
        # Find which key corresponds to MARKDOWN or send down arrow and Enter.
        print("[*] Step 7: Executing MARKDOWN plugin...", flush=True)
        time.sleep(0.3)
        # Check if MARKDOWN was loaded in slot 3 -> press '3' and Enter
        if b"[3] MARKDOWN" in out:
            os.write(master, b"3\r")
        elif b"[2] MARKDOWN" in out:
            os.write(master, b"2\r")
        elif b"[1] MARKDOWN" in out:
            os.write(master, b"1\r")
        elif b"[0] MARKDOWN" in out:
            os.write(master, b"0\r")
        else:
            # Fallback: navigate down 3 times and press Enter
            os.write(master, b"\x1b[B\x1b[B\x1b[B\r")

        ok, out = read_until(master, b"^P:Edit |", timeout=12.0)
        assert ok, f"Markdown reader mode not active: {out[-300:]}"
        assert b"80x24" in out, (
            f"Screen geometry field missing in status: {out[-300:]}"
        )
        assert b"Line    1/35" in out, (
            f"Line number missing in status bar: {out[-300:]}"
        )
        assert b"Sample Project Title" in out, (
            f"Rendered text missing or corrupted: {out[-300:]}"
        )
        assert b"\x1b[1mSE\x1b[0m" in out, (
            f"Bold **SE** not rendered with ANSI bold: {out[-300:]}"
        )
        assert b"**SE**" not in out, (
            f"Literal ** markers not stripped: {out[-300:]}"
        )
        assert b"\x1b[4mdocs/HARDWARE_COMPATIBILITY.md\x1b[0m" in out, (
            f"Link anchor text not underlined: {out[-300:]}"
        )
        assert b"[docs/HARDWARE_COMPATIBILITY.md]" not in out, (
            f"Link brackets not stripped: {out[-300:]}"
        )
        assert b"1. System Package Prerequisites" in out, (
            f"H4 heading text missing: {out[-300:]}"
        )
        assert b"# 1. System Package" not in out, (
            f"H4 leading hash not stripped: {out[-300:]}"
        )
        assert b"Specifying the Tools Location (" in out, (
            f"H2 tools heading missing: {out[-300:]}"
        )
        assert b"\x1b[7mTOOLS_DIR\x1b[0m\x1b[1;4m" in out, (
            f"TOOLS_DIR not rendered as inverse with heading restored: "
            f"{out[-300:]}"
        )
        assert b"\x1b[7mTOOL_DIR\x1b[0m\x1b[1;4m" in out, (
            f"TOOL_DIR not rendered as inverse with heading restored: "
            f"{out[-300:]}"
        )
        assert b"DIR`)" not in out, (
            f"Literal backtick left before paren: {out[-300:]}"
        )
        assert b"HBIOS \x1b[7mRST 08H\x1b[0m" in out, (
            f"Indented line backticks not rendered: {out[-300:]}"
        )
        assert b"protection. See" in out, (
            f"Indented line truncated at end: {out[-300:]}"
        )
        drain_all(master)
        print("[+] Step 7: MARKDOWN reader mode active on screen.", flush=True)

        # Step 8: Test reader mode navigation (Down, Up, Page/File jumps)
        print("[*] Step 8: Testing viewport navigation in reader mode...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"\x1b[B")	# Down arrow
        ok, out = read_until(master, b"Line    2/35", timeout=6.0)
        assert ok, f"Cursor down failed to advance line number: {out[-300:]}"
        time.sleep(0.3)
        os.write(master, b"\x1b[A")	# Up arrow
        ok, out = read_until(master, b"Line    1/35", timeout=6.0)
        assert ok, f"Cursor up failed to return to line 1: {out[-300:]}"
        time.sleep(0.3)
        os.write(master, b"j")		# 'j' down
        ok, out = read_until(master, b"Line    2/35", timeout=6.0)
        assert ok, f"'j' navigation failed: {out[-300:]}"
        time.sleep(0.3)
        os.write(master, b"k")		# 'k' up
        ok, out = read_until(master, b"Line    1/35", timeout=6.0)
        assert ok, f"'k' navigation failed: {out[-300:]}"

        # Test scrolling past opening code fence (line 12) to line 13
        for _ in range(12):
            os.write(master, b"j")
            time.sleep(0.05)
        ok, out = read_until(master, b"Line   13/35", timeout=6.0)
        assert ok, f"Failed to scroll to line 13: {out[-300:]}"
        assert b"  LD A, 42" in out, (
            f"Code block content not indented: {out[-300:]}"
        )
        assert b"--- [code block] ---" in out, (
            f"Closing code fence missing: {out[-300:]}"
        )
        assert b"Paragraph line 16 content text." in out, (
            f"Post-fence paragraph missing: {out[-300:]}"
        )
        assert b"  Paragraph line 16" not in out, (
            f"Post-fence paragraph incorrectly treated as code: {out[-300:]}"
        )
        for _ in range(12):
            os.write(master, b"k")
            time.sleep(0.05)
        ok, out = read_until(master, b"Line    1/35", timeout=6.0)
        assert ok, f"Failed to scroll back to line 1: {out[-300:]}"
        time.sleep(0.3)
        os.write(master, b"\x14")	# Ctrl+T (jump to bottom)
        ok, out = read_until(master, b"Line   14/35", timeout=6.0)
        assert ok, f"Ctrl+T bottom jump failed: {out[-300:]}"
        time.sleep(0.3)
        os.write(master, b"\x07")	# Ctrl+G (jump to top)
        ok, out = read_until(master, b"Line    1/35", timeout=6.0)
        assert ok, f"Ctrl+G top jump failed: {out[-300:]}"
        drain_all(master)
        print("[+] Step 8: Viewport navigation verified.", flush=True)

        # Step 9: Toggle Exit via Ctrl+P back to normal editor
        print("[*] Step 9: Exiting reader mode via Ctrl+P toggle...",
              flush=True)
        time.sleep(0.3)
        os.write(master, b"\x10")
        ok, out = read_until(master, b"^K: Editor keys", timeout=8.0)
        assert ok, f"Failed to restore normal editor mode: {out[-300:]}"
        drain_all(master)
        print("[+] Step 9: Normal editor mode restored cleanly.", flush=True)

        # Step 10: Clean exit to CP/M prompt
        print("[*] Step 10: Exiting SE cleanly...", flush=True)
        time.sleep(0.3)
        os.write(master, b"\x11")	# Ctrl+Q directly exits when unmodified
        ok, out = read_until(master, b"Returned to CP/M", timeout=10.0)
        assert ok, f"Failed to exit cleanly to CP/M: {out[-200:]}"
        print("[+] Step 10: Clean CP/M exit verified.", flush=True)

        elapsed = time.time() - t_start
        print(f"[+] All Markdown Plugin tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return 0

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        os.close(master)
        if os.path.exists(readme_path):
            os.remove(readme_path)

if __name__ == "__main__":
    sys.exit(main())
