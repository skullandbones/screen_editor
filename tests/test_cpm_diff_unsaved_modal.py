#!/usr/bin/env python3
"""
tests/test_cpm_diff_unsaved_modal.py - Phase 2D Unsaved Changes Modal Test

Validates the Tier 2 Archetype B 'Unsaved Modifications' modal in DIFF.PRL:
- Blocking Tab pane swap when Document A has unsaved changes; ESC cancels
  the swap and preserves unsaved edits.
- Selecting [N]o on Tab swap reloads Document A from disk, clears '*', and
  switches active pane to Document B.
- Blocking Tab pane swap when Document B has unsaved changes; selecting [N]o
  reloads Document B from disk, clears '*', and switches back to Document A.
- Pressing ESC to exit diff viewer when active file is dirty displays the
  'Unsaved Modifications' modal; selecting [Y]es saves the file and exits
  cleanly to the editor and CP/M with 100% disk byte fidelity.
"""

import os
import select
import subprocess
import sys
import time
import tty

DOC_A_TEXT = (
    b"Alpha header\r\n"
    b"Beta original\r\n"
    b"Gamma footer\r\n"
)

DOC_B_TEXT = (
    b"Alpha header\r\n"
    b"Beta modified\r\n"
    b"Gamma footer\r\n"
)

