#!/usr/bin/env python3
"""
tests/test_cpm_diff_doc_b_edit.py - Phase 2C Document B Edit & Direct Save Test

Validates bidirectional editing and saving of Document B in DIFF.PRL:
- Switching active pane to Document B via Tab ('>' divider, inverted +/-).
- Inserting a line missing in Document B from Document A (Enter).
- Overwriting a modified line in Document B from Document A (Enter).
- Deleting a line only in Document B (Enter).
- Displaying '*' dirty indicator on Document B's filename in the title.
- Direct saving Document B to CP/M disk via 's' key (clearing '*').
- Extracting TESTB.TXT via cpmcp and auditing 100% byte fidelity.
"""

import os
import select
import subprocess
import sys
import time
import tty

DOC_A_TEXT = (
    b"Header line\r\n"
    b"Only in Doc A\r\n"
    b"Common line\r\n"
    b"Line 4 from Doc A\r\n"
    b"Footer line\r\n"
)

DOC_B_TEXT = (
    b"Header line\r\n"
    b"Common line\r\n"
    b"Line 4 from Doc B\r\n"
    b"Only in Doc B\r\n"
    b"Footer line\r\n"
)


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
    diff_bin = os.path.join(repo_root, "plugins", "DIFF.PRL")
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )
    return emu_bin, rom_file, img_file, se_bin, diff_bin, cpmcp_bin, cpmrm_bin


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


def drain_all(master_fd, quiet_time=0.15):
    t0 = time.time()
    while time.time() - t0 < quiet_time:
        r, _, _ = select.select([master_fd], [], [], 0.02)
        if r:
            try:
                if os.read(master_fd, 4096):
                    t0 = time.time()
            except (BlockingIOError, OSError):
                break


def inject_file(cpmrm_bin, cpmcp_bin, img_file, local_path, cpm_name):
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{cpm_name}"],
        stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL
    )
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, local_path, f"0:{cpm_name}"],
        check=True, stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL
    )


def boot_emulator(emu_bin, rom_file, img_file):
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    proc = subprocess.Popen(
        [emu_bin, "-b", "-r", rom_file, "-1", "-S", img_file],
        stdin=slave, stdout=slave, stderr=slave, close_fds=True
    )
    os.close(slave)

    ok, _ = read_until(master, b"Boot [H=Help]:", timeout=20.0)
    if not ok:
        return None, None
    time.sleep(0.3)
    os.write(master, b"c\r")
    ok, _ = read_until(master, b"B>", timeout=20.0)
    if not ok:
        return None, None
    time.sleep(0.3)
    os.write(master, b"c:\r")
    ok, _ = read_until(master, b"C>", timeout=12.0)
    if not ok:
        return None, None
    time.sleep(0.3)
    drain_all(master)
    return proc, master


def shutdown_emulator(proc, master):
    try:
        proc.terminate()
        proc.wait(timeout=3.0)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        os.close(master)
    except OSError:
        pass


