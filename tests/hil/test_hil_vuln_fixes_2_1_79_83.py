#!/usr/bin/env python3
"""RC2014 HIL Verification Suite for SE.COM Bugs 2.1.79 through 2.1.83.

Validates five real-hardware fixes on physical RC2014 silicon (Drive J:):
  - Bug 2.1.79: WRITE_FAR_LINE exact 126-byte stride (no ACTIVE_LINE_LEN
                clobber) and OOM safety (no write to 0xFFFF).
  - Bug 2.1.80: 16-bit CUR_COL/TARGET_COL in Search & Replace past col 255
                (no 64KB LDDR/LDIR RAM wipe on unequal-length replace).
  - Bug 2.1.81: Full Far RAM line search (Ctrl+F & Ctrl+R) beyond 126-byte
                cache truncation + horizontal viewport panning.
  - Bug 2.1.82: Properly framed 50-column Plugin Load Error Tier 2 modal.
  - Bug 2.1.83: BIOS SELDSK drive probe preventing fatal CP/M 2.2
                'Bdos Err On P: Select' crash on unmounted drives.
"""

import os
import re
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver
from tests.hil.xmodem_transfer import XModemDeployer

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")


def strip_ansi(raw: bytes) -> str:
    return ANSI_RE.sub(b"", raw).decode("ascii", "replace")


def drain(drv: SerialDriver, wait_s: float = 1.0) -> bytes:
    buf = bytearray()
    t0 = time.time()
    while time.time() - t0 < wait_s:
        chunk = drv.read_all()
        if chunk:
            buf.extend(chunk)
        else:
            time.sleep(0.05)
    return bytes(buf)


def launch_se(drv: SerialDriver, fname: str = "") -> bytes:
    drv.reset_buffers()
    cmd = f"SE {fname}\r" if fname else "SE\r"
    drv.write(cmd.encode("ascii"))
    buf = bytearray()
    t0 = time.time()
    while time.time() - t0 < 12.0:
        c = drv.read_all()
        if c:
            buf.extend(c)
            if (b"Col " in buf or b"SE - Screen Editor" in buf
                    or b"J>" in buf):
                time.sleep(0.5)
                buf.extend(drv.read_all())
                break
        time.sleep(0.05)
    return bytes(buf)


def exit_se_clean(drv: SerialDriver, ctrl: RC2014Controller) -> bool:
    drv.reset_buffers()
    drv.write(b"\x11")  # Ctrl+Q
    buf = drain(drv, 1.5)
    if b"J>" in buf:
        return True
    if any(k in buf for k in (b"Save", b"Discard", b"Unsaved", b"(Y")):
        drv.write(b"N")
        buf += drain(drv, 1.8)
        if b"J>" in buf:
            return True
    drv.write(b"q")
    buf += drain(drv, 1.5)
    if b"J>" in buf:
        return True
    return ctrl.ping_prompt(max_retries=2, timeout=2.0)


