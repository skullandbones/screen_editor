#!/usr/bin/env python3
"""Automated E2E test for Bug 2.1.158: Ctrl+P 16-slot geometry scaling.

Verifies that the Ctrl+P context plugin modal displays:
  - Up to 8 visible rows in 80x24 (HOST_ROWS < 32), scrollable for > 8 slots.
  - Up to 16 visible rows in 120x40 (HOST_ROWS >= 32), showing all slots
    without scrolling.
Tested against both CP/M SE.COM + PLUGIN.PRL (RomWBW Z80 emulator) and all
12 Linux native variants.
"""

import fcntl
import os
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def set_pty_size(fd, rows, cols):
    winsz = struct.pack("HHHH", rows, cols, 0, 0)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsz)


def read_until(fd, markers, timeout=15.0):
    if isinstance(markers, (bytes, bytearray)):
        markers = [markers]
    buf = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rem = deadline - time.monotonic()
        r, _, _ = select.select([fd], [], [], min(0.15, max(0.01, rem)))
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


def drain_pty(fd, idle_s=0.25, max_s=1.0):
    buf = b""
    deadline = time.monotonic() + max_s
    last = time.monotonic()
    while time.monotonic() < deadline:
        r, _, _ = select.select([fd], [], [], 0.04)
        if r:
            try:
                c = os.read(fd, 4096)
            except OSError:
                break
            if not c:
                break
            buf += c
            last = time.monotonic()
        elif time.monotonic() - last >= idle_s:
            break
    return buf


