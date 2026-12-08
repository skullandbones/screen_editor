#!/usr/bin/env python3
"""HIL Test: Clean-Room CPNET.PRL Far RAM Plugin on Physical RC2014.

Validates CPNET.PRL end-to-end inside SE.COM on physical RC2014 hardware:
1. Cold boots RC2014 and deploys CPNET.PRL + DYNAMIC PLUGIN.CFG to J:.
2. Launches SE.COM and invokes CPNET.PRL dynamically via Ctrl+P.
3. Verifies Tier 1 browser listing of Linux host directory over UART 1.
4. Opens HOSTDOC.TXT from Linux into SE.COM and verifies content.
5. Saves active SE.COM document back to Linux as SAVED.TXT (SHA-256 match).
6. Deletes SAVED.TXT from CPNET: browser and confirms host removal.
7. Stops host server and verifies graceful timeout modal without hanging.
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

    if not os.path.isfile(cpnet_prl):
        print(f"[-] Step 1: Missing plugin binary: {cpnet_prl}", flush=True)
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

        print("[*] Step 2: Deploying CPNET.PRL and DYNAMIC PLUGIN.CFG to J:...",
              flush=True)
        xm = XModemDeployer(drv_a, target_drive="J:", xm_drive="A:")
        if not xm.send_file(cpnet_prl, erase=True):
            print("[-] Step 2: Failed deploying CPNET.PRL.", flush=True)
            return 1

        with tempfile.TemporaryDirectory(prefix="hil_cpnet_prl_") as tmp:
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

            # Prepare Linux host directory served over Port B
            host_dir = os.path.join(tmp, "host_share")
            os.makedirs(host_dir, exist_ok=True)
            sample_lines = [
                f"CPNET_PRL_LINE_{i:02d}: Hello from Linux Host!\r\n"
                for i in range(1, 25)
            ]
            sample_bytes = "".join(sample_lines).encode("ascii")
            expected_sha = hashlib.sha256(sample_bytes).hexdigest()
            with open(os.path.join(host_dir, "HOSTDOC.TXT"), "wb") as fp:
                fp.write(sample_bytes)

            with CpnetSerialServer(
                root_dir=host_dir, endpoint=port_b, baudrate=115200,
                verbose=True,
            ):
                print("[*] Step 3: Launching SE.COM and invoking CPNET.PRL "
                      "via Ctrl+P...", flush=True)
                drv_a.reset_buffers()
                drv_a.write(b"SE\r")
                out_sp = drv_a.read_until(b"for about", timeout=20.0)
                if b"for about" not in out_sp:
                    print(f"[-] Step 3: Splash missing. "
                          f"Buffer: {repr(out_sp[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)
                drv_a.write(b"e")
                out_ed = drv_a.read_until(b"^K:", timeout=12.0)
                if b"^K:" not in out_ed:
                    print(f"[-] Step 3: Editor did not open. "
                          f"Buffer: {repr(out_ed[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)

                # Ctrl+P -> Select slot 0 (CPNET [DYN]) -> Enter
                drv_a.write(b"\x10")
                out_cp = drv_a.read_until(b"CPNET", timeout=12.0)
                if b"CPNET" not in out_cp:
                    print(f"[-] Step 3: CPNET missing in Ctrl+P. "
                          f"Buffer: {repr(out_cp[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                out_br = drv_a.read_until(b"HOSTDOC.TXT", timeout=20.0)
                if (b"Volume: [CPNET:/]" not in out_br
                        or b"HOSTDOC.TXT" not in out_br):
                    print(f"[-] Step 3: CPNET.PRL browser did not list "
                          f"HOSTDOC.TXT (len={len(out_br)}). "
                          f"Buffer: {repr(out_br)}",
                          flush=True)
                    return 1
                print("[+] Step 3: CPNET.PRL Tier 1 browser listed "
                      "HOSTDOC.TXT over UART 1.", flush=True)

                print("[*] Step 4: Opening HOSTDOC.TXT into SE.COM...",
                      flush=True)
                drv_a.drain(0.3)
                drv_a.write(b"\r")
                out_open = drv_a.read_until(b"CPNET_PRL_LINE_01", timeout=25.0)
                if b"CPNET_PRL_LINE_01" not in out_open:
                    print(f"[-] Step 4: HOSTDOC.TXT content not loaded. "
                          f"Buffer: {repr(out_open[-350:])}", flush=True)
                    return 1
                print("[+] Step 4: HOSTDOC.TXT opened cleanly into SE.COM.",
                      flush=True)

                print("[*] Step 5: Saving active document back to CPNET: as "
                      "SAVED.TXT...", flush=True)
                drv_a.drain(0.3)
                drv_a.write(b"\x10")
                drv_a.read_until(b"CPNET", timeout=12.0)
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                drv_a.read_until(b"HOSTDOC.TXT", timeout=20.0)
                drv_a.drain(0.3)

                drv_a.write(b"s")
                out_pr = drv_a.read_until(b"Filename:", timeout=10.0)
                if b"Filename:" not in out_pr:
                    print(f"[-] Step 5: Save filename modal missing. "
                          f"Buffer: {repr(out_pr[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"SAVED.TXT\r")
                out_sv = drv_a.read_until(b"File saved cleanly", timeout=30.0)
                if b"File saved cleanly" not in out_sv:
                    print(f"[-] Step 5: Save confirmation missing. "
                          f"Buffer: {repr(out_sv[-300:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b" ")  # Dismiss modal -> refreshes directory
                out_rf = drv_a.read_until(b"SAVED.TXT", timeout=20.0)
                if b"SAVED.TXT" not in out_rf:
                    print(f"[-] Step 5: SAVED.TXT missing after refresh. "
                          f"Buffer: {repr(out_rf[-300:])}", flush=True)
                    return 1

                saved_path = os.path.join(host_dir, "SAVED.TXT")
                if not os.path.isfile(saved_path):
                    print("[-] Step 5: SAVED.TXT not found on Linux host.",
                          flush=True)
                    return 1
                with open(saved_path, "rb") as fp:
                    saved_raw = fp.read().split(b"\x1a")[0]
                actual_sha = hashlib.sha256(saved_raw).hexdigest()
                if actual_sha != expected_sha:
                    print(f"[-] Step 5: SHA-256 mismatch: orig={expected_sha} "
                          f"saved={actual_sha} (len={len(saved_raw)}).",
                          flush=True)
                    return 1
                print(f"[+] Step 5: SAVED.TXT 100% SHA-256 verified "
                      f"({len(saved_raw)} B, {actual_sha[:16]}...).",
                      flush=True)

                print("[*] Step 6: Deleting SAVED.TXT via CPNET.PRL...",
                      flush=True)
                drv_a.drain(0.3)
                # Select SAVED.TXT (second item after HOSTDOC.TXT)
                drv_a.write(b"j")
                time.sleep(0.4)
                drv_a.drain(0.3)
                drv_a.write(b"d")
                out_cf = drv_a.read_until(b"[Y]es", timeout=10.0)
                if b"[Y]es" not in out_cf:
                    print(f"[-] Step 6: Delete confirm modal missing. "
                          f"Buffer: {repr(out_cf[-250:])}", flush=True)
                    return 1
                drv_a.write(b"y")
                drv_a.read_until(b"HOSTDOC.TXT", timeout=15.0)
                if os.path.exists(saved_path):
                    print("[-] Step 6: SAVED.TXT still exists on host.",
                          flush=True)
                    return 1
                print("[+] Step 6: SAVED.TXT deleted cleanly on Linux host.",
                      flush=True)

                # Exit CPNET.PRL back to SE.COM editor
                drv_a.drain(0.3)
                drv_a.write(b"\x1b")
                drv_a.read_until(b"^K: Editor keys", timeout=15.0)
                drv_a.drain(1.0)

            # Server is now stopped -> verify graceful timeout modal!
            print("[*] Step 7: Verifying graceful timeout when host server "
                  "is stopped...", flush=True)
            drv_a.reset_buffers()
            drv_a.write(b"\x10")
            out_pm = drv_a.read_until(b"[Enter]=Exec", timeout=12.0)
            if b"CPNET" not in out_pm or b"[Enter]=Exec" not in out_pm:
                print(f"[-] Step 7: Plugin palette missing. "
                      f"Buffer: {repr(out_pm[-300:])}", flush=True)
                return 1
            drv_a.drain(0.2)
            drv_a.write(b"\r")
            out_tmo = drv_a.read_until(b"unreachable", timeout=25.0)
            if b"unreachable" not in out_tmo:
                print(f"[-] Step 7: Timeout modal not displayed. "
                      f"Buffer: {repr(out_tmo[-300:])}", flush=True)
                return 1
            drv_a.write(b" ")  # Dismiss timeout modal
            drv_a.read_until(b"^K:", timeout=12.0)
            print("[+] Step 7: Unreachable server handled gracefully without "
                  "hanging SE.COM.", flush=True)

            ctrl.exit_running_se(timeout=5.0)
    finally:
        drv_a.close()

    elapsed = time.monotonic() - t0
    print(f"[+] All HIL CPNET.PRL tests PASSED in {elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