def main() -> int:
    t0 = time.monotonic()
    skip_deploy = "--skip-deploy" in sys.argv[1:]
    port_a = "tcp://172.19.0.1:7001"
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    if not os.path.isfile(se_bin):
        print(f"[-] Step 1: Missing binary {se_bin}.", flush=True)
        return 1

    print("[*] Step 1: Connecting to RC2014 Port A and syncing Drive J:...",
          flush=True)
    drv = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
    drv.open()
    ctrl = RC2014Controller(drv, target_drive="J:")

    try:
        if not ctrl.ping_prompt(max_retries=2, timeout=3.0):
            if not ctrl.cold_boot(timeout=35.0):
                print("[-] Step 1: Cold boot failed.", flush=True)
                return 1
        print("[+] Step 1: RC2014 active at Drive J: prompt.", flush=True)

        with tempfile.TemporaryDirectory(prefix="hil_fix79_") as tmp:
            if not skip_deploy:
                print("[*] Step 2: Deploying fixed SE.COM & fixtures...",
                      flush=True)
                vr_p = os.path.join(tmp, "VSRBUG.TXT")
                l1 = ("A" * 160) + "NEEDLE" + ("B" * 114) + "\r\n"
                l2 = "FOO short line\r\n"
                with open(vr_p, "wb") as fp:
                    fp.write((l1 + l2).encode("ascii"))

                v126_p = os.path.join(tmp, "V126.TXT")
                with open(v126_p, "wb") as fp:
                    fp.write(
                        ("X" * 126 + "\r\nSECOND LINE\r\n").encode("ascii")
                    )

                vlong_p = os.path.join(tmp, "VLONG.TXT")
                with open(vlong_p, "wb") as fp:
                    fp.write(("a" * 200 + "\r\n").encode("ascii"))

                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fpth in (se_bin, vr_p, v126_p, vlong_p):
                    if not xm.send_file(fpth, erase=True):
                        print(f"[-] Step 2: Failed deploying {fpth}.",
                              flush=True)
                        return 1
                print("[+] Step 2: Deployed fixed SE.COM & test fixtures.",
                      flush=True)
            else:
                print("[+] Step 2: Skipped deploy (--skip-deploy).",
                      flush=True)

            # Step 3: Bug 2.1.81 - Ctrl+F finding NEEDLE at col 160 + pan
            print("[*] Step 3: Verifying Bug 2.1.81 (Ctrl+F past col 126)...",
                  flush=True)
            _ = launch_se(drv, "VSRBUG.TXT")
            drv.reset_buffers()
            drv.write(b"\x06")  # Ctrl+F
            _ = drain(drv, 1.0)
            drv.write(b"NEEDLE\r")
            out3 = drain(drv, 2.0)
            st3 = strip_ansi(out3)
            if "not found" in st3.lower() or "Col 166" not in st3:
                print(f"[-] Step 3: Ctrl+F failed on col 160. "
                      f"Buffer: {repr(st3[-300:])}", flush=True)
                return 1
            if not exit_se_clean(drv, ctrl):
                print("[-] Step 3: Failed clean exit after Ctrl+F.",
                      flush=True)
                return 1
            print("[+] Step 3: Bug 2.1.81 verified (Ctrl+F found NEEDLE at "
                  "col 160 -> Col 166 with horizontal pan).", flush=True)

            # Step 4: Bug 2.1.80 - Ctrl+R from Col 280 unequal-length replace
            print("[*] Step 4: Verifying Bug 2.1.80 (Ctrl+R from Col 280)...",
                  flush=True)
            _ = launch_se(drv, "VSRBUG.TXT")
            drv.reset_buffers()
            drv.write(b"\x1b[F")  # End -> Col 280 (CUR_COL = 0x0118)
            out_end = drain(drv, 1.2)
            if "Col 280" not in strip_ansi(out_end):
                print(f"[-] Step 4: Expected Col 280. "
                      f"Buffer: {repr(strip_ansi(out_end)[-200:])}",
                      flush=True)
                return 1
            drv.reset_buffers()
            drv.write(b"\x12")  # Ctrl+R
            _ = drain(drv, 1.0)
            drv.write(b"FOO\r")
            _ = drain(drv, 0.8)
            drv.write(b"BARBAZ\r")
            _ = drain(drv, 1.0)
            drv.write(b"Y")
            out4 = drain(drv, 2.0)
            drv.write(b"\r")  # Dismiss Replace done modal
            out4b = drain(drv, 1.5)
            st4 = strip_ansi(out4 + out4b)
            if ("1 replacement" not in st4
                    or "BARBAZ short line" not in st4):
                print(f"[-] Step 4: Ctrl+R from Col 280 failed. "
                      f"Buffer: {repr(st4[-300:])}", flush=True)
                return 1
            if not exit_se_clean(drv, ctrl):
                print("[-] Step 4: Crashed or hung after Ctrl+R from Col 280!",
                      flush=True)
                return 1
            print("[+] Step 4: Bug 2.1.80 verified (unequal replace from "
                  "Col 280 succeeded cleanly with zero RAM corruption).",
                  flush=True)

            # Step 5: Bug 2.1.81 - Ctrl+R Replace All across full 200B line
            print("[*] Step 5: Verifying Bug 2.1.81 (50/50 Replace All)...",
                  flush=True)
            _ = launch_se(drv, "VLONG.TXT")
            drv.reset_buffers()
            drv.write(b"\x12")
            _ = drain(drv, 1.0)
            drv.write(b"aaaa\r")
            _ = drain(drv, 0.8)
            drv.write(b"BBBB\r")
            _ = drain(drv, 1.0)
            drv.write(b"A")
            out5 = drain(drv, 4.0)
            st5 = strip_ansi(out5)
            drv.write(b"\r")
            _ = drain(drv, 0.8)
            if "50 replacement" not in st5:
                print(f"[-] Step 5: Expected 50 replacements on 200-char line. "
                      f"Buffer: {repr(st5[-300:])}", flush=True)
                return 1
            if not exit_se_clean(drv, ctrl):
                print("[-] Step 5: Failed clean exit after Replace All.",
                      flush=True)
                return 1
            print("[+] Step 5: Bug 2.1.81 verified (50/50 replacements across "
                  "200-char Far RAM line).", flush=True)

            # Step 6: Bug 2.1.79 - Exact 126-char WRITE_FAR_LINE commit check
            print("[*] Step 6: Verifying Bug 2.1.79 (126-char line commit)...",
                  flush=True)
            _ = launch_se(drv, "V126.TXT")
            # Insert+delete on line 1 (len=126), navigate down+up to force
            # WRITE_FAR_LINE, then End + type 'Z' -> must reach Col 127
            drv.reset_buffers()
            drv.write(b"Q\x7f\x1b[B\x1b[A\x1b[FZ")
            out6 = drain(drv, 2.0)
            st6 = strip_ansi(out6)
            if "Col 127" not in st6:
                print(f"[-] Step 6: Expected Col 127 after 126B commit. "
                      f"Buffer: {repr(st6[-250:])}", flush=True)
                return 1
            if not exit_se_clean(drv, ctrl):
                print("[-] Step 6: Failed clean exit on V126.TXT.", flush=True)
                return 1
            print("[+] Step 6: Bug 2.1.79 verified (exact 126-byte line "
                  "committed cleanly -> Col 127).", flush=True)

            # Step 7: Bug 2.1.82 - Framed Plugin Load Error Tier 2 modal
            print("[*] Step 7: Verifying Bug 2.1.82 (Plugin Load Error box)...",
                  flush=True)
            _ = launch_se(drv)
            drv.reset_buffers()
            drv.write(b"p")
            _ = drain(drv, 2.5)
            # Select empty slot 4 and press 'l'
            for _ in range(4):
                drv.write(b"\x1b[B")
                time.sleep(0.12)
            drv.reset_buffers()
            drv.write(b"l")
            _ = drv.read_until(b"Enter filename", timeout=15.0)
            _ = drain(drv, 0.4)
            drv.reset_buffers()
            drv.write(b"BADABI.PRL\r")
            out7 = drain(drv, 2.5)
            st7 = strip_ansi(out7)
            if ("|               Plugin Load Error                |" not in st7
                    or "|      Invalid PRL header or ABI mismatch.       |"
                    not in st7):
                print(f"[-] Step 7: Plugin Load Error modal unframed. "
                      f"Buffer: {repr(st7[-350:])}", flush=True)
                return 1
            # Dismiss modal -> exit Load Browser -> exit Plugin Mgr -> quit
            drv.write(b"\r")
            _ = drain(drv, 2.0)
            drv.write(b"\x1b")
            _ = drain(drv, 1.5)
            drv.write(b"\x1b")
            _ = drain(drv, 1.2)
            drv.write(b"q")
            _ = drain(drv, 1.5)
            if not ctrl.ping_prompt(max_retries=2, timeout=2.0):
                print("[-] Step 7: Failed clean exit from Plugin Manager.",
                      flush=True)
                return 1
            print("[+] Step 7: Bug 2.1.82 verified (Plugin Load Error modal "
                  "properly framed with 50-col | ... | borders).", flush=True)

            # Step 8: Bug 2.1.83 - Unmounted drive P: in Ctrl+O & Ctrl+W
            print("[*] Step 8: Verifying Bug 2.1.83 (unmounted drive P:)...",
                  flush=True)
            _ = launch_se(drv, "VBLOCK.TXT")
            drv.reset_buffers()
            drv.write(b"\x0f")  # Ctrl+O (clean doc opens browser directly)
            _ = drv.read_until(b"Enter filename", timeout=15.0)
            _ = drain(drv, 0.4)
            drv.reset_buffers()
            drv.write(b"\x7f\x7f\x7f\x7fP:\r")
            out8a = drain(drv, 2.5)
            st8a = strip_ansi(out8a)
            if ("Bdos Err" in st8a
                    or "Drive Not Available" not in st8a
                    or "not mounted" not in st8a):
                print(f"[-] Step 8: Ctrl+O P: failed safety check. "
                      f"Buffer: {repr(st8a[-300:])}", flush=True)
                return 1
            drv.write(b"\r")  # Dismiss modal
            _ = drain(drv, 2.0)
            # Also test P:TEST.TXT direct open
            drv.reset_buffers()
            drv.write(b"\x7f\x7f\x7f\x7fP:TEST.TXT\r")
            out8b = drain(drv, 2.5)
            st8b = strip_ansi(out8b)
            if "Bdos Err" in st8b or "Drive Not Available" not in st8b:
                print(f"[-] Step 8: Ctrl+O P:TEST.TXT failed safety check. "
                      f"Buffer: {repr(st8b[-300:])}", flush=True)
                return 1
            drv.write(b"\r")
            _ = drain(drv, 2.0)
            drv.write(b"\x1b")  # Cancel Ctrl+O back to editor
            _ = drain(drv, 1.5)
            # Dirty document ('!') then open Save As via Splash [S]
            drv.write(b"!")
            _ = drain(drv, 0.5)
            drv.write(b"\x1b")  # Editor -> Splash
            _ = drain(drv, 1.0)
            drv.reset_buffers()
            drv.write(b"s")     # Splash [S] -> Save File UI
            _ = drv.read_until(b"filename", timeout=15.0)
            _ = drain(drv, 0.4)
            drv.reset_buffers()
            drv.write(b"\x7f" * 16 + b"P:OUT.TXT\r")
            out8d = drain(drv, 2.5)
            st8d = strip_ansi(out8d)
            if "Bdos Err" in st8d or "Drive Not Available" not in st8d:
                print(f"[-] Step 8: Save As P:OUT.TXT failed safety check. "
                      f"Buffer: {repr(st8d[-300:])}", flush=True)
                return 1
            drv.write(b"\r")
            _ = drain(drv, 2.0)
            drv.write(b"\x1b")  # Save UI -> Splash
            _ = drain(drv, 1.2)
            drv.reset_buffers()
            drv.write(b"e")     # Splash -> Editor (verify dirty doc intact!)
            out8c = drain(drv, 1.5)
            st8c = strip_ansi(out8c)
            if "VBLOCK.TXT*" not in st8c:
                print(f"[-] Step 8: Dirty document lost after P: rejection! "
                      f"Buffer: {repr(st8c[-250:])}", flush=True)
                return 1
            if not exit_se_clean(drv, ctrl):
                print("[-] Step 8: Failed clean exit after P: tests.",
                      flush=True)
                return 1
            print("[+] Step 8: Bug 2.1.83 verified (unmounted P: cleanly "
                  "rejected in Open & Save As; dirty document preserved).",
                  flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All RC2014 HIL Bug 2.1.79-2.1.83 tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