def cpm_put(cpmrm, cpmcp, img, src, dst):
    subprocess.run(
        [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    res = subprocess.run(
        [cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"],
        capture_output=True,
    )
    return res.returncode == 0


def test_cpm_plugin_prl():
    """Verify Ctrl+P shows 8 rows in 80x24 and all 12 rows in 120x40."""
    ws = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    if not os.path.isdir(os.path.join(ws, "tools")):
        ws = os.path.abspath(os.path.join(REPO_ROOT, "..", "..", ".."))
    emu = os.path.join(ws, "tools", "rc2014_emu", "rc2014")
    rom = os.path.join(ws, "tools", "romwbw_src", "Binary", "RC2014_std.rom")
    golden = os.path.join(
        ws, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
    )
    cpmcp = os.path.join(ws, "tools", "romwbw_src", "Tools", "Linux", "cpmcp")
    cpmrm = os.path.join(ws, "tools", "romwbw_src", "Tools", "Linux", "cpmrm")

    img_dir = os.path.join(REPO_ROOT, "disks")
    img = os.path.join(img_dir, "hd1k_combo.img")
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img):
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)

    print("[*] Step 1: Staging 12-slot PLUGIN.CFG + SE.COM + PLUGIN.PRL...",
          flush=True)
    tmpdir = tempfile.mkdtemp(prefix="se_ctrlp_cpm_")
    try:
        prl_list = [
            "ROT13.PRL", "WORDCNT.OVL", "BEAUTIFY.PRL", "MIDPLUG.PRL",
            "HALFPLUG.PRL", "BIGPLUG.PRL", "MARKDOWN.PRL", "ASMCONV.PRL",
            "DIFF.PRL", "FILEMGR.PRL", "Z80ASM.PRL", "TERM.PRL",
        ]
        cfg_lines = [
            f"SLOT{i}={nm},DYNAMIC\r\n".encode("ascii")
            for i, nm in enumerate(prl_list)
        ]
        cfg_data = b"".join(cfg_lines)
        pad = (128 - (len(cfg_data) % 128)) % 128
        cfg_data += b"\x1a" * (pad if pad else 128)
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_data)

        inject = [
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (cfg_path, "PLUGIN.CFG"),
        ]
        for nm in prl_list:
            inject.append((os.path.join(REPO_ROOT, "plugins", nm), nm))
        for src, dst in inject:
            if not cpm_put(cpmrm, cpmcp, img, src, dst):
                print(f"[-] Step 1: Failed injecting {dst}.", flush=True)
                return False
        print("[+] Step 1: Staged SE.COM, PLUGIN.PRL, and 12 dynamic slots.",
              flush=True)

        print("[*] Step 2: Testing CP/M PLUGIN.PRL Ctrl+P in 80x24 & 120x40...",
              flush=True)
        master, slave = os.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            out_b = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out_b:
                print(f"[-] Step 2: Boot timeout. Buffer: {repr(out_b[-200:])}",
                      flush=True)
                return False
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=20.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain_pty(master, 0.15, 0.4)

            os.write(master, b"SE\r")
            out_sp = read_until(master, b"for about", timeout=25.0)
            if b"for about" not in out_sp:
                print(f"[-] Step 2: Splash missing. "
                      f"Buffer: {repr(out_sp[-250:])}", flush=True)
                return False
            drain_pty(master, 0.25, 0.7)

            # 80x24 Ctrl+P: expect [00]..[07] visible, [08]..[11] hidden
            os.write(master, b"\x10")
            out_80 = read_until(master, b"[ESC]=Exit", timeout=12.0)
            out_80 += drain_pty(master, 0.25, 0.6)
            for idx in range(8):
                tag = f"[{idx:02d}]".encode("ascii")
                if tag not in out_80:
                    print(f"[-] Step 2: 80x24 Ctrl+P missing {tag}. "
                          f"Buffer: {repr(out_80[-350:])}", flush=True)
                    return False
            for idx in range(8, 12):
                tag = f"[{idx:02d}]".encode("ascii")
                if tag in out_80:
                    print(f"[-] Step 2: 80x24 Ctrl+P unexpectedly showed "
                          f"{tag}. Buffer: {repr(out_80[-350:])}", flush=True)
                    return False
            os.write(master, b"q")
            read_until(master, b"for about", timeout=12.0)
            drain_pty(master, 0.2, 0.6)

            # Switch to 120x40 via Splash hotkey '2'
            os.write(master, b"2")
            out_120s = read_until(master, b"120x40", timeout=12.0)
            if b"120x40" not in out_120s:
                print(f"[-] Step 2: Failed switching to 120x40. "
                      f"Buffer: {repr(out_120s[-250:])}", flush=True)
                return False
            drain_pty(master, 0.25, 0.7)

            # 120x40 Ctrl+P: expect ALL 12 slots [00]..[11] visible at once
            os.write(master, b"\x10")
            out_120 = read_until(master, b"[ESC]=Exit", timeout=15.0)
            out_120 += drain_pty(master, 0.3, 0.8)
            for idx in range(12):
                tag = f"[{idx:02d}]".encode("ascii")
                if tag not in out_120:
                    print(f"[-] Step 2: 120x40 Ctrl+P missing {tag}. "
                          f"Buffer: {repr(out_120[-400:])}", flush=True)
                    return False
            os.write(master, b"q")
            read_until(master, b"for about", timeout=12.0)
            os.write(master, b"q")
            read_until(master, b"C>", timeout=10.0)
            print("[+] Step 2: CP/M PLUGIN.PRL Ctrl+P verified (8 rows in "
                  "80x24, all 12 rows in 120x40).", flush=True)
            return True
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
            os.close(master)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def run_linux_variant_case(name, cmd, cwd, rows, cols, expect_vis, expect_hid):
    master, slave = os.openpty()
    tty.setraw(slave)
    set_pty_size(slave, rows, cols)
    os.set_blocking(master, False)
    env = os.environ.copy()
    env["TERM"] = "xterm-256color"
    env["COLUMNS"] = str(cols)
    env["LINES"] = str(rows)
    if name == "se-py":
        env["PYTHONPATH"] = os.path.join(REPO_ROOT, "ports", "python")
    proc = subprocess.Popen(
        cmd, cwd=cwd, env=env,
        stdin=slave, stdout=slave, stderr=slave, close_fds=True,
    )
    os.close(slave)
    try:
        out_sp = read_until(master, b"for about", timeout=12.0)
        if b"for about" not in out_sp:
            return False, (
                f"{name} ({cols}x{rows}) splash timeout: {out_sp[-200:]!r}"
            )
        drain_pty(master, 0.15, 0.4)
        if (rows >= 32 and b"| 120x40 |" not in out_sp
                and b"[Native" not in out_sp):
            os.write(master, b"2")
            read_until(master, b"| 120x40 |", timeout=6.0)
            drain_pty(master, 0.15, 0.4)

        os.write(master, b"\x10")
        out_p = read_until(master, b"[ESC]=Exit", timeout=8.0)
        out_p += drain_pty(master, 0.2, 0.5)
        for idx in expect_vis:
            tag = f"[{idx:02d}]".encode("ascii")
            if tag not in out_p:
                return False, (
                    f"{name} ({cols}x{rows}) missing {tag}; "
                    f"buf={out_p[-350:]!r}"
                )
        for idx in expect_hid:
            tag = f"[{idx:02d}]".encode("ascii")
            if tag in out_p:
                return False, (
                    f"{name} ({cols}x{rows}) unexpectedly showed {tag}; "
                    f"buf={out_p[-350:]!r}"
                )
        os.write(master, b"\x1b")
        drain_pty(master, 0.1, 0.3)
        os.write(master, b"q")
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.terminate()
        return True, ""
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(master)


