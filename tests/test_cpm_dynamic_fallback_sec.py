#!/usr/bin/env python3
"""
tests/test_cpm_dynamic_fallback_sec.py - Dynamic Fallback & SEC.COM E2E Test

Validates:
1. SE.COM graceful recovery when invoking a DYNAMIC slot whose .PRL binary is
   missing on disk (no crash, document intact, slot remains deferred [DYN]).
2. SEC.COM full dynamic plugin lifecycle: deferred registration from 256B
   PLUGIN.CFG, Ctrl+P [DYN] Load on Demand display, on-demand MIDPLUG.PRL
   (8K Far RAM) load and modal execution, and post-exit auto-unload back to
   [DYN] Load on Demand.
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
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file,
         f"0:{cpm_name.upper()}", f"0:{cpm_name.lower()}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    res = subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, local_path,
         f"0:{cpm_name.upper()}"],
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

    # [*] Step 1: Prepare disk with SE.COM, SEC.COM, missing-PRL PLUGIN.CFG
    print("[*] Step 1: Preparing disk with SE.COM, SEC.COM, and test cfg...",
          flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmpdir = tempfile.mkdtemp(prefix="se_fbsec_")
    try:
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        with open(cfg_path, "wb") as f:
            f.write(
                b"SLOT0=NOEXIST.PRL,DYNAMIC\r\n"
                b"SLOT1=MIDPLUG.PRL,DYNAMIC\r\n"
            )
        doc_path = os.path.join(tmpdir, "DYNSEC.TXT")
        with open(doc_path, "wb") as f:
            f.write(b"Hello World\r\nSecond line intact\r\n")

        # Ensure NOEXIST.PRL is absent on disk
        subprocess.run(
            [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:NOEXIST.PRL"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        files = [
            (os.path.join(repo_root, "SE.COM"), "SE.COM"),
            (os.path.join(repo_root, "SEC.COM"), "SEC.COM"),
            (os.path.join(repo_root, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(repo_root, "plugins", "MIDPLUG.PRL"),
             "MIDPLUG.PRL"),
            (cfg_path, "PLUGIN.CFG"),
            (doc_path, "DYNSEC.TXT"),
        ]
        for src, dst in files:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, src, dst):
                print(f"[-] Step 1: Failed to inject {dst}.", flush=True)
                return False
        print("[+] Step 1: Injected SE.COM, SEC.COM, plugins, and cfg.",
              flush=True)

        # [*] Step 2: Boot RomWBW and test SE.COM missing-binary fallback
        print("[*] Step 2: Testing SE.COM missing-binary DYNAMIC fallback...",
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

            os.write(master, b"SE DYNSEC.TXT\r")
            out_ed = read_until(master, b"Hello World", timeout=30.0)
            if b"Hello World" not in out_ed:
                print(f"[-] Step 2: SE.COM failed to open DYNSEC.TXT. "
                      f"Buffer: {repr(out_ed[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.3, max_s=1.0)

            # Open Ctrl+P and invoke slot 0 (NOEXIST.PRL)
            os.write(master, b"\x10")
            out_cp = read_until(master, b"[Down]=Select", timeout=15.0)
            out_cp += drain_pty(master, idle_s=0.2, max_s=0.8)
            if b"NOEXIST" not in out_cp or b"[DYNAMIC]" not in out_cp:
                print(f"[-] Step 2: NOEXIST [DYNAMIC] missing in Ctrl+P. "
                      f"Buffer: {repr(out_cp[-300:])}", flush=True)
                return False
            os.write(master, b"\r")  # Attempt to load missing NOEXIST.PRL
            out_rec = read_until(master, b"Hello World", timeout=15.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"Hello World" not in out_rec:
                print(f"[-] Step 2: SE.COM did not recover after missing PRL. "
                      f"Buffer: {repr(out_rec[-300:])}", flush=True)
                return False

            # Re-open Ctrl+P and confirm NOEXIST is still [DYNAMIC]
            os.write(master, b"\x10")
            out_cp2 = read_until(master, b"[Down]=Select", timeout=12.0)
            out_cp2 += drain_pty(master, idle_s=0.2, max_s=0.8)
            if b"NOEXIST" not in out_cp2 or b"[DYNAMIC]" not in out_cp2:
                print(f"[-] Step 2: NOEXIST deferred state corrupted. "
                      f"Buffer: {repr(out_cp2[-300:])}", flush=True)
                return False
            os.write(master, b"\x1b")
            read_until(master, b"Hello World", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"\x11")  # Exit SE.COM to C>
            out_exit = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in out_exit:
                print(f"[-] Step 2: SE.COM failed to exit cleanly. "
                      f"Buffer: {repr(out_exit[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.2, max_s=0.6)
            print("[+] Step 2: SE.COM recovered cleanly from missing DYNAMIC "
                  "PRL and preserved deferred slot.", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        # [*] Step 3: Fresh boot for SEC.COM DYNAMIC MIDPLUG.PRL lifecycle
        print("[*] Step 3: Testing SEC.COM DYNAMIC MIDPLUG.PRL load, exec, "
              "and auto-unload...", flush=True)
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
            read_until(master, b"Boot [H=Help]:", timeout=20.0)
            time.sleep(0.3)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=20.0)
            time.sleep(0.3)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            time.sleep(0.3)
            drain_pty(master, idle_s=0.15, max_s=0.5)

            os.write(master, b"SEC\r")
            out_spl = read_until(master, b"Plugin System", timeout=35.0)
            out_spl += drain_pty(master, idle_s=0.4, max_s=1.2)
            if b"Plugin System" not in out_spl:
                print(f"[-] Step 3: SEC.COM Splash Screen timeout. "
                      f"Buffer: {repr(out_spl[-300:])}", flush=True)
                return False
            os.write(master, b"e")
            out_ed2 = read_until(master, b"^K: Editor keys", timeout=15.0)
            if b"^K: Editor keys" not in out_ed2:
                print(f"[-] Step 3: SEC.COM failed to enter editor mode. "
                      f"Buffer: {repr(out_ed2[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"Hello World")
            out_sec = read_until(master, b"Hello World", timeout=10.0)
            if b"Hello World" not in out_sec:
                print(f"[-] Step 3: SEC.COM failed to type Hello World. "
                      f"Buffer: {repr(out_sec[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.3, max_s=1.0)

            # Open Ctrl+P in SEC.COM and verify MIDPLUG [DYNAMIC]
            os.write(master, b"\x10")
            out_scp = read_until(master, b"[Down]=Select", timeout=15.0)
            out_scp += drain_pty(master, idle_s=0.2, max_s=0.8)
            if (b"MIDPLUG" not in out_scp
                    or b"[DYNAMIC] Load on Demand" not in out_scp):
                print(f"[-] Step 3: SEC.COM Ctrl+P missing MIDPLUG [DYNAMIC]. "
                      f"Buffer: {repr(out_scp[-400:])}", flush=True)
                return False

            # Select slot 1 (MIDPLUG.PRL) and execute
            os.write(master, b"1")
            time.sleep(0.3)
            os.write(master, b"\r")
            out_mp = read_until(master, b"MIDPLUG", timeout=25.0)
            out_mp += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"MIDPLUG" not in out_mp:
                print(f"[-] Step 3: SEC.COM DYNAMIC MIDPLUG did not render. "
                      f"Buffer: {repr(out_mp[-400:])}", flush=True)
                return False

            # Dismiss MIDPLUG modal (triggers auto-unload in SEC.COM)
            os.write(master, b" ")
            read_until(master, b"Hello World", timeout=15.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)

            # Re-open Ctrl+P and verify MIDPLUG reverted to [DYNAMIC]
            os.write(master, b"\x10")
            out_scp2 = read_until(master, b"[Down]=Select", timeout=15.0)
            out_scp2 += drain_pty(master, idle_s=0.2, max_s=0.8)
            if (b"MIDPLUG" not in out_scp2
                    or b"[DYNAMIC] Load on Demand" not in out_scp2):
                print(f"[-] Step 3: SEC.COM MIDPLUG did not auto-unload. "
                      f"Buffer: {repr(out_scp2[-400:])}", flush=True)
                return False
            os.write(master, b"\x1b")
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"\x11")  # Ctrl+Q (dirty -> press 'n' to discard)
            out_q = read_until(master, [b"C>", b"[N]o", b"Discard"],
                               timeout=10.0)
            if b"C>" not in out_q:
                os.write(master, b"n")
                read_until(master, b"C>", timeout=10.0)
            print("[+] Step 3: SEC.COM DYNAMIC MIDPLUG.PRL loaded, executed, "
                  "and auto-unloaded cleanly.", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        elapsed = time.time() - t0
        print(f"[+] All Dynamic Fallback & SEC.COM tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