EXPECTED_SAVED_A = (
    b"Alpha header\r\n"
    b"Beta modified\r\n"
    b"Gamma footer\r\n"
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
    tmp_dir = "/tmp/se_diff_unsaved_test"
    os.makedirs(tmp_dir, exist_ok=True)
    doc_a_path = os.path.join(tmp_dir, "TESTA.TXT")
    doc_b_path = os.path.join(tmp_dir, "TESTB.TXT")
    cfg_path = os.path.join(tmp_dir, "PLUGIN.CFG")
    out_a_path = os.path.join(tmp_dir, "TESTA_OUT.TXT")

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
        ok, out = read_until(master, b"[Enter] Copy", timeout=15.0)
        if not ok or b"C:TESTA.TXT: (Active, 00003L)" not in out:
            print(f"[-] Step 3: Initial diff viewport missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 3: Diff viewport opened.", flush=True)

        print("[*] Step 4: Editing Doc A and testing Tab + ESC cancel...",
              flush=True)
        os.write(master, b"\x1b[B")  # Row 1: Beta original / Beta modified
        ok, out = read_until(master, b"[Enter] Copy", timeout=10.0)
        drain_all(master)
        os.write(master, b"\r")  # Overwrite Doc A -> dirty
        ok, out = read_until(master, b"[Enter] Copy", timeout=10.0)
        if not ok or b"C:TESTA.TXT*: (Active, 00003L)" not in out:
            print(f"[-] Step 4: Doc A dirty '*' missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)

        os.write(master, b"\t")  # Tab while Doc A dirty -> modal!
        ok, out = read_until(master, b"[ESC]=Cancel", timeout=10.0)
        if not ok or b"Unsaved Modifications" not in out:
            print(f"[-] Step 4: Unsaved modal missing on Tab. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)

        os.write(master, b"\x1b")  # ESC cancels Tab swap
        ok, out = read_until(master, b"[Enter] Copy", timeout=10.0)
        if not ok or b"C:TESTA.TXT*: (Active, 00003L)" not in out:
            print(f"[-] Step 4: ESC did not cancel swap or lost dirty state. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 4: Tab modal shown and ESC cancelled cleanly.",
              flush=True)

        print("[*] Step 5: Testing Tab + [N]o reloads Doc A from disk...",
              flush=True)
        os.write(master, b"\t")
        ok, out = read_until(master, b"[ESC]=Cancel", timeout=10.0)
        if not ok:
            print(f"[-] Step 5: Unsaved modal missing on second Tab. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b"n")  # Discard -> reload Doc A & swap to Doc B
        ok, out = read_until(master, b"[Enter] Copy", timeout=15.0)
        if not ok or b"C:TESTB.TXT: (Active, 00003L)" not in out:
            print(f"[-] Step 5: Pane did not swap to Doc B after [N]o. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"C:TESTA.TXT*:" in out:
            print(f"[-] Step 5: Doc A '*' not cleared after reload. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"original" not in out:
            print(f"[-] Step 5: Doc A was not reloaded from disk! "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 5: Doc A reloaded from disk and swapped to Doc B.",
              flush=True)

        print("[*] Step 6: Editing Doc B and testing Tab + [N]o reload...",
              flush=True)
        os.write(master, b"\r")  # Overwrite Doc B -> dirty
        ok, out = read_until(master, b"[Enter] Copy", timeout=10.0)
        if not ok or b"C:TESTB.TXT*: (Active, 00003L)" not in out:
            print(f"[-] Step 6: Doc B dirty '*' missing. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b"\t")  # Tab while Doc B dirty -> modal!
        ok, out = read_until(master, b"[ESC]=Cancel", timeout=10.0)
        if not ok or b"Save changes?" not in out:
            print(f"[-] Step 6: Unsaved modal missing on Doc B Tab. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b"n")  # Discard -> reload Doc B & swap to Doc A
        ok, out = read_until(master, b"[Enter] Copy", timeout=15.0)
        if not ok or b"C:TESTA.TXT: (Active, 00003L)" not in out:
            print(f"[-] Step 6: Pane did not swap to Doc A after [N]o. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        if b"C:TESTB.TXT*:" in out or b"modified" not in out:
            print(f"[-] Step 6: Doc B not reloaded from disk cleanly! "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        print("[+] Step 6: Doc B reloaded from disk and swapped to Doc A.",
              flush=True)

        print("[*] Step 7: Editing Doc A and testing ESC exit + [Y]es save...",
              flush=True)
        os.write(master, b"\r")  # Overwrite Doc A -> dirty
        ok, out = read_until(master, b"[Enter] Copy", timeout=10.0)
        if not ok or b"C:TESTA.TXT*: (Active, 00003L)" not in out:
            print(f"[-] Step 7: Doc A dirty '*' missing before ESC. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b"\x1b")  # ESC exit -> modal!
        ok, out = read_until(master, b"[ESC]=Cancel", timeout=10.0)
        if not ok or b"Unsaved Modifications" not in out:
            print(f"[-] Step 7: Unsaved modal missing on ESC exit. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        drain_all(master)
        os.write(master, b"y")  # Save & exit diff viewer!
        ok, out = read_until(master, b"^K: Editor keys", timeout=15.0)
        if not ok:
            print(f"[-] Step 7: Did not return to editor after [Y]es. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"\x11")  # Ctrl+Q clean exit (already saved!)
        ok, out = read_until(master, b"C>", timeout=12.0)
        if not ok:
            print(f"[-] Step 7: Clean exit to CP/M failed. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        print("[+] Step 7: ESC modal [Y]es saved Doc A and exited cleanly.",
              flush=True)

    finally:
        shutdown_emulator(proc, master)

    print("[*] Step 8: Extracting TESTA.TXT and auditing saved bytes...",
          flush=True)
    if os.path.exists(out_a_path):
        os.remove(out_a_path)
    subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, "0:TESTA.TXT", out_a_path],
        check=True
    )
    with open(out_a_path, "rb") as f:
        actual = f.read().split(b"\x1a", 1)[0]
    if actual != EXPECTED_SAVED_A:
        print(f"[-] Step 8: Saved TESTA.TXT mismatch!\n"
              f"Expected: {repr(EXPECTED_SAVED_A)}\nActual:   {repr(actual)}",
              flush=True)
        return 1
    print("[+] Step 8: Saved TESTA.TXT verified 100% byte-identical!",
          flush=True)

    elapsed = time.time() - t_start
    print(f"[+] All DIFF Phase 2D unsaved modal tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
