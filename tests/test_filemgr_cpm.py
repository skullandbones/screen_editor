#!/usr/bin/env python3
"""
tests/test_filemgr_cpm.py - Automated RomWBW E2E Test for FILEMGR.PRL

Validates Phase 1 of FILEMGR.PRL (16K Far RAM, DYNAMIC) under SE.COM:
1. Dynamic launch from Splash Ctrl+P in 80x24 two-pane mode.
2. Directory scan, tagging ('T'), sort cycling ('S'), Quick Viewer ('V'/'H'),
   and file Copy ('C' -> COPY1.TXT).
3. 120x40 three-pane layout with live Stats Panel ('DRIVE :', 'FILES :').
4. Direct [E]dit into SE.COM via Host API +119 (TRAMP_OPEN_FILE_TARGET).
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


def run_test():
    t0 = time.time()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    workspace_root = os.path.abspath(os.path.join(repo_root, "..", ".."))
    if not os.path.isdir(os.path.join(workspace_root, "tools")):
        ws3 = os.path.abspath(os.path.join(repo_root, "..", "..", ".."))
        if os.path.isdir(os.path.join(ws3, "tools")):
            workspace_root = ws3
        else:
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

    print("[*] Step 1: Preparing workspace disk image and test files...",
          flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmpdir = tempfile.mkdtemp(prefix="se_fm_")
    try:
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        cfg_data = b"SLOT0=FILEMGR.PRL,DYNAMIC\r\n"
        cfg_data += b"\x1a" * (256 - len(cfg_data))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_data)

        alpha_path = os.path.join(tmpdir, "ALPHA.TXT")
        with open(alpha_path, "wb") as fp:
            fp.write(b"ALPHA_CANARY_LINE_ONE\r\nSECOND_LINE_ALPHA\r\n")

        beta_path = os.path.join(tmpdir, "BETA.ASM")
        with open(beta_path, "wb") as fp:
            fp.write(b"; BETA ASM FILE\r\n\tLD A,55H\r\n\tRET\r\n")

        files = [
            (os.path.join(repo_root, "SE.COM"), "SE.COM"),
            (os.path.join(repo_root, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(repo_root, "plugins", "FILEMGR.PRL"), "FILEMGR.PRL"),
            (cfg_path, "PLUGIN.CFG"),
            (alpha_path, "ALPHA.TXT"),
            (beta_path, "BETA.ASM"),
        ]
        for src, dst in files:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, src, dst):
                print(f"[-] Step 1: Failed injecting {dst}.", flush=True)
                return False
        # Ensure COPY1.TXT (user 0) and ALPHA.TXT/BETA.ASM (user 1) clean
        for stale in ("0:COPY1.TXT", "1:ALPHA.TXT", "1:BETA.ASM"):
            subprocess.run(
                [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, stale],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        print("[+] Step 1: Injected SE.COM, FILEMGR.PRL, and fixtures.",
              flush=True)

        print("[*] Step 2: Booting RomWBW and launching SE.COM...", flush=True)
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
            out_b = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out_b:
                print(f"[-] Step 2: Boot timeout. Buffer: {repr(out_b[-250:])}",
                      flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c\r")
            if b"B>" not in read_until(master, b"B>", timeout=20.0):
                print("[-] Step 2: CP/M prompt timeout.", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)
            os.write(master, b"SE\r")
            out_sp = read_until(master, b"for about", timeout=25.0)
            if b"for about" not in out_sp:
                print(f"[-] Step 2: Splash missing. "
                      f"Buffer: {repr(out_sp[-250:])}", flush=True)
                return False
            drain_pty(master)
            print("[+] Step 2: SE.COM splash rendered cleanly.", flush=True)

            print("[*] Step 3: Launching DYNAMIC FILEMGR.PRL (80x24)...",
                  flush=True)
            os.write(master, b"\x10")
            out_cp = read_until(master, b"FILEMGR", timeout=15.0)
            if b"FILEMGR" not in out_cp:
                print(f"[-] Step 3: FILEMGR missing in Ctrl+P. "
                      f"Buffer: {repr(out_cp[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.15, max_s=0.5)
            os.write(master, b"\r")
            out_fm = read_until(master, b"FILEMGR.PRL", timeout=25.0)
            out_fm += drain_pty(master, idle_s=0.35, max_s=1.5)
            exp_h80 = (
                b" [FILEMGR]  | Src:C0: Mask:*.* Sort:Name      "
                b"| Dst:C0:  Pane:Src               "
            )
            if (exp_h80 not in out_fm or b"ALPHA" not in out_fm
                    or b"80x24" not in out_fm
                    or b"Switch Pane" in out_fm
                    or b"Press ^K for Help" in out_fm):
                print(f"[-] Step 3: FILEMGR 80x24 header/layout mismatch. "
                      f"Buffer: {repr(out_fm[:320])}", flush=True)
                return False
            print("[+] Step 3: FILEMGR.PRL 80x24 pane-aligned header & clean "
                  "bottom bar verified.", flush=True)

            print("[*] Step 4: Testing Tag ('T'), Sort ('S'), View ('V'/'H'), "
                  "and Copy ('C')...", flush=True)
            os.write(master, b"t")
            out_t = read_until(master, b"Tag:1", timeout=10.0)
            if b"Tag:1" not in out_t:
                print(f"[-] Step 4: Tagging failed. "
                      f"Buffer: {repr(out_t[-250:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.2, max_s=0.6)

            os.write(master, b"s")
            out_s = read_until(master, b"Sort:Ext", timeout=10.0)
            if b"Sort:Ext" not in out_s:
                print(f"[-] Step 4: Sort cycle failed. "
                      f"Buffer: {repr(out_s[-250:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.2, max_s=0.6)
            # Cycle back to Name sort (Ext -> Size -> Name)
            os.write(master, b"s")
            read_until(master, b"Sort:Size", timeout=8.0)
            os.write(master, b"s")
            read_until(master, b"Sort:Name", timeout=8.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)

            # Quick Viewer on highlighted file (ALPHA.TXT)
            os.write(master, b"v")
            out_v = read_until(master, b"[FILEMGR VIEW]", timeout=12.0)
            if b"[FILEMGR VIEW]" not in out_v:
                print(f"[-] Step 4: Viewer failed. "
                      f"Buffer: {repr(out_v[-250:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"h")
            out_hx = read_until(master, b"Mode: HEX", timeout=10.0)
            if b"Mode: HEX" not in out_hx:
                print(f"[-] Step 4: Hex toggle failed. "
                      f"Buffer: {repr(out_hx[-250:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"q")
            read_until(master, b"[FILEMGR]", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)

            # Log Drive modal on Dst pane: verify fixed-width [          ]
            # and cursor strictly inside [ ] at row 12 col 19, then log C1:
            os.write(master, b"\t")
            read_until(master, b"Pane:Dst", timeout=10.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)
            os.write(master, b"l")
            out_ld = read_until(master, b"[          ]", timeout=10.0)
            out_ld += drain_pty(master, idle_s=0.2, max_s=0.5)
            if (b"[          ]" not in out_ld or b"[]" in out_ld
                    or b"\x1b[12;19H" not in out_ld):
                print(f"[-] Step 4: Log Drive edit box/cursor mismatch. "
                      f"Buffer: {repr(out_ld[-300:])}", flush=True)
                return False
            os.write(master, b"C1\r")
            out_c1 = read_until(master, b"Dst:C1:", timeout=12.0)
            if b"Dst:C1:" not in out_c1:
                print(f"[-] Step 4: Failed to log Dst pane to C1:. "
                      f"Buffer: {repr(out_c1[-250:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.2, max_s=0.6)

            # Switch back to Src pane, move up to row 0 (ALPHA.TXT), and Copy:
            # Verify Copy modal defaults to [C1:...] with cursor inside
            # and omits "Enter=same name", then press Return to copy to C1:
            os.write(master, b"\x1b[D")
            read_until(master, b"Pane:Src", timeout=10.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)
            os.write(master, b"\x1b[A")
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"c")
            out_c = read_until(master, b"[C1:", timeout=10.0)
            out_c += drain_pty(master, idle_s=0.2, max_s=0.5)
            exp_cbox = b"[C1:                   ]"
            if (b"Copy To" not in out_c or exp_cbox not in out_c
                    or b"\x1b[12;22H" not in out_c
                    or b"Enter=same name" in out_c
                    or b"press enter" in out_c.lower()):
                print(f"[-] Step 4: Copy modal default/text mismatch. "
                      f"Buffer: {repr(out_c[-300:])}", flush=True)
                return False
            os.write(master, b"\r")
            out_cp1 = read_until(master, b"Dst:C1:", timeout=15.0)
            out_cp1 += drain_pty(master, idle_s=0.25, max_s=0.8)
            if (b"ALPHA   .TXT" not in out_cp1
                    or b"Copying [|]" not in out_cp1):
                print(f"[-] Step 4: Default C1: copy / spinner failed. "
                      f"Buffer: {repr(out_cp1[-300:])}", flush=True)
                return False

            # Copy with edited drive:user (backspace C1: -> C0:COPY1.TXT)
            os.write(master, b"c")
            read_until(master, b"[C1:", timeout=10.0)
            drain_pty(master, idle_s=0.15, max_s=0.4)
            os.write(master, b"\x08\x08\x08C0:COPY1.TXT\r")
            out_cp2 = read_until(master, b"COPY1   .TXT", timeout=15.0)
            out_cp2 += drain_pty(master, idle_s=0.2, max_s=0.5)
            if (b"COPY1   .TXT" not in out_cp2
                    or b"Copying [|]" not in out_cp2):
                print(f"[-] Step 4: COPY1.TXT / spinner missing after copy. "
                      f"Buffer: {repr(out_cp2[-300:])}", flush=True)
                return False

            # Copy ALPHA.TXT -> C0:DELME.TXT then Delete to verify Delete spin
            os.write(master, b"c")
            read_until(master, b"[C1:", timeout=10.0)
            drain_pty(master, idle_s=0.15, max_s=0.4)
            os.write(master, b"\x08\x08\x08C0:DELME.TXT\r")
            read_until(master, b"DELME   .TXT", timeout=15.0)
            drain_pty(master, idle_s=0.2, max_s=0.5)
            os.write(master, b"f")
            read_until(master, b"Filter Mask", timeout=10.0)
            os.write(master, b"DELME.TXT\r")
            read_until(master, b"Files:1", timeout=15.0)
            drain_pty(master, idle_s=0.2, max_s=0.5)
            os.write(master, b"d")
            read_until(master, b"Delete", timeout=10.0)
            os.write(master, b"y")
            out_del = read_until(master, b"Files:0", timeout=15.0)
            out_del += drain_pty(master, idle_s=0.2, max_s=0.5)
            if b"Delete  [|]" not in out_del:
                print(f"[-] Step 4: Delete spinner missing. "
                      f"Buffer: {repr(out_del[-300:])}", flush=True)
                return False
            os.write(master, b"f")
            read_until(master, b"Filter Mask", timeout=10.0)
            os.write(master, b"*.*\r")
            read_until(master, b"ALPHA", timeout=15.0)
            drain_pty(master)
            # Full-screen Ctrl+K Help in 80x24 mode
            os.write(master, b"\x0b")
            out_h80 = read_until(master, b"Press any key", timeout=15.0)
            out_h80 += drain_pty(master, idle_s=0.25, max_s=0.8)
            if (b"Keyboard Reference & Usage Guide (80x24)" not in out_h80
                    or b"J1 -> J1: (Drive J, User 1)" not in out_h80
                    or b"Press any key" not in out_h80):
                print(f"[-] Step 4: 80x24 Ctrl+K help missing or truncated. "
                      f"Buffer: {repr(out_h80[-350:])}", flush=True)
                return False
            os.write(master, b" ")
            read_until(master, b"[FILEMGR]", timeout=12.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)
            print("[+] Step 4: Tag, Sort, View, Copy, and 80x24 Ctrl+K "
                  "help verified.", flush=True)

            print("[*] Step 5: Switching to 120x40 and verifying 3-pane "
                  "FILEMGR.PRL...", flush=True)
            os.write(master, b"q")
            read_until(master, b"for about", timeout=12.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"c")
            read_until(master, b"Toggle Option", timeout=10.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)
            os.write(master, b"1")
            read_until(master, b"120x40", timeout=8.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)
            os.write(master, b"\x1b")
            read_until(master, b"for about", timeout=12.0)
            drain_pty(master, idle_s=0.25, max_s=0.8)

            os.write(master, b"\x10")
            out_cp2 = read_until(master, b"FILEMGR", timeout=12.0)
            if b"FILEMGR" not in out_cp2:
                print(f"[-] Step 5: Ctrl+P missing FILEMGR in 120x40. "
                      f"Buffer: {repr(out_cp2[-300:])}", flush=True)
                return False
            drain_pty(master, idle_s=0.2, max_s=0.6)
            os.write(master, b"\r")
            out_w = read_until(master, b"TAGGED:", timeout=20.0)
            out_w += drain_pty(master, idle_s=0.35, max_s=1.2)
            exp_h120 = (
                b" [FILEMGR]      | Src:C0: Mask:*.* Sort:Name          "
                b"| Dst:C0:  Pane:Src                   "
                b"| Stats                     "
            )
            if (exp_h120 not in out_w or b"120x40" not in out_w
                    or b"DRIVE :" not in out_w or b"TAGGED:" not in out_w
                    or b"Switch Pane" in out_w
                    or b"Press ^K for Help" in out_w):
                print(f"[-] Step 5: 120x40 pane-aligned header/Stats mismatch. "
                      f"Buffer: {repr(out_w[:350])}", flush=True)
                return False
            # Full-screen Ctrl+K Help in 120x40 wide mode
            os.write(master, b"\x0b")
            out_h120 = read_until(master, b"Press any key", timeout=20.0)
            out_h120 += drain_pty(master, idle_s=0.3, max_s=1.0)
            if (b"Usage Guide (120x40 Wide Mode)" not in out_h120
                    or b"J1   -> logs J1: (Drive J, User 1)" not in out_h120
                    or b"Dual-Pane Tip:" not in out_h120
                    or b"Press any key" not in out_h120):
                print(f"[-] Step 5: 120x40 Ctrl+K help missing or truncated. "
                      f"Buffer: {repr(out_h120[-400:])}", flush=True)
                return False
            os.write(master, b" ")
            read_until(master, b"TAGGED:", timeout=15.0)
            drain_pty(master, idle_s=0.2, max_s=0.6)
            print("[+] Step 5: 120x40 three-pane layout & 120x40 Ctrl+K "
                  "help verified.", flush=True)

            print("[*] Step 6: Filtering to ALPHA.TXT and pressing 'E' to "
                  "open in SE.COM via Host API +119...", flush=True)
            os.write(master, b"f")
            out_fl = read_until(master, b"Filter Mask", timeout=10.0)
            if b"Filter Mask" not in out_fl:
                print(f"[-] Step 6: Filter prompt missing. "
                      f"Buffer: {repr(out_fl[-250:])}", flush=True)
                return False
            os.write(master, b"ALPHA.TXT\r")
            out_f2 = read_until(master, b"Files:1", timeout=15.0)
            out_f2 += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"Files:1" not in out_f2 or b"ALPHA" not in out_f2:
                print(f"[-] Step 6: Filter ALPHA.TXT failed. "
                      f"Buffer: {repr(out_f2[-300:])}", flush=True)
                return False
            os.write(master, b"e")
            out_ed = read_until(master, b"ALPHA_CANARY_LINE_ONE", timeout=20.0)
            out_ed += drain_pty(master, idle_s=0.35, max_s=1.2)
            if (b"ALPHA_CANARY_LINE_ONE" not in out_ed
                    or b"ALPHA.TXT" not in out_ed):
                print(f"[-] Step 6: Host API +119 direct edit failed. "
                      f"Buffer: {repr(out_ed[-350:])}", flush=True)
                return False
            os.write(master, b"\x11")
            if b"C>" not in read_until(master, b"C>", timeout=10.0):
                print("[-] Step 6: Clean exit to C> failed.", flush=True)
                return False
            print("[+] Step 6: Filter + ALPHA.TXT direct edit in SE.COM "
                  "(unmodified) and clean exit verified.", flush=True)

        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
            os.close(master)

        print("[*] Step 7: Verifying copied files on CP/M disk image...",
              flush=True)
        for cpm_spec, local_nm in (
            ("1:ALPHA.TXT", "out_u1_alpha.txt"),
            ("0:COPY1.TXT", "out_u0_copy1.txt"),
        ):
            out_p = os.path.join(tmpdir, local_nm)
            res = subprocess.run(
                [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, cpm_spec, out_p],
                capture_output=True,
            )
            if res.returncode != 0 or not os.path.isfile(out_p):
                print(f"[-] Step 7: Missing {cpm_spec} on disk. "
                      f"Buffer: {repr(res.stderr)}", flush=True)
                return False
            with open(out_p, "rb") as fp:
                data = fp.read()
            if b"ALPHA_CANARY_LINE_ONE" not in data:
                print(f"[-] Step 7: Content mismatch in {cpm_spec}. "
                      f"Buffer: {repr(data[:120])}", flush=True)
                return False
        print("[+] Step 7: Both 1:ALPHA.TXT (default C1: Enter) and "
              "0:COPY1.TXT (edited C0:) verified on disk.", flush=True)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    elapsed = time.time() - t0
    print(f"[+] All FILEMGR.PRL CP/M E2E tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
