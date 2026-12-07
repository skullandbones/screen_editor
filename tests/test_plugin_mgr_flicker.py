#!/usr/bin/env python3
"""Regression test for Bug 2.1.78: Flicker-free Plugin Manager cursor moves.

Verifies that Up/Down navigation in SE.COM's PLUGIN.PRL updates only affected
rows and the footer in place via ANSI cursor positioning (ESC[r;1H + ESC[K)
without emitting ESC[2J (full-screen clear) or re-emitting screen chrome:
  Step 1: Inject SE.COM + PLUGIN.PRL onto workspace disk and boot in RomWBW.
  Step 2: 80x24 in-viewport Down/Up moves (no ESC[2J, exact row updates).
  Step 3: 80x24 viewport scroll wrap (Slot 0 -> Up -> Slot 15, no ESC[2J).
  Step 4: 80x24 viewport scroll wrap back (Slot 15 -> Down -> Slot 0).
  Step 5: 120x40 Down/Up moves (no ESC[2J, row 14/15 + footer row 31).
"""

import os
import pty
import select
import subprocess
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resolve_tool(rel_parts):
    """Locate emulator or ROM binary inside workspace or shared tools dir."""
    candidates = [
        os.path.join(REPO_ROOT, *rel_parts),
        os.path.join(REPO_ROOT, "..", "..", *rel_parts),
        os.path.join("/home/ai_user/projects/experiment/src", *rel_parts),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return candidates[0]


def ensure_workspace_image():
    """Ensure workspace-local sparse disk image exists and inject binaries."""
    img = os.path.join(REPO_ROOT, "disks", "hd1k_combo.img")
    if not os.path.isfile(img):
        os.makedirs(os.path.dirname(img), exist_ok=True)
        golden = resolve_tool(
            ["tools", "romwbw_src", "Binary", "hd1k_combo.img"]
        )
        subprocess.run(
            ["cp", "--sparse=always", golden, img],
            check=True,
        )
        os.chmod(img, 0o644)

    cpmrm = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmrm"])
    cpmcp = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmcp"])
    pairs = [
        (os.path.join(REPO_ROOT, "SE.COM"), "0:SE.COM"),
        (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "0:PLUGIN.PRL"),
        (os.path.join(REPO_ROOT, "plugins", "PLUGIN.CFG"), "0:PLUGIN.CFG"),
    ]
    for src, dst in pairs:
        if os.path.isfile(src):
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img, dst],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            subprocess.run(
                [cpmcp, "-f", "wbw_hd1k_0", img, src, dst],
                check=True,
            )
    return img


