#!/usr/bin/env python3
"""HIL Test: Direct Ctrl+S and Ctrl+Q->Y Save-Back via CPNET: on RC2014.

Validates Option 2 (CPNET: VFS integration in SE.COM + CPNET.PRL Action 3):
1. Opens DIRECT.TXT (2,048 B) via Ctrl+P -> CPNET.PRL.
2. Verifies status bar displays 'CPNET:DIRECT.TXT' cleanly (unmodified).
3. Edits Line 1 ('CTRLS_DIRECT_') and presses Ctrl+S directly in editor
   (without re-opening Ctrl+P), verifying 100% SHA-256 save-back on Linux.
4. Edits Line 1 again ('QUIT_SAVE_') and exits via Ctrl+Q -> Y, verifying
   EXIT_SAVE_AND_QUIT saves directly back to CPNET:DIRECT.TXT (100% SHA-256).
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
    skip_deploy = "--skip-deploy" in sys.argv[1:]
    port_a = "tcp://172.19.0.1:7001"
    port_b = "tcp://172.19.0.1:7002"
    cpnet_prl = os.path.join(REPO_ROOT, "plugins", "CPNET.PRL")
    se_bin = os.path.join(REPO_ROOT, "SE.COM")

    for path in (cpnet_prl, se_bin):
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing binary: {path}", flush=True)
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

        with tempfile.TemporaryDirectory(prefix="hil_cpnet_ctrls_") as tmp:
            if skip_deploy:
                print("[+] Step 2: Skipping XMODEM deploy (--skip-deploy).",
                      flush=True)
            else:
                print("[*] Step 2: Deploying SE.COM, CPNET.PRL, and DYNAMIC "
                      "PLUGIN.CFG to J:...", flush=True)
                xm = XModemDeployer(drv_a, target_drive="J:", xm_drive="A:")
                if not xm.send_file(se_bin, erase=True):
                    print("[-] Step 2: Failed deploying SE.COM.", flush=True)
                    return 1
                if not xm.send_file(cpnet_prl, erase=True):
                    print("[-] Step 2: Failed deploying CPNET.PRL.",
                          flush=True)
                    return 1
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
                    print("[-] Step 2: Failed deploying PLUGIN.CFG.",
                          flush=True)
                    return 1
                print("[+] Step 2: Binaries and DYNAMIC PLUGIN.CFG deployed.",
                      flush=True)

            host_dir = os.path.join(tmp, "host_share")
            os.makedirs(host_dir, exist_ok=True)
            lines = [
                f"DIR_L{i:02d}_CPNET_DIRECT_CTRL_S_TEST_".ljust(62, "D")
                + "\r\n"
                for i in range(1, 33)
            ]
            orig_bytes = "".join(lines).encode("ascii")
            host_file = os.path.join(host_dir, "DIRECT.TXT")
            with open(host_file, "wb") as fp:
                fp.write(orig_bytes)

            with CpnetSerialServer(
                root_dir=host_dir, endpoint=port_b, baudrate=115200,
                verbose=False,
            ) as srv:
                print("[*] Step 3: Launching SE.COM and opening DIRECT.TXT "
                      "via CPNET.PRL...", flush=True)
                drv_a.reset_buffers()
                drv_a.write(b"SE\r")
                out_sp = drv_a.read_until(b"for about", timeout=20.0)
                if b"for about" not in out_sp:
                    print(f"[-] Step 3: SE.COM splash missing. "
                          f"Buffer: {repr(out_sp[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)
                drv_a.write(b"e")
                drv_a.read_until(b"^K:", timeout=12.0)
                drv_a.drain(0.3)

                drv_a.write(b"\x10")
                drv_a.read_until(b"CPNET", timeout=12.0)
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                out_br = drv_a.read_until(b"DIRECT.TXT", timeout=20.0)
                if b"DIRECT.TXT" not in out_br:
                    print(f"[-] Step 3: DIRECT.TXT missing in browser. "
                          f"Buffer: {repr(out_br[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                out_ld = drv_a.read_until(b"CPNET:DIRECT.T", timeout=25.0)
                out_ld += drv_a.drain(0.5)
                if b"CPNET:DIRECT.T" not in out_ld or b"DIR_L01_" not in out_ld:
                    print(f"[-] Step 3: CPNET: status bar or content missing. "
                          f"Buffer: {repr(out_ld[-300:])}", flush=True)
                    return 1
                print(f"[+] Step 3: DIRECT.TXT opened with CPNET: status bar "
                      f"({srv.packets_served} pkts).", flush=True)

                print("[*] Step 4: Editing Line 1 and pressing direct Ctrl+S "
                      "in editor mode...", flush=True)
                edit1 = b"CTRLS_DIRECT_"
                exp1 = edit1 + orig_bytes
                sha1 = hashlib.sha256(exp1).hexdigest()

                drv_a.reset_buffers()
                drv_a.write(edit1)
                time.sleep(0.5)
                drv_a.drain(0.3)
                # Direct Ctrl+S (0x13) -> CPNET.PRL Action 3
                drv_a.write(b"\x13")
                out_s = drv_a.read_until(b"CPNET:DIRECT.T", timeout=30.0)
                out_s += drv_a.drain(0.6)
                if b"CPNET:DIRECT.T" not in out_s:
                    print(f"[-] Step 4: Direct Ctrl+S did not redraw editor. "
                          f"Buffer: {repr(out_s[-300:])}", flush=True)
                    return 1

                with open(host_file, "rb") as fp:
                    got1 = fp.read().rstrip(b"\x1a")
                got1_sha = hashlib.sha256(got1).hexdigest()
                if got1_sha != sha1:
                    print(f"[-] Step 4: Ctrl+S SHA-256 mismatch! "
                          f"exp={sha1[:16]} ({len(exp1)} B), "
                          f"got={got1_sha[:16]} ({len(got1)} B).", flush=True)
                    return 1
                print(f"[+] Step 4: Direct Ctrl+S saved 100% SHA-256 match "
                      f"({len(got1)} B, {got1_sha[:16]}..., "
                      f"{srv.packets_served} pkts).", flush=True)

                print("[*] Step 5: Editing Line 1 again and verifying "
                      "Ctrl+Q -> Y direct save-back...", flush=True)
                edit2 = b"QUIT_SAVE_"
                exp2 = edit1 + edit2 + orig_bytes
                sha2 = hashlib.sha256(exp2).hexdigest()

                drv_a.reset_buffers()
                drv_a.write(edit2)
                time.sleep(0.5)
                drv_a.drain(0.3)
                drv_a.write(b"\x11")
                out_q = drv_a.read_until(b"Save", timeout=8.0)
                if b"Save" not in out_q:
                    print(f"[-] Step 5: Save changes prompt missing on Ctrl+Q."
                          f" Buffer: {repr(out_q[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.2)
                drv_a.write(b"y")
                out_j = drv_a.read_until(b"J>", timeout=30.0)
                if b"J>" not in out_j:
                    print(f"[-] Step 5: Did not return to J> after Ctrl+Q->Y. "
                          f"Buffer: {repr(out_j[-250:])}", flush=True)
                    return 1

                with open(host_file, "rb") as fp:
                    got2 = fp.read().rstrip(b"\x1a")
                got2_sha = hashlib.sha256(got2).hexdigest()
                if got2_sha != sha2:
                    print(f"[-] Step 5: Ctrl+Q->Y SHA-256 mismatch! "
                          f"exp={sha2[:16]} ({len(exp2)} B), "
                          f"got={got2_sha[:16]} ({len(got2)} B). "
                          f"Head: {repr(got2[:50])}", flush=True)
                    return 1
                print(f"[+] Step 5: Ctrl+Q->Y saved 100% SHA-256 match "
                      f"({len(got2)} B, {got2_sha[:16]}..., "
                      f"{srv.packets_served} pkts).", flush=True)

        elapsed = time.monotonic() - t0
        print(f"[+] All CPNET: Direct Ctrl+S HIL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0

    finally:
        drv_a.close()


if __name__ == "__main__":
    sys.exit(main())