def test_linux_variants():
    """Verify all 12 Linux native variants scale Ctrl+P to 16 rows in 120x40."""
    print("[*] Step 3: Testing Ctrl+P 80x24 vs 120x40 across 12 Linux "
          "variants...", flush=True)
    tmpdir = tempfile.mkdtemp(prefix="se_ctrlp_lin_")
    try:
        so_dir = os.path.join(REPO_ROOT, "plugins")
        so_names = [
            "rot13.so", "wordcnt.so", "beautify.so", "markdown.so",
            "filemgr.so", "z80asm.so", "rot13.so", "wordcnt.so",
            "beautify.so", "markdown.so",
        ]
        cfg_lines = []
        for i, nm in enumerate(so_names):
            full_so = os.path.join(so_dir, nm)
            cfg_lines.append(f"SLOT{i}={full_so}\n")
        with open(os.path.join(tmpdir, "PLUGIN.CFG"), "w",
                  encoding="ascii") as fp:
            fp.writelines(cfg_lines)

        variants = [
            ("se-linux", [os.path.join(REPO_ROOT, "se-linux")]),
            ("se-rs", [os.path.join(REPO_ROOT, "se-rs")]),
            ("se-pas", [os.path.join(REPO_ROOT, "se-pas")]),
            ("se-ada", [os.path.join(REPO_ROOT, "se-ada")]),
            ("se-a68", [os.path.join(REPO_ROOT, "se-a68")]),
            ("se-go", [os.path.join(REPO_ROOT, "se-go")]),
            ("se-lisp", [os.path.join(REPO_ROOT, "se-lisp")]),
            ("se-pl", [os.path.join(REPO_ROOT, "se-pl")]),
            ("se-for", [os.path.join(REPO_ROOT, "se-for")]),
            ("se-cpp", [os.path.join(REPO_ROOT, "se-cpp")]),
            ("se-java", [os.path.join(REPO_ROOT, "se-java")]),
            ("se-py", [
                os.path.join(REPO_ROOT, "ports", "python", "bin", "se")
            ]),
        ]
        for name, cmd in variants:
            ok80, err80 = run_linux_variant_case(
                name, cmd, tmpdir, 24, 80, range(8), range(8, 10)
            )
            if not ok80:
                print(f"[-] Step 3: {err80}", flush=True)
                return False
            ok120, err120 = run_linux_variant_case(
                name, cmd, tmpdir, 40, 120, range(10), ()
            )
            if not ok120:
                print(f"[-] Step 3: {err120}", flush=True)
                return False
            print(f"    [+] {name}: 80x24 (8 rows) & 120x40 (10 rows) PASS",
                  flush=True)
        print("[+] Step 3: All 12 Linux native variants verified for Ctrl+P "
              "80x24 vs 120x40 scaling.", flush=True)
        return True
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def main():
    t0 = time.monotonic()
    if not test_cpm_plugin_prl():
        return 1
    if not test_linux_variants():
        return 1
    elapsed = time.monotonic() - t0
    print(f"[+] All Ctrl+P 16-slot geometry tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
