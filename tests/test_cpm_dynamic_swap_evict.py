#!/usr/bin/env python3
"""
tests/test_cpm_dynamic_swap_evict.py - Large-Doc Swap Eviction Fidelity Test

Exercises BORROW_NEW_FAR_BANK -> FLUSH_BANK_TO_SWAP ($$$SE$$$.SWP) on SE.COM:
1. Loads a 700-line document (~38 KB, 700 Far RAM slots spanning Pages 0, 1, 2)
   so all 3 document Far RAM banks under default RAM Drive protection hold live
   document lines.
2. Invokes DYNAMIC DIFF.PRL (32K class) via Ctrl+P, forcing SE.COM to flush
   Page 2 (lines 513..700) into $$$SE$$$.SWP to lend a 32 KB bank to DIFF.PRL.
3. Exits DIFF.PRL (auto-unloading & reclaiming the bank), jumps to the end of
   the document (Ctrl+G) to verify Page 2 faults back from $$$SE$$$.SWP, saves
   via Ctrl+S, and verifies 100% byte-for-byte fidelity across all 700 lines.
"""

import os
import select
import shutil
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


def cpmcp_get(cpmcp_bin, img_file, cpm_name, local_path):
    res = subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, f"0:{cpm_name}", local_path],
        capture_output=True,
    )
    return res.returncode == 0


def build_700_line_doc():
    lines = []
    for i in range(1, 701):
        lines.append(
            f"L{i:03d}_SWAP_FIDELITY_PAYLOAD_BLOCK_{i % 17:02d}_END\r\n"
            .encode("ascii")
        )
    return b"".join(lines)


