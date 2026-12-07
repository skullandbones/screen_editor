#!/usr/bin/env python3
"""RC2014 HIL Verification Suite for Bugs 2.1.84, 2.8.100, and 2.8.101.

Validates three real-hardware fixes on physical RC2014 silicon (Drive J:):
  - Bug 2.1.84: 16-bit CUR_COL check in DO_HANDLE_BS (Backspace at exact
                col 256 deletes 1 char instead of joining lines) and 16-bit
                CUR_COL/TARGET_COL resets in plugin_tramp.asm / block.asm.
  - Bug 2.8.100: BIOS SELDSK drive probe in SEC.COM preventing fatal CP/M 2.2
                 'Bdos Err On P: Select' crash on unmounted drives.
  - Bug 2.8.101: Horizontal viewport pan in SEC.COM Search/Replace
                 (apply_search_match / handle_search_not_found) and 16-bit
                 reverse-step line cap (MAX_ACTIVE_PAYLOAD).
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


def write_paced(drv: SerialDriver, data: bytes, delay: float = 0.04) -> None:
    for b in data:
        drv.write(bytes([b]))
        time.sleep(delay)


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


def exit_editor_clean(drv: SerialDriver, ctrl: RC2014Controller) -> bool:
    drv.reset_buffers()
    drv.write(b"\x11")  # Ctrl+Q
    buf = drain(drv, 1.5)
    if b"J>" in buf:
        return True
    if any(k in buf for k in (b"Save", b"Discard", b"Unsaved", b"(Y")):
        drv.write(b"n")
        buf += drain(drv, 2.0)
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
    sec_bin = os.path.join(REPO_ROOT, "SEC.COM")
    for bin_p in (se_bin, sec_bin):
        if not os.path.isfile(bin_p):
            print(f"[-] Step 1: Missing binary {bin_p}.", flush=True)
            return 1

    print("[*] Step 1: Connecting to RC2014 Port A and syncing Drive J:...",
          flush=True)
    drv = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
    drv.open()
    ctrl = RC2014Controller(drv, target_drive="J:")

    try:
        if not ctrl.ping_prompt(max_retries=2, timeout=3.0):
            ctrl.exit_running_se(timeout=4.0)
            if not ctrl.ping_prompt(max_retries=2, timeout=3.0):
                if not ctrl.cold_boot(timeout=35.0):
                    print("[-] Step 1: Cold boot failed.", flush=True)
                    return 1
        print("[+] Step 1: RC2014 active at Drive J: prompt.", flush=True)

        with tempfile.TemporaryDirectory(prefix="hil_fix84_") as tmp:
            v256_p = os.path.join(tmp, "V256.TXT")
            with open(v256_p, "wb") as fp:
                fp.write(
                    b"LINE1_HEAD\r\n"
                    + (b"A" * 250) + b"END256\r\n"
                    + b"LINE3_TAIL\r\n"
                )
            v120_p = os.path.join(tmp, "V120.TXT")
            with open(v120_p, "wb") as fp:
                fp.write(
                    b"LINE1_HEAD\r\n"
                    + (b"A" * 110) + b"END120\r\n"
                    + b"LINE3_TAIL\r\n"
                )

            if not skip_deploy:
                print("[*] Step 2: Deploying fixed SE.COM, SEC.COM, and "
                      "test fixtures to J:...", flush=True)
                xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
                for fp_path in (se_bin, sec_bin, v256_p, v120_p):
                    if not xm.send_file(fp_path, erase=True):
                        print(f"[-] Step 2: Deploy failed for {fp_path}.",
                              flush=True)
                        return 1
                print("[+] Step 2: Deployed SE.COM, SEC.COM, V256.TXT, and "
                      "V120.TXT to J:.", flush=True)
            else:
                print("[+] Step 2: Skipped deploy (--skip-deploy).",
                      flush=True)

            # Step 3: Verify Bug 2.1.84 (SE.COM Backspace at exact col 256)
            print("[*] Step 3: Verifying Bug 2.1.84 (SE.COM Backspace at "
                  "col 256 on V256.TXT)...", flush=True)
            drv.reset_buffers()
            write_paced(drv, b"SE V256.TXT\r")
            out3 = drv.read_until(b"1/3", timeout=20.0)
            out3 += drain(drv, 0.5)
            if "1/3" not in strip_ansi(out3):
                print(f"[-] Step 3: SE V256.TXT failed to open. "
                      f"Buffer: {repr(out3[-250:])}", flush=True)
                return 1
            drv.write(b"\x1b[B")  # Down to Line 2 (256 chars)
            drv.read_until(b"2/3", timeout=8.0)
            drain(drv, 0.3)
            drv.write(b"\x05")  # Ctrl+E -> Col 256 (0x0100)
            out3e = drv.read_until(b"256", timeout=8.0)
            out3e += drain(drv, 0.4)
            drv.reset_buffers()
            drv.write(b"\x08")  # Backspace (KEY_BACKSPACE) at col 256!
            out3b = drain(drv, 1.5)
            st3b = strip_ansi(out3b)
            if "/2" in st3b or "LINE3_TAIL" in st3b or "2/3" not in st3b:
                print(f"[-] Step 3: Backspace at col 256 corrupted lines! "
                      f"Buffer: {repr(st3b[-300:])}", flush=True)
                exit_editor_clean(drv, ctrl)
                return 1
            if "Col 255" not in st3b or "END25" not in st3b:
                print(f"[-] Step 3: Expected Col 255 / END25 after BS. "
                      f"Buffer: {repr(st3b[-300:])}", flush=True)
                exit_editor_clean(drv, ctrl)
                return 1
            if not exit_editor_clean(drv, ctrl):
                print("[-] Step 3: Failed clean exit from SE.COM.", flush=True)
                return 1
            print("[+] Step 3: Bug 2.1.84 verified (Backspace at col 256 "
                  "kept 2/3 lines and deleted col 255 -> Col 255).",
                  flush=True)

            # Step 4: Verify Bug 2.8.101 (SEC.COM Ctrl+R horizontal pan)
            print("[*] Step 4: Verifying Bug 2.8.101 (SEC.COM Ctrl+R pan "
                  "past col 79 on V120.TXT)...", flush=True)
            drv.reset_buffers()
            write_paced(drv, b"SEC V120.TXT\r")
            out4 = drv.read_until(b"1/3", timeout=25.0)
            out4 += drain(drv, 0.5)
            if "1/3" not in strip_ansi(out4):
                print(f"[-] Step 4: SEC V120.TXT failed to open. "
                      f"Buffer: {repr(out4[-250:])}", flush=True)
                return 1
            drv.write(b"\x12")  # Ctrl+R -> Search & Replace
            out4r = drv.read_until(b"Search", timeout=10.0)
            out4r += drain(drv, 0.3)
            drv.reset_buffers()
            write_paced(drv, b"END120\r")
            out4f = drv.read_until(b"Replace", timeout=12.0)
            out4f += drain(drv, 0.3)
            st4f = strip_ansi(out4f)
            if "END120" not in st4f or "Col 116" not in st4f:
                print(f"[-] Step 4: SEC.COM Ctrl+R did not pan to END120. "
                      f"Buffer: {repr(st4f[-300:])}", flush=True)
                exit_editor_clean(drv, ctrl)
                return 1
            write_paced(drv, b"OK120!\r")
            out4m = drv.read_until(b"Replace this occurrence?", timeout=15.0)
            out4m += drain(drv, 0.4)
            if "Replace this occurrence?" not in strip_ansi(out4m):
                print(f"[-] Step 4: Replace confirmation modal missing. "
                      f"Buffer: {repr(out4m[-250:])}", flush=True)
                exit_editor_clean(drv, ctrl)
                return 1
            # Confirm replacement 'y', dismiss summary, verify OK120!
            drv.reset_buffers()
            drv.write(b"y")
            out4y = drv.read_until(b"Press any key", timeout=10.0)
            out4y += drain(drv, 0.4)
            st4y = strip_ansi(out4y)
            if "1 replacement(s)" not in st4y:
                print(f"[-] Step 4: Replace summary missing. "
                      f"Buffer: {repr(st4y[-300:])}", flush=True)
                exit_editor_clean(drv, ctrl)
                return 1
            drv.reset_buffers()
            drv.write(b"\r")  # Dismiss Replace done modal
            out4d = drain(drv, 1.5)
            st4d = strip_ansi(out4d)
            if "V120.TXT*" not in st4d:
                print(f"[-] Step 4: Repaint after replace missing V120.TXT*. "
                      f"Buffer: {repr(st4d[-300:])}", flush=True)
                exit_editor_clean(drv, ctrl)
                return 1
            print("[+] Step 4: Bug 2.8.101 verified (SEC.COM Ctrl+R panned "
                  "horizontally and replaced END120 -> OK120!).", flush=True)

            # Step 5: Verify Bug 2.8.100 (SEC.COM unmounted drive P: guard)
            print("[*] Step 5: Verifying Bug 2.8.100 (SEC.COM unmounted "
                  "drive P: rejection without BDOS crash)...", flush=True)
            # Editor -> Splash (ESC twice if block active) -> [S] Save File
            drv.reset_buffers()
            drv.write(b"\x1b")
            out5sp = drv.read_until(b"for about", timeout=4.0)
            if b"for about" not in out5sp:
                drv.write(b"\x1b")
                out5sp += drv.read_until(b"for about", timeout=6.0)
            drain(drv, 0.4)
            drv.reset_buffers()
            drv.write(b"s")
            out5o = drv.read_until(b"Enter", timeout=20.0)
            out5o += drain(drv, 0.4)
            if "Enter" not in strip_ansi(out5o):
                print(f"[-] Step 5: SEC.COM Save browser did not open. "
                      f"Buffer: {repr(out5o[-250:])}", flush=True)
                exit_editor_clean(drv, ctrl)
                return 1
            # Clear prefilled J0:V120.TXT and submit P:
            drv.reset_buffers()
            write_paced(drv, b"\x08" * 16 + b"P:\r")
            out5p = drain(drv, 2.5)
            st5p = strip_ansi(out5p)
            if "Bdos Err" in st5p or "Drive Not Available" not in st5p:
                print(f"[-] Step 5: SEC.COM P: rejected incorrectly! "
                      f"Buffer: {repr(st5p[-300:])}", flush=True)
                return 1
            drv.write(b"\r")  # Dismiss alert
            drain(drv, 1.5)
            # Also verify P:OUT.TXT rejected safely
            drv.reset_buffers()
            write_paced(drv, b"\x08" * 16 + b"P:OUT.TXT\r")
            out5t = drain(drv, 2.5)
            st5t = strip_ansi(out5t)
            if "Bdos Err" in st5t or "Drive Not Available" not in st5t:
                print(f"[-] Step 5: SEC.COM P:OUT.TXT failed safety check! "
                      f"Buffer: {repr(st5t[-300:])}", flush=True)
                return 1
            drv.write(b"\r")  # Dismiss alert
            drv.read_until(b"Enter", timeout=8.0)
            drain(drv, 0.4)
            drv.write(b"\x1b")  # Save browser -> Splash
            drv.read_until(b"for about", timeout=8.0)
            drain(drv, 0.4)
            drv.reset_buffers()
            drv.write(b"e")  # Splash -> Editor (verify V120.TXT* intact)
            out5e = drv.read_until(b"V120.TXT*", timeout=8.0)
            out5e += drain(drv, 0.4)
            st5e = strip_ansi(out5e)
            if "V120.TXT*" not in st5e:
                print(f"[-] Step 5: Dirty V120.TXT* lost after P: rejection! "
                      f"Buffer: {repr(st5e[-250:])}", flush=True)
                exit_editor_clean(drv, ctrl)
                return 1
            if not exit_editor_clean(drv, ctrl):
                print("[-] Step 5: Failed clean exit from SEC.COM.",
                      flush=True)
                return 1
            print("[+] Step 5: Bug 2.8.100 verified (SEC.COM rejected P: and "
                  "P:OUT.TXT cleanly; dirty document preserved).", flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All RC2014 HIL Bug 2.1.84/2.8.100-101 tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