def main():
    t_start = time.time()
    (emu_bin, rom_file, img_file, se_bin,
     diff_bin, cpmcp_bin, cpmrm_bin) = find_paths()

    print("[*] Step 1: Injecting test files into CP/M disk...", flush=True)
    tmp_dir = "/tmp/se_diff_doc_b_test"
    os.makedirs(tmp_dir, exist_ok=True)
    doc_a_path = os.path.join(tmp_dir, "TESTA.TXT")
    doc_b_path = os.path.join(tmp_dir, "TESTB.TXT")
    cfg_path = os.path.join(tmp_dir, "PLUGIN.CFG")
    secfg_path = os.path.join(tmp_dir, "SE.CFG")
    out_b_path = os.path.join(tmp_dir, "TESTB_OUT.TXT")

    with open(doc_a_path, "wb") as f:
        f.write(DOC_A_TEXT)
    with open(doc_b_path, "wb") as f:
        f.write(DOC_B_TEXT)
    cfg_data = (
        b"SLOT0=DIFF.PRL\r\n"
        b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
        b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
    )
    cfg_data += b"\x1a" * (128 - (len(cfg_data) % 128))
    with open(cfg_path, "wb") as f:
        f.write(cfg_data)

    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:SE.CFG"],
        stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL
    )
    inject_file(cpmrm_bin, cpmcp_bin, img_file, se_bin, "SE.COM")
    inject_file(cpmrm_bin, cpmcp_bin, img_file, diff_bin, "DIFF.PRL")
    inject_file(cpmrm_bin, cpmcp_bin, img_file, cfg_path, "PLUGIN.CFG")
    inject_file(cpmrm_bin, cpmcp_bin, img_file, doc_a_path, "TESTA.TXT")
    inject_file(cpmrm_bin, cpmcp_bin, img_file, doc_b_path, "TESTB.TXT")
    print("[+] Step 1: Files injected.", flush=True)

    print("[*] Step 2: Booting RomWBW CP/M emulator...", flush=True)
    proc, master = boot_emulator(emu_bin, rom_file, img_file)
    if proc is None:
        print("[-] Step 2: Emulator failed to boot.", flush=True)
        return 1
    print("[+] Step 2: Booted on C>.", flush=True)

    try:
        print("[*] Step 3: Launching SE.COM TESTA.TXT and DIFF...",
              flush=True)
        os.write(master, b"se TESTA.TXT\r")
        ok, out = read_until(master, b"^K: Editor keys", timeout=30.0)
        if not ok:
            print(f"[-] Step 3: SE.COM failed to load TESTA.TXT. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b"\x10")
        ok, out = read_until(master, b"DIFF", timeout=10.0)
        if not ok:
            print(f"[-] Step 3: Plugin menu missing DIFF. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        os.write(master, b"0\r")
        ok, out = read_until(master, b"Enter filename to compare:",
                             timeout=10.0)
        if not ok:
            print(f"[-] Step 3: Compare dialog missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        os.write(master, b"TESTB.TXT\r")
        ok, out = read_until(master, b"^K: Diff keys", timeout=15.0)
        if not ok or b"C:TESTB.TXT: (Comparison, 1/5L)" not in out:
            print(f"[-] Step 3: Initial diff viewport header missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 3: Diff viewport opened with 1/5L in Doc B.",
              flush=True)

        print("[*] Step 4: Switching active pane to Doc B via Tab...",
              flush=True)
        os.write(master, b"\t")
        ok, out = read_until(master, b"^K: Diff keys", timeout=10.0)
        if not ok or b"C:TESTB.TXT: (Active, 1/5L)" not in out:
            print(f"[-] Step 4: Tab failed to activate Doc B. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 4: Active pane switched to C:TESTB.TXT.", flush=True)

        print("[*] Step 5: Inserting 'Only in Doc A' into Doc B...",
              flush=True)
        os.write(master, b"\x1b[B")  # Move to row 1 (Only in Doc A / ~)
        ok, out = read_until(master, b"^K: Diff keys", timeout=10.0)
        if not ok or b"\x1b[7m>\x1b[0m" not in out:
            print(f"[-] Step 5: Highlighted '>' divider missing on row 1. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"C:TESTB.TXT: (Active, -/5L)" not in out:
            print(f"[-] Step 5: Missing row '-/5L' indicator absent in header. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b"\r")  # Insert into Doc B
        ok, out = read_until(master, b"^K: Diff keys", timeout=10.0)
        if not ok or b"C:TESTB.TXT*: (Active, 2/6L)" not in out:
            print(f"[-] Step 5: Doc B insert failed or '*' missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 5: Inserted into Doc B -> C:TESTB.TXT* (2/6L).",
              flush=True)

        print("[*] Step 6: Overwriting modified line 4 in Doc B...",
              flush=True)
        os.write(master, b"n")  # Jump to modified row (Line 4)
        ok, out = read_until(master, b"^K: Diff keys", timeout=10.0)
        if not ok or b"\x1b[7m>\x1b[0m" not in out:
            print(f"[-] Step 6: Next hunk failed on modified row. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b"\r")  # Overwrite Line B with Line A
        ok, out = read_until(master, b"^K: Diff keys", timeout=10.0)
        if not ok or b"= Line 4 from Doc A" not in out:
            print(f"[-] Step 6: Overwrite Line B failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 6: Overwrote Line 4 in Doc B cleanly.", flush=True)

        print("[*] Step 7: Deleting 'Only in Doc B' from Doc B...",
              flush=True)
        os.write(master, b"n")  # Jump to extra Doc B row
        ok, out = read_until(master, b"^K: Diff keys", timeout=10.0)
        if not ok or b"\x1b[7m>\x1b[0m" not in out:
            print(f"[-] Step 7: Next hunk failed on extra Doc B row. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b"\r")  # Delete from Doc B
        ok, out = read_until(master, b"^K: Diff keys", timeout=10.0)
        if not ok or b"C:TESTB.TXT*: (Active, 5/5L)" not in out:
            print(f"[-] Step 7: Delete from Doc B failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 7: Deleted extra line -> C:TESTB.TXT* (5/5L).",
              flush=True)

        print("[*] Step 8: Saving Doc B directly via 's' and exiting...",
              flush=True)
        os.write(master, b"s")
        ok, out = read_until(master, b"^K: Diff keys", timeout=10.0)
        if not ok or b"C:TESTB.TXT: (Active, 5/5L)" not in out:
            print(f"[-] Step 8: Doc B save failed or '*' not cleared. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"C:TESTB.TXT*:" in out:
            print(f"[-] Step 8: Dirty '*' still present after save. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b"q")
        ok, out = read_until(master, b"Header line", timeout=10.0)
        if not ok:
            print(f"[-] Step 8: Return to editor failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"\x11")  # Ctrl+Q (Doc A unmodified -> clean exit)
        ok, out = read_until(master, b"C>", timeout=12.0)
        if not ok:
            print(f"[-] Step 8: Clean exit to CP/M failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 8: Saved Doc B via 's' and exited cleanly to CP/M.",
              flush=True)

    finally:
        shutdown_emulator(proc, master)

    print("[*] Step 9: Extracting TESTB.TXT and auditing byte fidelity...",
          flush=True)
    if os.path.exists(out_b_path):
        os.remove(out_b_path)
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, "0:TESTB.TXT", out_b_path],
        check=True
    )
    with open(out_b_path, "rb") as f:
        raw = f.read()
    # Strip trailing CP/M EOF padding (0x1A)
    actual = raw.split(b"\x1a", 1)[0]
    if actual != DOC_A_TEXT:
        print(f"[-] Step 9: Saved TESTB.TXT mismatch!\n"
              f"Expected: {repr(DOC_A_TEXT)}\nActual:   {repr(actual)}",
              flush=True)
        return 1
    print("[+] Step 9: TESTB.TXT matches expected merged content 100%!",
          flush=True)

    elapsed = time.time() - t_start
    print(f"[+] All DIFF Phase 2C Doc B edit tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