def run_test():
    t0 = time.time()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    workspace_root = os.path.abspath(os.path.join(repo_root, "..", ".."))
    if not os.path.isdir(os.path.join(workspace_root, "tools")):
        workspace_root = os.path.abspath(
            os.path.join(repo_root, "..", "screen_editor")
        )
    img_dir = os.path.join(repo_root, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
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

    # [*] Step 1: Prepare disk image and inject 700-line doc + DYNAMIC DIFF cfg
    print("[*] Step 1: Preparing 700-line doc and DYNAMIC DIFF.PRL cfg...",
          flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmpdir = tempfile.mkdtemp(prefix="se_swp_")
    try:
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        with open(cfg_path, "wb") as f:
            f.write(b"SLOT0=DIFF.PRL,DYNAMIC\r\n")

        doc_bytes = build_700_line_doc()
        big_path = os.path.join(tmpdir, "SWPBIG.TXT")
        with open(big_path, "wb") as f:
            f.write(doc_bytes)

        cmp_path = os.path.join(tmpdir, "SWPCMP.TXT")
        with open(cmp_path, "wb") as f:
            f.write(b"L001_SWAP_FIDELITY_PAYLOAD_BLOCK_01_END\r\n"
                    b"CMP_DIFF_LINE_TWO\r\n")

        # Remove any stale SE.CFG so default RAMDRIVE=Preserved (3 doc banks)
        subprocess.run(
            [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:SE.CFG"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        files = [
            (os.path.join(repo_root, "SE.COM"), "SE.COM"),
            (os.path.join(repo_root, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(repo_root, "plugins", "DIFF.PRL"), "DIFF.PRL"),
            (cfg_path, "PLUGIN.CFG"),
            (big_path, "SWPBIG.TXT"),
            (cmp_path, "SWPCMP.TXT"),
        ]
        for src, dst in files:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, src, dst):
                print(f"[-] Step 1: Failed to inject {dst}.", flush=True)
                return False
        print(f"[+] Step 1: Injected 700-line SWPBIG.TXT ({len(doc_bytes)} B)"
              f" and DYNAMIC DIFF.PRL config.", flush=True)

        # [*] Step 2: Boot RomWBW and load 700-line SWPBIG.TXT
        print("[*] Step 2: Booting RomWBW and loading SWPBIG.TXT...",
              flush=True)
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
            out_boot = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out_boot:
                print(f"[-] Step 2: Boot prompt timeout. "
                      f"Buffer: {repr(out_boot[-300:])}", flush=True)
                return False
            time.sleep(0.3)
            os.write(master, b"c\r")
            out_cpm = read_until(master, b"B>", timeout=20.0)
            if b"B>" not in out_cpm:
                print(f"[-] Step 2: CP/M prompt timeout. "
                      f"Buffer: {repr(out_cpm[-300:])}", flush=True)
                return False
            time.sleep(0.3)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            time.sleep(0.3)
            drain_pty(master, idle_s=0.15, max_s=0.5)

            os.write(master, b"SE SWPBIG.TXT\r")
            out_ed = read_until(
                master, b"L001_SWAP_FIDELITY_PAYLOAD_BLOCK_01_END",
                timeout=60.0,
            )
            if b"L001_SWAP_FIDELITY_PAYLOAD_BLOCK_01_END" not in out_ed:
                print(f"[-] Step 2: Failed to load SWPBIG.TXT. "
                      f"Buffer: {repr(out_ed[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.3, max_s=1.0)
            print("[+] Step 2: Loaded 700-line SWPBIG.TXT across 3 banks.",
                  flush=True)

            # [*] Step 3: Invoke DYNAMIC DIFF.PRL (forces Page 2 swap flush)
            print("[*] Step 3: Invoking DYNAMIC DIFF.PRL (swap eviction)...",
                  flush=True)
            os.write(master, b"\x10")  # Ctrl+P
            out_cp = read_until(
                master, b"[DYNAMIC] Load on Demand", timeout=15.0
            )
            drain_pty(master, idle_s=0.2, max_s=0.8)
            if b"DIFF" not in out_cp:
                print(f"[-] Step 3: DIFF not shown in Ctrl+P. "
                      f"Buffer: {repr(out_cp[-300:])}", flush=True)
                return False
            os.write(master, b"\r")  # Execute slot 0 (DIFF.PRL)
            out_open = read_until(
                master, b"Enter filename to compare:", timeout=60.0
            )
            drain_pty(master, idle_s=0.2, max_s=0.8)
            if b"Enter filename to compare:" not in out_open:
                print(f"[-] Step 3: DIFF compare browser timeout. "
                      f"Buffer: {repr(out_open[-300:])}", flush=True)
                return False
            os.write(master, b"SWPCMP.TXT\r")
            out_diff = read_until(master, b"^K: Diff keys", timeout=60.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"^K: Diff keys" not in out_diff:
                print(f"[-] Step 3: DIFF.PRL failed after swap eviction. "
                      f"Buffer: {repr(out_diff[-300:])}", flush=True)
                return False
            # Exit DIFF.PRL back to editor (auto-unloads & releases bank)
            os.write(master, b"\x1b")
            out_back = read_until(
                master, b"L001_SWAP_FIDELITY_PAYLOAD_BLOCK_01_END",
                timeout=25.0,
            )
            drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"L001_SWAP_FIDELITY_PAYLOAD_BLOCK_01_END" not in out_back:
                print(f"[-] Step 3: Failed to return to editor. "
                      f"Buffer: {repr(out_back[-300:])}", flush=True)
                return False
            print("[+] Step 3: DYNAMIC DIFF.PRL ran via swap eviction and "
                  "exited cleanly.", flush=True)

            # [*] Step 4: Jump to line 700 (Ctrl+G) to verify Page 2 fault-in
            print("[*] Step 4: Jumping to bottom (Ctrl+G) to verify Page 2 "
                  "fault-in from swap...", flush=True)
            os.write(master, b"\x07")  # Ctrl+G (Bottom of document)
            out_bot = read_until(
                master, b"L700_SWAP_FIDELITY_PAYLOAD_BLOCK_03_END",
                timeout=30.0,
            )
            drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"L700_SWAP_FIDELITY_PAYLOAD_BLOCK_03_END" not in out_bot:
                print(f"[-] Step 4: Line 700 missing after swap fault-in! "
                      f"Buffer: {repr(out_bot[-400:])}", flush=True)
                return False
            print("[+] Step 4: Line 700 faulted back in intact from swap.",
                  flush=True)

            # [*] Step 5: Save via Ctrl+S, exit, verify 100% byte fidelity
            print("[*] Step 5: Saving SWPBIG.TXT (Ctrl+S) and verifying "
                  "100% byte fidelity...", flush=True)
            os.write(master, b"\x13")  # Ctrl+S -> Tier 1 Save dialog
            out_sp = read_until(
                master, b"Enter filename to save:", timeout=15.0
            )
            drain_pty(master, idle_s=0.2, max_s=0.8)
            if b"Enter filename to save:" not in out_sp:
                print(f"[-] Step 5: Save prompt missing. "
                      f"Buffer: {repr(out_sp[-300:])}", flush=True)
                return False
            os.write(master, b"\r")  # Confirm prefilled SWPBIG.TXT
            out_sv = read_until(
                master, [b"Overwrite", b"L700_SWAP_FIDELITY"], timeout=60.0
            )
            if b"Overwrite" in out_sv:
                os.write(master, b"y")
                out_sv += read_until(
                    master, b"L700_SWAP_FIDELITY", timeout=60.0
                )
            drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"L700_SWAP_FIDELITY" not in out_sv:
                print(f"[-] Step 5: Editor did not return after save. "
                      f"Buffer: {repr(out_sv[-300:])}", flush=True)
                return False
            os.write(master, b"\x11")  # Ctrl+Q exit to CP/M
            read_until(master, b"C>", timeout=15.0)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        ext_path = os.path.join(tmpdir, "SWPBIG_SAVED.TXT")
        if not cpmcp_get(cpmcp_bin, img_file, "SWPBIG.TXT", ext_path):
            print("[-] Step 5: Failed to extract saved SWPBIG.TXT.",
                  flush=True)
            return False
        with open(ext_path, "rb") as f:
            saved_bytes = f.read()
        # Strip trailing CP/M 0x1A EOF padding
        saved_clean = saved_bytes.split(b"\x1a", 1)[0]
        if saved_clean != doc_bytes:
            print(f"[-] Step 5: Byte fidelity mismatch! "
                  f"Expected {len(doc_bytes)} B, got {len(saved_clean)} B.",
                  flush=True)
            return False
        print(f"[+] Step 5: 100% byte-for-byte fidelity verified across all "
              f"700 lines ({len(saved_clean)} B).", flush=True)

        elapsed = time.time() - t0
        print(f"[+] All Swap-Eviction Fidelity tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
