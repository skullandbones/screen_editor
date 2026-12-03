#!/usr/bin/env python3
"""HIL Test: Large 24 KB File Open, Edit, and Save via CPNET.PRL on RC2014.

Validates multi-extent (> 16 KB CP/M extent boundary) document streaming
through CPNET.PRL over UART 1 on physical RC2014 hardware:
1. Generates BIG24K.TXT (24,576 B = 512 lines x 48 B, Extent 0 + Extent 1).
2. Opens BIG24K.TXT from Linux into SE.COM via Ctrl+P -> CPNET.PRL.
3. Verifies 512-line load, navigates Ctrl+G / Ctrl+T, edits Line 1.
4. Saves edited buffer back to Linux as BIGOUT.TXT via CPNET.PRL.
5. Asserts 100% SHA-256 byte-for-byte fidelity across all 24,593 bytes.
"""

import hashlib
import os
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_server import CpnetSerialServer
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver
from tests.hil.xmodem_transfer import XModemDeployer


def main() -> int:
    t0 = time.monotonic()
    port_a = "tcp://172.19.0.1:7001"
    port_b = "tcp://172.19.0.1:7002"
    cpnet_prl = os.path.join(REPO_ROOT, "plugins", "CPNET.PRL")
    se_bin = os.path.join(REPO_ROOT, "SE.COM")

    if not os.path.isfile(cpnet_prl) or not os.path.isfile(se_bin):
        print(f"[-] Step 1: Missing binary: {cpnet_prl} / {se_bin}",
              flush=True)
        return 1

    print("[*] Step 1: Connecting to RC2014 Port A and cold-booting...",
          flush=True)
    drv_a = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
    drv_a.open()
    ctrl = RC2014Controller(drv_a, target_drive="J:")

    try:
        if not ctrl.cold_boot(timeout=35.0):
            print("[-] Step 1: Cold boot failed.", flush=True)
            return 1
        print("[+] Step 1: RC2014 booted cleanly to Drive J:.", flush=True)

        print("[*] Step 2: Deploying SE.COM, CPNET.PRL, and DYNAMIC "
              "PLUGIN.CFG to J:...", flush=True)
        xm = XModemDeployer(drv_a, target_drive="J:", xm_drive="A:")
        if not xm.send_file(se_bin, erase=True):
            print("[-] Step 2: Failed deploying SE.COM.", flush=True)
            return 1
        if not xm.send_file(cpnet_prl, erase=True):
            print("[-] Step 2: Failed deploying CPNET.PRL.", flush=True)
            return 1

        with tempfile.TemporaryDirectory(prefix="hil_cpnet_24k_") as tmp:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_data = (
                b"SLOT0=CPNET.PRL,DYNAMIC\r\n"
                b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
                b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
            )
            cfg_data += b"\x1a" * (256 - len(cfg_data))
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_data)
            if not xm.send_file(cfg_path, erase=True):
                print("[-] Step 2: Failed deploying PLUGIN.CFG.", flush=True)
                return 1
            print("[+] Step 2: CPNET.PRL and PLUGIN.CFG deployed to J:.",
                  flush=True)

            # Build 24,576 B file: 512 lines x 48 bytes (crosses 16 KB extent)
            host_dir = os.path.join(tmp, "host_share")
            os.makedirs(host_dir, exist_ok=True)
            total_lines = 512
            lines = [
                f"L{i:04d}_CPNET_EXTENT_TEST_".ljust(46, "A") + "\r\n"
                for i in range(1, total_lines + 1)
            ]
            orig_bytes = "".join(lines).encode("ascii")
            assert len(orig_bytes) == 24576
            edit_prefix = b"EDITED_RC2014_"
            expected_bytes = edit_prefix + orig_bytes
            expected_sha = hashlib.sha256(expected_bytes).hexdigest()

            with open(os.path.join(host_dir, "BIG24K.TXT"), "wb") as fp:
                fp.write(orig_bytes)

            with CpnetSerialServer(
                root_dir=host_dir, endpoint=port_b, baudrate=115200,
                verbose=False,
            ) as srv:
                print("[*] Step 3: Launching SE.COM and opening BIG24K.TXT "
                      "(24,576 B, 512 lines) via CPNET.PRL...", flush=True)
                drv_a.reset_buffers()
                drv_a.write(b"SE\r")
                out_sp = drv_a.read_until(b"for about", timeout=20.0)
                if b"for about" not in out_sp:
                    print(f"[-] Step 3: Splash missing. "
                          f"Buffer: {repr(out_sp[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)
                drv_a.write(b"e")
                drv_a.read_until(b"^K:", timeout=12.0)
                drv_a.drain(0.3)

                # Ctrl+P -> CPNET -> Enter to open BIG24K.TXT
                drv_a.write(b"\x10")
                drv_a.read_until(b"CPNET", timeout=12.0)
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                out_br = drv_a.read_until(b"BIG24K.TXT", timeout=20.0)
                if b"BIG24K.TXT" not in out_br:
                    print(f"[-] Step 3: BIG24K.TXT not listed. "
                          f"Buffer: {repr(out_br[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.3)

                t_open = time.monotonic()
                drv_a.write(b"\r")
                stat_mark = f"/{total_lines}".encode("ascii")
                out_open = drv_a.read_until(stat_mark, timeout=180.0)
                if stat_mark not in out_open:
                    print(f"[-] Step 3: Failed loading 512 lines. "
                          f"Buffer: {repr(out_open[-350:])}", flush=True)
                    return 1
                open_s = time.monotonic() - t_open
                print(f"[+] Step 3: Loaded 24,576 B (512 lines) in "
                      f"{open_s:.2f}s ({24576 / open_s:.0f} B/s, "
                      f"packets={srv.packets_served}).", flush=True)

                print("[*] Step 4: Navigating Ctrl+G / Ctrl+T and editing "
                      "Line 1 in SE.COM...", flush=True)
                drv_a.drain(0.4)
                drv_a.write(b"\x07")  # Ctrl+G -> bottom
                out_bot = drv_a.read_until(b"512/512", timeout=12.0)
                if b"512/512" not in out_bot:
                    print(f"[-] Step 4: Ctrl+G did not reach 512/512. "
                          f"Buffer: {repr(out_bot[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)
                drv_a.write(b"\x14")  # Ctrl+T -> top
                out_top = drv_a.read_until(b"1/512", timeout=12.0)
                if b"1/512" not in out_top:
                    print(f"[-] Step 4: Ctrl+T did not return to 1/512. "
                          f"Buffer: {repr(out_top[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)

                # Type edit prefix at Line 1, Col 0
                for ch in edit_prefix:
                    drv_a.write(bytes([ch]))
                    time.sleep(0.04)
                time.sleep(0.4)
                drv_a.drain(0.3)
                print("[+] Step 4: Navigation and Line 1 edit completed.",
                      flush=True)

                print("[*] Step 5: Saving edited 24,590 B document back to "
                      "CPNET: as BIGOUT.TXT...", flush=True)
                drv_a.write(b"\x10")
                drv_a.read_until(b"CPNET", timeout=12.0)
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                drv_a.read_until(b"BIG24K.TXT", timeout=20.0)
                drv_a.drain(0.3)

                drv_a.write(b"s")
                out_pr = drv_a.read_until(b"Filename:", timeout=10.0)
                if b"Filename:" not in out_pr:
                    print(f"[-] Step 5: Save prompt missing. "
                          f"Buffer: {repr(out_pr[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.2)

                t_save = time.monotonic()
                drv_a.write(b"BIGOUT.TXT\r")
                out_sv = drv_a.read_until(b"File saved cleanly", timeout=180.0)
                if b"File saved cleanly" not in out_sv:
                    print(f"[-] Step 5: Save confirmation missing. "
                          f"Buffer: {repr(out_sv[-300:])}", flush=True)
                    return 1
                save_s = time.monotonic() - t_save
                drv_a.write(b" ")  # Dismiss modal
                drv_a.read_until(b"BIGOUT.TXT", timeout=20.0)
                drv_a.write(b"\x1b")  # Exit browser to editor
                drv_a.read_until(b"^K:", timeout=12.0)

                saved_path = os.path.join(host_dir, "BIGOUT.TXT")
                if not os.path.isfile(saved_path):
                    print("[-] Step 5: BIGOUT.TXT missing on Linux host.",
                          flush=True)
                    return 1
                with open(saved_path, "rb") as fp:
                    saved_raw = fp.read().split(b"\x1a")[0]
                actual_sha = hashlib.sha256(saved_raw).hexdigest()
                if actual_sha != expected_sha:
                    print(f"[-] Step 5: SHA-256 mismatch! "
                          f"orig={expected_sha} saved={actual_sha} "
                          f"(len={len(saved_raw)} vs {len(expected_bytes)}).",
                          flush=True)
                    return 1
                print(f"[+] Step 5: Saved {len(saved_raw)} B in {save_s:.2f}s "
                      f"({len(saved_raw) / save_s:.0f} B/s) — 100% SHA-256 "
                      f"VERIFIED ({actual_sha[:16]}..., "
                      f"total packets={srv.packets_served})!", flush=True)

            ctrl.exit_running_se(timeout=5.0)
    finally:
        drv_a.close()

    elapsed = time.monotonic() - t0
    print(f"[+] All HIL CPNET.PRL 24 KB Large-File tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
