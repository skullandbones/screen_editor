#!/usr/bin/env python3
"""
test_markdown_plugin.py - Automated End-to-End Test for MARKDOWN.PRL Plugin:
  1. Boot RomWBW CP/M-80 hardware emulator.
  2. Launch SE.COM directly with README.MD.
  3. Trigger Context Plugin Menu (Ctrl+P).
  4. Execute MARKDOWN.PRL and verify reader mode:
     - 5-field status bar with '#' rendered screen marker.
     - Header line, bold, underline link, inline code, and backticks.
  5. Test viewport navigation (j/k, arrows, code fence scroll, Ctrl+G/Ctrl+T).
  6. Test Ctrl+K interactive help screen modal and dismissal.
  7. Test Ctrl+S save rendered text file dialog and file generation.
  8. Exit reader mode ('q') and verify editor restored cleanly.
  9. Exit SE cleanly to CP/M prompt.
 10. Verify saved README.TXT via CP/M TYPE and reopening in SE.COM.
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
    sec_bin = os.path.join(repo_root, "SEC.COM")
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )

    return (emu_bin, rom_file, img_file, se_bin, sec_bin,
            cpmcp_bin, cpmrm_bin)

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
    if "--linux" in sys.argv:
        from test_linux_markdown_plugin import run_conformance_suite
        return run_conformance_suite()

    t_start = time.time()
    use_sec = "--sec" in sys.argv
    (emu_bin, rom_file, img_file, se_bin, sec_bin,
     cpmcp, cpmrm) = find_paths()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    target_name = "SEC.COM" if use_sec else "SE.COM"
    target_bin = sec_bin if use_sec else se_bin
    target_cmd = b"sec" if use_sec else b"se"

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
    for i in range(16, 32):
        readme_lines.append(f"Paragraph line {i} content text.\r\n".encode())
    readme_lines.extend([
        b"| Option | Description |\r\n",
        b"|---|---|\r\n",
        (b"| --tools-dir <dir> | Retro tools path "
         b"(or TOOLS_DIR environment var). |\r\n"),
        (b"| --steps <N> | Number of random chaos actions "
         b"to send (default: 100). |\r\n"),
    ])
    with open(readme_path, "wb") as f:
        f.writelines(readme_lines)

    md_prl = os.path.join(repo_root, "plugins", "MARKDOWN.PRL")
    plug_prl = os.path.join(repo_root, "plugins", "PLUGIN.PRL")
    plug_cfg = os.path.join(repo_root, "plugins", "PLUGIN.CFG")

    # Inject README.MD, target binary, MARKDOWN.PRL, PLUGIN.PRL, PLUGIN.CFG
    for fmt in ["wbw_hd1k_0", "wbw_hd1k_3"]:
        for f_del in ["0:README.MD", "0:README.TXT", "0:SE.COM", "0:SEC.COM",
                      "0:MARKDOWN.PRL", "0:PLUGIN.PRL", "0:PLUGIN.CFG"]:
            subprocess.run([cpmrm, "-f", fmt, img_file, f_del],
                           stderr=subprocess.DEVNULL)
        subprocess.run([cpmcp, "-f", fmt, img_file, readme_path,
                        "0:README.MD"], check=True)
        subprocess.run([cpmcp, "-f", fmt, img_file, target_bin,
                        f"0:{target_name}"], check=True)
        subprocess.run([cpmcp, "-f", fmt, img_file, md_prl,
                        "0:MARKDOWN.PRL"], check=True)
        subprocess.run([cpmcp, "-f", fmt, img_file, plug_prl,
                        "0:PLUGIN.PRL"], check=True)
        subprocess.run([cpmcp, "-f", fmt, img_file, plug_cfg,
                        "0:PLUGIN.CFG"], check=True)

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
        ok, out = read_until(master, b"Boot [H=Help]:", timeout=12.0)
        if not ok:
            print(f"[-] Step 1: RomWBW boot prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        os.write(master, b"c\r")
        ok, out = read_until(master, b"B>", timeout=12.0)
        if not ok:
            print(f"[-] Step 1: Drive B> prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        os.write(master, b"c:\r")
        ok, out = read_until(master, b"C>", timeout=12.0)
        if not ok:
            print(f"[-] Step 1: Drive C> prompt missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.5)
        drain_all(master)
        print("[+] Step 1: CP/M prompt ready on drive C:.", flush=True)

        # Step 2: Launch target with README.MD directly
        print(f"[*] Step 2: Launching {target_name} with README.MD...",
              flush=True)
        time.sleep(0.5)
        os.write(master, target_cmd + b" README.MD\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=45.0)
        if not ok:
            print(f"[-] Step 2: Failed to open README.MD in editor. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 2: README.MD loaded into editor mode.", flush=True)

        # Step 3: Trigger Context Plugin Menu (Ctrl+P)
        print("[*] Step 3: Triggering Context Plugin Menu (Ctrl+P)...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"\x10")
        ok, out = read_until(master, b"MARKDOWN", timeout=12.0)
        if not ok:
            print(f"[-] Step 3: MARKDOWN option missing in menu. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 3: Context Plugin Menu shows MARKDOWN.", flush=True)

        # Step 4: Execute MARKDOWN plugin and verify reader mode
        print("[*] Step 4: Executing MARKDOWN plugin ('3')...", flush=True)
        time.sleep(0.5)
        os.write(master, b"3\r")
        ok, out = read_until(master, b"Col 0   |", timeout=15.0)
        if not ok:
            print(f"[-] Step 4: Markdown reader mode not active. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"80x24" not in out:
            print(f"[-] Step 4: Geometry 80x24 missing in status bar. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"README.MD#" not in out:
            print(f"[-] Step 4: Rendered '#' marker missing in filename. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"CP/M " not in out:
            print(f"[-] Step 4: CP/M format field missing in status bar. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Line    1/35   Col 0" not in out:
            print(f"[-] Step 4: Line/Col field missing in status bar. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Sample Project Title" not in out:
            print(f"[-] Step 4: Rendered title missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[1mSE\x1b[0m" not in out:
            print(f"[-] Step 4: Bold **SE** not rendered with ANSI bold. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"**SE**" in out:
            print(f"[-] Step 4: Literal ** markers not stripped. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[4mdocs/HARDWARE_COMPATIBILITY.md\x1b[0m" not in out:
            print(f"[-] Step 4: Link anchor text not underlined. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"[docs/HARDWARE_COMPATIBILITY.md]" in out:
            print(f"[-] Step 4: Link brackets not stripped. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"1. System Package Prerequisites" not in out:
            print(f"[-] Step 4: H4 heading text missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"# 1. System Package" in out:
            print(f"[-] Step 4: H4 leading hash not stripped. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Specifying the Tools Location (" not in out:
            print(f"[-] Step 4: H2 tools heading missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7mTOOLS_DIR\x1b[0m\x1b[1;4m" not in out:
            print(f"[-] Step 4: TOOLS_DIR inverse/underline missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[7mTOOL_DIR\x1b[0m\x1b[1;4m" not in out:
            print(f"[-] Step 4: TOOL_DIR inverse/underline missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"DIR`)" in out:
            print(f"[-] Step 4: Literal backtick left before paren. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"HBIOS \x1b[7mRST 08H\x1b[0m" not in out:
            print(f"[-] Step 4: Indented line backticks not rendered. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"protection. See" not in out:
            print(f"[-] Step 4: Indented line truncated at end. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 4: MARKDOWN reader mode and status bar verified.",
              flush=True)

        # Step 5: Test navigation (Down, Up, Page/File jumps, Home/End)
        print("[*] Step 5: Testing viewport navigation in reader mode...",
              flush=True)
        time.sleep(0.4)
        os.write(master, b"\x1b[B")     # Down arrow
        ok, out = read_until(master, b"Line    2/35", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: Down arrow failed to advance line. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        os.write(master, b"\x1b[A")     # Up arrow
        ok, out = read_until(master, b"Line    1/35", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: Up arrow failed to return to line 1. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test Enter key to scroll down
        time.sleep(0.4)
        os.write(master, b"\r")         # Enter = scroll down 1 line
        ok, out = read_until(master, b"Line    2/35", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: Enter key failed to advance line. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Verify extra keys j, k, space, backspace do not cause moves
        time.sleep(0.2)
        os.write(master, b"j")
        time.sleep(0.2)
        os.write(master, b"k")
        time.sleep(0.2)
        os.write(master, b" ")
        time.sleep(0.2)
        os.write(master, b"\x08")
        time.sleep(0.3)
        drain_all(master, quiet_time=0.2)
        os.write(master, b"\x1b[A")     # Up arrow back to line 1
        ok, out = read_until(master, b"Line    1/35", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: Extra keys caused unexpected move. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test scrolling past opening code fence (line 12) via Down Arrow
        for _ in range(12):
            os.write(master, b"\x1b[B")
            time.sleep(0.05)
        ok, out = read_until(master, b"Line   13/35", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: Failed to scroll to line 13. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"  LD A, 42" not in out:
            print(f"[-] Step 5: Code block content not indented. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"--- [code block] ---" not in out:
            print(f"[-] Step 5: Closing code fence missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Paragraph line 16 content text." not in out:
            print(f"[-] Step 5: Post-fence paragraph missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"  Paragraph line 16" in out:
            print(f"[-] Step 5: Post-fence text wrongly indented. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test Ctrl+End (bottom of file) and Ctrl+Home (top of file)
        time.sleep(0.4)
        os.write(master, b"\x07")       # Ctrl+G (jump to bottom)
        ok, out = read_until(master, b"Line   14/35", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: Ctrl+G bottom jump failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        os.write(master, b"\x14")       # Ctrl+T (jump to top)
        ok, out = read_until(master, b"Line    1/35", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: Ctrl+T top jump failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test ANSI Ctrl+Home / Ctrl+End sequences
        time.sleep(0.4)
        os.write(master, b"\x1b[1;5F")  # Ctrl+End
        ok, out = read_until(master, b"Line   14/35", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: ESC [ 1 ; 5 F Ctrl+End jump failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        os.write(master, b"\x1b[1;5H")  # Ctrl+Home
        ok, out = read_until(master, b"Line    1/35", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: ESC [ 1 ; 5 H Ctrl+Home jump failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test Home and End per-line column panning
        time.sleep(0.4)
        os.write(master, b"\x1b[F")     # End key (per-line: pan to Col 40)
        ok, out = read_until(master, b"Col 40  |", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: End key per-line pan failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        os.write(master, b"\x1b[H")     # Home key (per-line: pan to Col 0)
        ok, out = read_until(master, b"Col 0   |", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: Home key per-line pan failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test Ctrl+E and Ctrl+A shortcuts for End and Home
        time.sleep(0.4)
        os.write(master, b"\x05")       # Ctrl+E (End of line)
        ok, out = read_until(master, b"Col 40  |", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: Ctrl+E End of line failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        os.write(master, b"\x01")       # Ctrl+A (Start of line)
        ok, out = read_until(master, b"Col 0   |", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: Ctrl+A Start of line failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        # Test Ctrl+V (Page Down) and Ctrl+U (Page Up)
        time.sleep(0.4)
        os.write(master, b"\x16")       # Ctrl+V (Page Down)
        ok, out = read_until(master, b"Line   14/35", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: Ctrl+V Page Down failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        os.write(master, b"\x15")       # Ctrl+U (Page Up)
        ok, out = read_until(master, b"Line    1/35", timeout=8.0)
        if not ok:
            print(f"[-] Step 5: Ctrl+U Page Up failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1

        drain_all(master)
        print("[+] Step 5: Viewport navigation verified.", flush=True)

        # Step 6: Test Ctrl+K Help Screen
        print("[*] Step 6: Testing Ctrl+K Help screen...", flush=True)
        time.sleep(0.4)
        os.write(master, b"\x0b")       # Ctrl+K
        ok, out = read_until(master, b"Press any key to continue", timeout=8.0)
        if not ok:
            print(f"[-] Step 6: Ctrl+K help screen not displayed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"MARKDOWN VIEWER KEYS" not in out:
            print(f"[-] Step 6: Help header missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Save rendered text file" not in out:
            print(f"[-] Step 6: Help content missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Ctrl+U / PgUp" not in out or b"Ctrl+V / PgDn" not in out:
            print(f"[-] Step 6: Page keys missing in help. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Ctrl+A / Home" not in out or b"Ctrl+E / End" not in out:
            print(f"[-] Step 6: Line keys missing in help. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Ctrl+T / ^Home" not in out or b"Ctrl+G / ^End" not in out:
            print(f"[-] Step 6: File jump keys missing in help. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        os.write(master, b" ")          # Dismiss help screen with space
        ok, out = read_until(master, b"Col 0   |", timeout=8.0)
        if not ok:
            print(f"[-] Step 6: Failed to restore viewer after help. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 6: Ctrl+K Help screen verified.", flush=True)

        # Step 7: Test Ctrl+S Save Rendered Screen (Canonical Save File UI)
        print("[*] Step 7: Testing Ctrl+S Save rendered text...", flush=True)
        time.sleep(0.4)
        os.write(master, b"\x13")       # Ctrl+S
        ok, out = read_until(master, b"SAVE FILE (DIRECTORY", timeout=8.0)
        if not ok:
            print(f"[-] Step 7: Save File screen not displayed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        ok_fn, out_fn = read_until(master, b"README.TXT", timeout=8.0)
        if not ok_fn:
            print(f"[-] Step 7: Default save filename missing. "
                  f"Buffer: {repr(out_fn[-300:])}", flush=True)
            return 1
        drain_all(master, quiet_time=0.2)
        time.sleep(0.4)
        os.write(master, b"\r")         # Press Enter to confirm save
        ok, out = read_until(master, b"^K: Help screen", timeout=15.0)
        if not ok:
            print(f"[-] Step 7: Viewer not restored after save. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        ok, out2 = read_until(master, b"Col 0   |", timeout=8.0)
        if not ok:
            print(f"[-] Step 7: Status bar missing after save. "
                  f"Buffer: {repr(out2[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        drain_all(master, quiet_time=0.2)
        print("[+] Step 7: Rendered text saved to README.TXT.", flush=True)

        # Step 8: Toggle Exit via 'q' back to normal editor
        print("[*] Step 8: Exiting reader mode via 'q'...", flush=True)
        time.sleep(0.4)
        os.write(master, b"q")
        ok, out = read_until(master, b"^K: Editor keys", timeout=10.0)
        if not ok:
            print(f"[-] Step 8: Failed to restore normal editor mode. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 8: Normal editor mode restored cleanly.", flush=True)

        # Step 9: Clean exit to CP/M prompt
        print("[*] Step 9: Exiting SE cleanly via Ctrl+Q...", flush=True)
        time.sleep(0.4)
        os.write(master, b"\x11")       # Ctrl+Q directly exits when unmodified
        ok, out = read_until(master, b"Returned to CP/M", timeout=10.0)
        if not ok:
            print(f"[-] Step 9: Failed to exit cleanly to CP/M. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 9: Clean CP/M exit verified.", flush=True)

        # Step 10: Verify saved README.TXT via CP/M TYPE and SE.COM
        print("[*] Step 10: Verifying saved README.TXT via CP/M TYPE...",
              flush=True)
        time.sleep(0.4)
        os.write(master, b"type README.TXT\r")
        ok, out = read_until(master, b"C>", timeout=15.0)
        if not ok:
            print(f"[-] Step 10: TYPE command failed to complete. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Sample Project Title" not in out:
            print(f"[-] Step 10: TYPE output missing title. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[1mSE\x1b[0m" not in out:
            print(f"[-] Step 10: TYPE output missing ANSI bold styling. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"\x1b[4mdocs/HARDWARE_COMPATIBILITY.md\x1b[0m" not in out:
            print(f"[-] Step 10: TYPE output missing ANSI underline styling. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"+----------------------------+" not in out:
            print(f"[-] Step 10: TYPE output missing table divider rule. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"| --tools-dir <dir>" not in out:
            print(f"[-] Step 10: TYPE output missing formatted table cell. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)

        print(f"[*] Step 10: Opening README.TXT in {target_name}...",
              flush=True)
        time.sleep(0.4)
        os.write(master, target_cmd + b" README.TXT\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=45.0)
        if not ok:
            print(f"[-] Step 10: {target_name} failed to open README.TXT. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        ok_txt, out_txt = read_until(master, b"Sample Project Title",
                                     timeout=15.0)
        if not ok_txt:
            print(f"[-] Step 10: README.TXT content missing in editor. "
                  f"Buffer: {repr(out_txt[-300:])}", flush=True)
            return 1
        time.sleep(0.4)
        os.write(master, b"\x11")       # Ctrl+Q exit
        ok, out = read_until(master, b"Returned to CP/M", timeout=10.0)
        if not ok:
            print(f"[-] Step 10: Failed to exit after opening README.TXT. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
            return 1
        read_until(master, b"C>", timeout=5.0)
        print(f"[+] Step 10: Saved README.TXT verified with TYPE and "
              f"{target_name}.", flush=True)
        drain_all(master)

        # Step 11: Verify Ctrl+Q exits directly from Markdown mode
        print("[*] Step 11: Testing direct Ctrl+Q exit from Markdown mode...",
              flush=True)
        time.sleep(0.5)
        os.write(master, target_cmd + b" README.MD\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=45.0)
        if not ok:
            print(f"[-] Step 11: {target_name} failed to launch. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        time.sleep(0.5)
        os.write(master, b"\x10")       # Ctrl+P
        ok, out = read_until(master, b"MARKDOWN", timeout=12.0)
        if not ok:
            print(f"[-] Step 11: Context popup missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        time.sleep(0.5)
        os.write(master, b"3\r")        # Option 3 is MARKDOWN
        ok, out = read_until(master, b"Col 0   |", timeout=15.0)
        if not ok:
            print(f"[-] Step 11: Failed to enter Markdown mode. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        time.sleep(0.5)
        os.write(master, b"\x11")       # Ctrl+Q directly in Markdown mode
        ok, out = read_until(master, b"Returned to CP/M", timeout=10.0)
        if not ok:
            print(f"[-] Step 11: Failed to exit directly to CP/M via Ctrl+Q. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
            return 1
        read_until(master, b"C>", timeout=5.0)
        print("[+] Step 11: Direct Ctrl+Q exit from Markdown verified.",
              flush=True)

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