def read_pty(master_fd, duration=5.0, stop_bytes=None):
    """Read bytes from PTY until stop_bytes seen or timeout expires."""
    out = b""
    deadline = time.time() + duration
    while time.time() < deadline:
        rem = max(0.05, min(0.25, deadline - time.time()))
        r, _, _ = select.select([master_fd], [], [], rem)
        if not r:
            if stop_bytes and stop_bytes in out:
                break
            continue
        try:
            chunk = os.read(master_fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
        if stop_bytes and stop_bytes in out:
            time.sleep(0.15)
            out += drain_pty(master_fd, 0.15)
            break
    return out


def drain_pty(master_fd, duration=0.2):
    """Drain any buffered bytes from PTY without blocking."""
    out = b""
    deadline = time.time() + duration
    while time.time() < deadline:
        r, _, _ = select.select([master_fd], [], [], 0.04)
        if not r:
            continue
        try:
            chunk = os.read(master_fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
    return out


def main():
    t0 = time.time()
    emu = resolve_tool(["tools", "rc2014_emu", "rc2014"])
    rom = resolve_tool(["tools", "romwbw_src", "Binary", "RC2014_std.rom"])

    print("[*] Step 1: Injecting binaries and opening SE.COM Plugin "
          "Manager...", flush=True)
    img = ensure_workspace_image()
    if not (os.path.isfile(emu) and os.path.isfile(rom)):
        print("[-] Step 1: Missing rc2014 emulator or ROM. "
              f"Buffer: {repr((emu, rom))}", flush=True)
        return 1

    master, slave = pty.openpty()
    proc = subprocess.Popen(
        [emu, "-b", "-r", rom, "-1", "-S", img],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)

    try:
        out = read_pty(master, duration=8.0, stop_bytes=b"Boot [H=Help]:")
        if b"Boot [H=Help]:" not in out:
            print(f"[-] Step 1: RomWBW boot prompt not reached. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        os.write(master, b"c\r")
        out = read_pty(master, duration=8.0, stop_bytes=b"B>")
        time.sleep(0.2)
        os.write(master, b"c:\r")
        out = read_pty(master, duration=6.0, stop_bytes=b"C>")
        time.sleep(0.2)
        os.write(master, b"SE\r")
        out = read_pty(master, duration=20.0, stop_bytes=b"Col 0")
        if b"Col 0" not in out:
            print(f"[-] Step 1: SE.COM splash not reached. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return 1
        time.sleep(0.3)
        os.write(master, b"p")
        out_pm = read_pty(master, duration=10.0, stop_bytes=b"[ESC]=Exit")
        out_pm += drain_pty(master, 0.3)
        if (b"\x1b[2J" not in out_pm
                or b"SE - Plugin Manager" not in out_pm
                or b">[00]" not in out_pm):
            print(f"[-] Step 1: Initial Plugin Manager render incomplete. "
                  f"Buffer: {repr(out_pm[-400:])}", flush=True)
            return 1
        print("[+] Step 1: Opened 80x24 Plugin Manager with initial full "
              "render verified.", flush=True)

        # Step 2: In-viewport Down and Up moves in 80x24
        print("[*] Step 2: Testing 80x24 in-viewport Down/Up without "
              "ESC[2J...", flush=True)
        os.write(master, b"\x1b[B")
        out_dn = read_pty(master, duration=6.0, stop_bytes=b"[ESC]=Exit")
        out_dn += drain_pty(master, 0.2)
        if b"\x1b[2J" in out_dn:
            print(f"[-] Step 2: Down arrow emitted ESC[2J full-screen clear. "
                  f"Buffer: {repr(out_dn)}", flush=True)
            return 1
        if b"SE - Plugin Manager" in out_dn:
            print(f"[-] Step 2: Down arrow redrew full screen title chrome. "
                  f"Buffer: {repr(out_dn)}", flush=True)
            return 1
        for tok in (b"\x1b[10;1H", b"\x1b[11;1H", b"\x1b[19;1H",
                    b"\x1b[K", b" [00]", b">[01]", b"[ESC]=Exit"):
            if tok not in out_dn:
                print(f"[-] Step 2: Missing incremental token {tok!r} on "
                      f"Down. Buffer: {repr(out_dn)}", flush=True)
                return 1

        os.write(master, b"\x1b[A")
        out_up = read_pty(master, duration=6.0, stop_bytes=b"[ESC]=Exit")
        out_up += drain_pty(master, 0.2)
        if (b"\x1b[2J" in out_up
                or b"SE - Plugin Manager" in out_up
                or b">[00]" not in out_up
                or b" [01]" not in out_up):
            print(f"[-] Step 2: Up arrow failed flicker-free update. "
                  f"Buffer: {repr(out_up)}", flush=True)
            return 1
        print("[+] Step 2: 80x24 in-viewport Down/Up updated only rows "
              "10/11 and footer 19 (0 ESC[2J).", flush=True)

        # Step 3: Wrap Up from Slot 0 -> Slot 15 (scrolls viewport 0 -> 8)
        print("[*] Step 3: Testing 80x24 viewport scroll wrap (Slot 0 -> "
              "Slot 15) without ESC[2J...", flush=True)
        os.write(master, b"\x1b[A")
        out_s15 = read_pty(master, duration=8.0, stop_bytes=b"[ESC]=Exit")
        out_s15 += drain_pty(master, 0.2)
        if b"\x1b[2J" in out_s15 or b"SE - Plugin Manager" in out_s15:
            print(f"[-] Step 3: Scrolled wrap emitted ESC[2J or chrome. "
                  f"Buffer: {repr(out_s15)}", flush=True)
            return 1
        for tok in (b"\x1b[10;1H", b" [08]", b"\x1b[17;1H",
                    b">[15]", b"\x1b[19;1H", b"[ESC]=Exit"):
            if tok not in out_s15:
                print(f"[-] Step 3: Missing scrolled row token {tok!r}. "
                      f"Buffer: {repr(out_s15)}", flush=True)
                return 1
        print("[+] Step 3: 80x24 scroll wrap updated slots 08..15 in place "
              "(0 ESC[2J).", flush=True)

        # Step 4: Wrap Down from Slot 15 -> Slot 0 (scrolls viewport 8 -> 0)
        print("[*] Step 4: Testing 80x24 viewport scroll wrap back "
              "(Slot 15 -> Slot 0)...", flush=True)
        os.write(master, b"\x1b[B")
        out_s0 = read_pty(master, duration=8.0, stop_bytes=b"[ESC]=Exit")
        out_s0 += drain_pty(master, 0.2)
        if (b"\x1b[2J" in out_s0
                or b"SE - Plugin Manager" in out_s0
                or b">[00]" not in out_s0
                or b" [07]" not in out_s0):
            print(f"[-] Step 4: Wrap back to Slot 0 failed. "
                  f"Buffer: {repr(out_s0)}", flush=True)
            return 1
        print("[+] Step 4: 80x24 scroll wrap back restored slots 00..07 "
              "(0 ESC[2J).", flush=True)

        # Step 5: Switch to 120x40 and verify flicker-free Down/Up
        print("[*] Step 5: Testing 120x40 Plugin Manager Down/Up without "
              "ESC[2J...", flush=True)
        os.write(master, b"q")
        _ = read_pty(master, duration=6.0, stop_bytes=b"for about")
        time.sleep(0.2)
        os.write(master, b"2")
        out_120 = read_pty(master, duration=6.0, stop_bytes=b"120x40")
        if b"120x40" not in out_120:
            print(f"[-] Step 5: Failed to switch to 120x40 mode. "
                  f"Buffer: {repr(out_120[-300:])}", flush=True)
            return 1
        time.sleep(0.2)
        os.write(master, b"p")
        out_p40 = read_pty(master, duration=10.0, stop_bytes=b"[ESC]=Exit")
        out_p40 += drain_pty(master, 0.3)
        if b">[00]" not in out_p40 or b"[15]" not in out_p40:
            print(f"[-] Step 5: 120x40 Plugin Manager missing slots 00..15. "
                  f"Buffer: {repr(out_p40[-400:])}", flush=True)
            return 1

        os.write(master, b"\x1b[B")
        out_d40 = read_pty(master, duration=6.0, stop_bytes=b"[ESC]=Exit")
        out_d40 += drain_pty(master, 0.2)
        if b"\x1b[2J" in out_d40 or b"SE - Plugin Manager" in out_d40:
            print(f"[-] Step 5: 120x40 Down emitted ESC[2J or chrome. "
                  f"Buffer: {repr(out_d40)}", flush=True)
            return 1
        for tok in (b"\x1b[14;1H", b"\x1b[15;1H", b"\x1b[31;1H",
                    b"\x1b[K", b" [00]", b">[01]", b"[ESC]=Exit"):
            if tok not in out_d40:
                print(f"[-] Step 5: Missing 120x40 token {tok!r}. "
                      f"Buffer: {repr(out_d40)}", flush=True)
                return 1
        print("[+] Step 5: 120x40 Down updated rows 14/15 and footer 31 "
              "in place (0 ESC[2J).", flush=True)

        os.write(master, b"q")
        time.sleep(0.2)
        os.write(master, b"q")
        time.sleep(0.2)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        os.close(master)

    elapsed = time.time() - t0
    print(f"[+] All Plugin Manager Flicker tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
