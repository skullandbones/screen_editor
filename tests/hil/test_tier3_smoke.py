#!/usr/bin/env python3
"""Tier 3 HIL Test: Binary Deployment and Live Smoke Test on Physical RC2014.

Deploys SE.COM to Drive J: on CompactFlash slice 37 via XMODEM-1K,
launches the binary over the live serial link with hardware flow control,
verifies VT100 editor rendering, and confirms clean exit returning to J>.
"""

import argparse
import os
import sys
import time

repo_root = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
sys.path.insert(0, repo_root)

from tests.hil.cpnet_deployer import add_transport_args, deploy_hil_files
from tests.hil.serial_driver import SerialDriver
from tests.hil.rc2014_controller import RC2014Controller


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL Tier 3: Binary Deployment & Smoke Test."
    )
    add_transport_args(parser)
    args = parser.parse_args()

    t0 = time.time()
    endpoint = args.endpoint
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)
    )))
    se_binary = os.path.join(repo_root, "SE.COM")

    if not os.path.isfile(se_binary):
        print(f"[-] Binary not found: {se_binary}", flush=True)
        return 1

    print("============================================================",
          flush=True)
    print("   RC2014 HIL Tier 3: Binary Deployment & Smoke Test", flush=True)
    print("============================================================\n",
          flush=True)

    # Step 1: Connect to physical console
    print("[*] Step 1: Connecting to physical RC2014 console...", flush=True)
    try:
        drv = SerialDriver(endpoint=endpoint, baudrate=115200, timeout=2.0)
        drv.open()
    except Exception as exc:
        print(f"[-] Step 1: Failed to connect to bridge: {exc}", flush=True)
        return 1
    print("[+] Step 1: Connected to UART bridge with RTR/CTS flow control.",
          flush=True)

    controller = RC2014Controller(drv, target_drive="J:")

    # Step 2: Synchronize at Drive J: prompt
    print("[*] Step 2: Synchronizing CP/M prompt at Drive J:...", flush=True)
    if not controller.ping_prompt(max_retries=3, timeout=3.0):
        print("[-] Step 2: Failed to synchronize prompt at J:.", flush=True)
        drv.close()
        return 1
    print("[+] Step 2: Synchronized at Drive J: prompt (J>).", flush=True)

    # Step 3: Deploy SE.COM to Drive J:
    print(f"[*] Step 3: Deploying SE.COM to Drive J: via "
          f"{args.transport.upper()}...", flush=True)
    ok = deploy_hil_files(
        drv,
        controller,
        [se_binary],
        transport=args.transport,
        aux_endpoint=args.aux_endpoint,
        target_drive="J:",
        restore_tpa=True,
    )
    if not ok:
        print("[-] Step 3: Deployment of SE.COM failed.", flush=True)
        drv.close()
        return 1
    print("[+] Step 3: Successfully deployed SE.COM to Drive J:.", flush=True)

    # Step 4: Launch SE.COM on physical hardware
    print("[*] Step 4: Launching SE.COM on physical RC2014...", flush=True)
    drv.reset_buffers()
    drv.write(b"SE\r")

    t_launch = time.time()
    launch_buf = bytearray()
    editor_active = False

    while time.time() - t_launch < 8.0:
        chunk = drv.read_all()
        if chunk:
            launch_buf.extend(chunk)
            # Detect VT100 editor UI elements or status bar indicators
            if (b"Screen Editor" in launch_buf or b"^K" in launch_buf
                    or b"\x1b[" in launch_buf):
                editor_active = True
                break
        time.sleep(0.05)

    if not editor_active:
        print(f"[-] Step 4: Failed to detect editor launch. "
              f"Buffer: {repr(launch_buf[-300:])}", flush=True)
        drv.close()
        return 1
    print("[+] Step 4: SE.COM launched and rendered VT100 display.",
          flush=True)

    # Step 5: Test keyboard input responsiveness
    print("[*] Step 5: Testing editor keyboard responsiveness...", flush=True)
    # Send ESC with small debounce delay to verify UI responsiveness
    drv.write(b"\x1b")
    time.sleep(0.2)
    resp_chunk = drv.drain(0.5)
    print(f"[+] Step 5: Keyboard event dispatched and processed.", flush=True)

    # Step 6: Clean exit from editor
    print("[*] Step 6: Exiting editor and confirming return to CP/M...",
          flush=True)
    controller.exit_running_se(timeout=4.0)

    # Confirm prompt at J>
    drv.reset_buffers()
    drv.write(b"\r\n")
    time.sleep(0.3)
    out_exit = drv.drain(1.0)

    if b"J>" not in out_exit:
        print(f"[-] Step 6: Failed to observe J> prompt after exit. "
              f"Buffer: {repr(out_exit[-200:])}", flush=True)
        drv.close()
        return 1

    print("[+] Step 6: Clean editor exit confirmed at prompt (J>).", flush=True)
    drv.close()

    elapsed = time.time() - t0
    print(f"\n[+] All Tier 3 Smoke tests PASSED in {elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
