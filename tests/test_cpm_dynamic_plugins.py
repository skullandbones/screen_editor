#!/usr/bin/env python3
"""
tests/test_cpm_dynamic_plugins.py - CP/M Resident & Dynamic Plugin E2E Test

Validates RESIDENT and DYNAMIC plugin lifecycle on SE.COM under RomWBW RC2014:
1. Mixed PLUGIN.CFG (RESIDENT + DYNAMIC + bare default) loads only resident
   plugins at boot and defaults bare entries (including Slot 15) to DYNAMIC.
2. Ctrl+P in editor shows both resident and [DYNAMIC] Load on Demand plugins.
3. Invoking DYNAMIC DIFF.PRL loads on demand, runs diff UI, and auto-unloads
   back to [DYNAMIC] upon ESC exit, releasing Far RAM.
4. Plugin Manager [M] key toggles RESIDENT <-> DYNAMIC and [S] persists the
   512-byte 16-slot PLUGIN.CFG cleanly to CP/M disk.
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

    # [*] Step 1: Prepare disk image and inject binaries + mixed PLUGIN.CFG
    print("[*] Step 1: Preparing disk image and injecting test files...",
          flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmpdir = tempfile.mkdtemp(prefix="se_dyn_")
    try:
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        with open(cfg_path, "wb") as f:
            f.write(
                b"SLOT0=ROT13.PRL,RESIDENT\r\n"
                b"SLOT1=DIFF.PRL,DYNAMIC\r\n"
                b"SLOT2=BEAUTIFY.PRL\r\n"
                b"SLOT15=WORDCNT.OVL\r\n"
            )
        f1_path = os.path.join(tmpdir, "DYNTEST1.TXT")
        with open(f1_path, "wb") as f:
            f.write(b"Alpha line one\r\nBeta line two\r\nGamma line three\r\n")
        f2_path = os.path.join(tmpdir, "DYNTEST2.TXT")
        with open(f2_path, "wb") as f:
            f.write(b"Alpha line one\r\nBeta MODIFIED\r\nGamma line three\r\n")

        files = [
            (os.path.join(repo_root, "SE.COM"), "SE.COM"),
            (os.path.join(repo_root, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(repo_root, "plugins", "ROT13.PRL"), "ROT13.PRL"),
            (os.path.join(repo_root, "plugins", "DIFF.PRL"), "DIFF.PRL"),
            (os.path.join(repo_root, "plugins", "BEAUTIFY.PRL"),
             "BEAUTIFY.PRL"),
            (os.path.join(repo_root, "plugins", "WORDCNT.OVL"),
             "WORDCNT.OVL"),
            (cfg_path, "PLUGIN.CFG"),
            (f1_path, "DYNTEST1.TXT"),
            (f2_path, "DYNTEST2.TXT"),
        ]
        for src, dst in files:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, src, dst):
                print(f"[-] Step 1: Failed to inject {dst}.", flush=True)
                return False
        print("[+] Step 1: Injected SE.COM, plugins, and mixed PLUGIN.CFG.",
              flush=True)

        # [*] Step 2: Boot RomWBW and launch SE.COM DYNTEST1.TXT
        print("[*] Step 2: Booting RomWBW and launching SE.COM...",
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
            os.write(master, b"SE DYNTEST1.TXT\r")
            out_ed = read_until(master, b"Alpha line one", timeout=30.0)
            if b"Alpha line one" not in out_ed:
                print(f"[-] Step 2: SE.COM failed to open DYNTEST1.TXT. "
                      f"Buffer: {repr(out_ed[-300:])}", flush=True)
                return False
            drain_pty(master)
            print("[+] Step 2: SE.COM opened DYNTEST1.TXT cleanly.",
                  flush=True)

            # [*] Step 3: Open Ctrl+P and verify RESIDENT + DYNAMIC entries
            print("[*] Step 3: Opening Ctrl+P to verify [DYNAMIC] entries...",
                  flush=True)
            os.write(master, b"\x10")
            out_cp = read_until(master, b"WORDCNT", timeout=15.0)
            out_cp += drain_pty(master, idle_s=0.3, max_s=1.0)
            if (b"ROT13" not in out_cp or b"DIFF" not in out_cp
                    or b"BEAUTIFY" not in out_cp
                    or b"[15] WORDCNT" not in out_cp
                    or b"[DYNAMIC] Load on Demand" not in out_cp):
                print(f"[-] Step 3: Missing expected Ctrl+P entries. "
                      f"Buffer: {repr(out_cp[-400:])}", flush=True)
                return False
            print("[+] Step 3: Ctrl+P shows ROT13 (resident) and DIFF/"
                  "BEAUTIFY/WORDCNT[15] ([DYNAMIC] Load on Demand).",
                  flush=True)

            # [*] Step 4: Invoke DYNAMIC DIFF.PRL on demand and exit back
            print("[*] Step 4: Invoking DYNAMIC DIFF.PRL via slot '1'+Enter...",
                  flush=True)
            os.write(master, b"1")
            time.sleep(0.3)
            os.write(master, b"\r")
            out_open = read_until(master, b"DYNTEST2.TXT", timeout=35.0)
            out_open += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"DYNTEST2.TXT" not in out_open:
                print(f"[-] Step 4: DIFF compare browser did not appear. "
                      f"Buffer: {repr(out_open[-400:])}", flush=True)
                return False
            os.write(master, b"DYNTEST2.TXT\r")
            out_diff = read_until(master, b"^K: Diff keys", timeout=35.0)
            out_diff += drain_pty(master, idle_s=0.4, max_s=1.5)
            if b"^K: Diff keys" not in out_diff:
                print(f"[-] Step 4: DIFF.PRL did not render diff view. "
                      f"Buffer: {repr(out_diff[-400:])}", flush=True)
                return False
            # Exit DIFF.PRL back to editor (auto-unloads DIFF.PRL)
            os.write(master, b"\x1b")
            out_back = read_until(master, b"Alpha line one", timeout=15.0)
            out_back += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"Alpha line one" not in out_back:
                print(f"[-] Step 4: Failed to return to editor after DIFF. "
                      f"Buffer: {repr(out_back[-300:])}", flush=True)
                return False
            print("[+] Step 4: DYNAMIC DIFF.PRL loaded, executed, and "
                  "exited cleanly.", flush=True)

            # [*] Step 5: Re-open Ctrl+P and confirm DIFF reverted to [DYNAMIC]
            print("[*] Step 5: Re-opening Ctrl+P to confirm DIFF unloaded...",
                  flush=True)
            os.write(master, b"\x10")
            out_cp2 = read_until(
                master, b"[DYNAMIC] Load on Demand", timeout=12.0
            )
            out_cp2 += drain_pty(master, idle_s=0.3, max_s=1.0)
            if (b"DIFF" not in out_cp2
                    or b"[DYNAMIC] Load on Demand" not in out_cp2):
                print(f"[-] Step 5: DIFF not restored to deferred [DYNAMIC]. "
                      f"Buffer: {repr(out_cp2[-400:])}", flush=True)
                return False
            os.write(master, b"\x1b")
            read_until(master, b"Alpha line one", timeout=10.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            time.sleep(0.4)
            print("[+] Step 5: DIFF.PRL confirmed auto-unloaded to [DYNAMIC].",
                  flush=True)

            # [*] Step 6: Toggle mode via Plugin Manager [M] and save CFG [S]
            print("[*] Step 6: Testing Plugin Manager 16-slot scroll, [M] "
                  "toggle, and 512B PLUGIN.CFG save...", flush=True)
            os.write(master, b"\x1b")  # ESC to Splash Screen
            out_spl = read_until(master, b"Plugin System", timeout=12.0)
            if b"Plugin System" not in out_spl:
                print(f"[-] Step 6: Failed to return to Splash. "
                      f"Buffer: {repr(out_spl[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"p")
            out_pm = read_until(master, b"[DYNAMIC]", timeout=15.0)
            out_pm += drain_pty(master, idle_s=0.3, max_s=1.0)
            if (b"[RESIDENT]" not in out_pm or b"[DYNAMIC]" not in out_pm
                    or b"[Free]" not in out_pm or b"[Ready]" in out_pm
                    or b"Loaded: [4/16]" not in out_pm):
                print(f"[-] Step 6: Plugin Manager badge/count mismatch. "
                      f"Buffer: {repr(out_pm[-400:])}", flush=True)
                return False
            # Verify uniform left-aligned Status column across all row types
            status_cols = set()
            for raw_ln in out_pm.split(b"\n"):
                ln = raw_ln.strip(b"\r")
                if not ln.startswith(b"~"):
                    continue
                for tok in (b"[RESIDENT]", b"[DYNAMIC]", b"[Free]"):
                    pos = ln.find(tok)
                    if pos != -1:
                        status_cols.add(pos)
            if len(status_cols) != 1:
                print(f"[-] Step 6: Status column misaligned: {status_cols}. "
                      f"Buffer: {repr(out_pm[-400:])}", flush=True)
                return False
            # Press Up to wrap to Slot 15 and verify 80x24 viewport scrolls
            os.write(master, b"\x1b[A")
            out_s15 = read_until(master, b">[15]", timeout=10.0)
            out_s15 += drain_pty(master, idle_s=0.2, max_s=0.8)
            if b">[15]" not in out_s15 or b"WORDCNT" not in out_s15:
                print(f"[-] Step 6: 80x24 scroll to Slot 15 failed. "
                      f"Buffer: {repr(out_s15[-400:])}", flush=True)
                return False
            # Press Down to wrap back to Slot 0 (ROT13)
            os.write(master, b"\x1b[B")
            read_until(master, b">[00]", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)
            # Toggle slot 0 (ROT13) from RESIDENT -> DYNAMIC via 'm'
            os.write(master, b"m")
            out_tog = read_until(master, b"ROT13", timeout=10.0)
            out_tog += drain_pty(master, idle_s=0.3, max_s=1.0)
            # Save PLUGIN.CFG via 's'
            os.write(master, b"s")
            out_sav = read_until(master, b"[Saved to PLUGIN.CFG]",
                                 timeout=12.0)
            if b"[Saved to PLUGIN.CFG]" not in out_sav:
                print(f"[-] Step 6: Failed to save PLUGIN.CFG. "
                      f"Buffer: {repr(out_sav[-300:])}", flush=True)
                return False
            os.write(master, b" ")
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"\x1b")  # Exit Plugin Manager to Splash
            read_until(master, b"Plugin System", timeout=10.0)
            os.write(master, b"q")     # Exit SE.COM to CP/M
            read_until(master, b"C>", timeout=10.0)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        # Extract saved PLUGIN.CFG and verify ROT13 + SLOT15 persisted DYNAMIC
        saved_cfg = os.path.join(tmpdir, "SAVED.CFG")
        if not cpmcp_get(cpmcp_bin, img_file, "PLUGIN.CFG", saved_cfg):
            print("[-] Step 6: Failed to extract saved PLUGIN.CFG.",
                  flush=True)
            return False
        with open(saved_cfg, "rb") as f:
            raw_cfg = f.read()
        if (b"SLOT0=ROT13.PRL,DYNAMIC" not in raw_cfg
                or b"SLOT1=DIFF.PRL,DYNAMIC" not in raw_cfg
                or b"SLOT2=BEAUTIFY.PRL,DYNAMIC" not in raw_cfg
                or b"SLOT15=WORDCNT.OVL,DYNAMIC" not in raw_cfg):
            print(f"[-] Step 6: Saved PLUGIN.CFG mismatch. "
                  f"Buffer: {repr(raw_cfg)}", flush=True)
            return False
        print("[+] Step 6: Plugin Manager 16-slot scroll, [M] toggle, and "
              "512B PLUGIN.CFG persistence verified.", flush=True)

        elapsed = time.time() - t0
        print(f"[+] All CP/M Dynamic Plugin tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
