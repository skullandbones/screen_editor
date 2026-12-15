#!/usr/bin/env python3
"""
test_demo_md.py - Automated End-to-End Test for DEMO.MD in SE.COM with MARKDOWN:
  1. Boot RomWBW CP/M-80 hardware emulator.
  2. Launch SE.COM directly with DEMO.MD.
  3. Trigger Context Plugin Menu (Ctrl+P) and launch MARKDOWN.PRL.
  4. Verify markdown typography, headings, and GFM table rendering.
  5. Test direct Ctrl+Q exit sequence from reader mode to CP/M.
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
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    demo_path = os.path.join(repo_root, "examples", "DEMO.MD")
    md_prl = os.path.join(repo_root, "plugins", "MARKDOWN.PRL")
    plug_prl = os.path.join(repo_root, "plugins", "PLUGIN.PRL")
    plug_cfg = os.path.join(repo_root, "plugins", "PLUGIN.CFG")

    # Inject DEMO.MD, SE.COM, MARKDOWN.PRL, PLUGIN.PRL, PLUGIN.CFG onto C:
    for fmt in ["wbw_hd1k_0", "wbw_hd1k_3"]:
        for f_del in ["0:DEMO.MD", "0:SE.COM", "0:MARKDOWN.PRL",
                      "0:PLUGIN.PRL", "0:PLUGIN.CFG"]:
            subprocess.run([cpmrm, "-f", fmt, img_file, f_del],
                           stderr=subprocess.DEVNULL)
        subprocess.run([cpmcp, "-f", fmt, img_file, demo_path,
                        "0:DEMO.MD"], check=True)
        subprocess.run([cpmcp, "-f", fmt, img_file, se_bin,
                        "0:SE.COM"], check=True)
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
        drain_all(master)
        print("[+] Step 1: RomWBW booted to C> prompt.", flush=True)

        # Step 2: Launch SE DEMO.MD
        print("[*] Step 2: Launching SE.COM with DEMO.MD...", flush=True)
        time.sleep(0.5)
        os.write(master, b"se DEMO.MD\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=45.0)
        if not ok:
            print(f"[-] Step 2: Editor status bar missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"DEMO.MD" not in out:
            print(f"[-] Step 2: Filename DEMO.MD missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(2.0)
        drain_all(master, quiet_time=0.3)
        print("[+] Step 2: DEMO.MD loaded into editor mode.", flush=True)

        # Step 3: Trigger Context Plugin Menu (Ctrl+P)
        print("[*] Step 3: Triggering Context Plugin Menu (Ctrl+P)...",
              flush=True)
        ok = False
        for _ in range(3):
            time.sleep(0.5)
            os.write(master, b"\x10")
            ok, out = read_until(master, b"MARKDOWN", timeout=5.0)
            if ok:
                break
        if not ok:
            print(f"[-] Step 3: MARKDOWN option missing in menu. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 3: Context Plugin Menu shows MARKDOWN.", flush=True)

        # Step 4: Execute MARKDOWN plugin ('3')
        print("[*] Step 4: Executing MARKDOWN plugin ('3')...", flush=True)
        time.sleep(0.5)
        os.write(master, b"3\r")
        ok, out = read_until(master, b"Col 0   |", timeout=25.0)
        if not ok:
            print(f"[-] Step 4: Markdown reader mode not active. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"DEMO.MD#" not in out:
            print(f"[-] Step 4: Rendered '#' marker missing in filename. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Markdown Specification Demonstration Document" not in out:
            print(f"[-] Step 4: H1 title text missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 4: Markdown reader mode active with H1 title rendered.",
              flush=True)

        # Step 5: Test Page Down navigation to verify GFM table
        print("[*] Step 5: Testing Page Down navigation to GFM tables...",
              flush=True)
        # 4 Page Downs via Ctrl+V will advance from line 1 to 89 (22 lines/page)
        for _ in range(4):
            time.sleep(0.5)
            os.write(master, b"\x16")   # Ctrl+V = Page Down
        ok, out = read_until(master, b"89/134", timeout=15.0)
        if not ok:
            print(f"[-] Step 5: Failed to reach Line 89 after paging. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Command" not in out and b"Action" not in out:
            print(f"[-] Step 5: Table header missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"Ctrl+O" not in out:
            print(f"[-] Step 5: Table row data missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 5: GFM table successfully rendered with boxed grid.",
              flush=True)

        # Step 6: Test direct Ctrl+Q exit sequence from reader mode to CP/M
        print("[*] Step 6: Testing direct Ctrl+Q exit from Markdown mode...",
              flush=True)
        time.sleep(0.5)
        os.write(master, b"\x11")       # Ctrl+Q
        ok, out = read_until(master, b"Returned to CP/M", timeout=10.0)
        if not ok:
            print(f"[-] Step 6: Failed to exit directly to CP/M via Ctrl+Q. "
                  f"Buffer: {repr(out[-200:])}", flush=True)
            return 1
        read_until(master, b"C>", timeout=5.0)
        print("[+] Step 6: Direct Ctrl+Q exit to CP/M verified.", flush=True)

        elapsed = time.time() - t_start
        print(f"[+] All DEMO.MD tests PASSED in {elapsed:.2f}s!", flush=True)
        return 0

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        os.close(master)

if __name__ == "__main__":
    sys.exit(main())
