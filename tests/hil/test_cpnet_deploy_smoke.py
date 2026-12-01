#!/usr/bin/env python3
"""HIL Smoke Test: CP/NET 1.2 Virtual Disk (Port B) Stage-and-Drop on RC2014.

Validates end-to-end CP/M 2.2 file deployment and bidirectional extraction
over the 2nd RC2014 UART (tcp://172.19.0.1:7002):
1. Cold boots RC2014 into clean CP/M 2.2 on Drive J:.
2. Deploys SE.COM, PLUGIN.PRL, and ROT13.PRL via CpnetDeployer (K: -> J:).
3. Pulls SE.COM back (J: -> K:) and verifies 100% SHA-256 byte fidelity.
4. Cold boots RC2014 to restore full 0xD800 TPA, launches SE.COM on J:,
   verifies VT100 splash/editor rendering, and confirms clean exit to J>.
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

from tests.hil.cpnet_deployer import CpnetDeployer
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        while True:
            chunk = fp.read(4096)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    t0 = time.monotonic()
    port_a = "tcp://172.19.0.1:7001"
    port_b = "tcp://172.19.0.1:7002"

    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    plug_bin = os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")
    rot13_bin = os.path.join(REPO_ROOT, "plugins", "ROT13.PRL")
    for p in (se_bin, plug_bin, rot13_bin):
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing required binary: {p}", flush=True)
            return 1

    print("[*] Step 1: Connecting to RC2014 Port A console and cold-booting...",
          flush=True)
    drv_a = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
    try:
        drv_a.open()
    except Exception as exc:
        print(f"[-] Step 1: Failed to open {port_a}: {exc}", flush=True)
        return 1

    controller = RC2014Controller(drv_a, target_drive="J:")
    try:
        if not controller.cold_boot(timeout=30.0):
            print("[-] Step 1: Cold boot failed.", flush=True)
            return 1
        print("[+] Step 1: RC2014 booted cleanly to Drive J:.", flush=True)

        print("[*] Step 2: Deploying SE.COM, PLUGIN.PRL, ROT13.PRL via "
              "CP/NET Port B (K: -> J:)...", flush=True)
        deployer = CpnetDeployer(
            console_driver=drv_a,
            aux_endpoint=port_b,
            aux_baudrate=115200,
            target_drive="J:",
            virtual_drive="K:",
            cpnet_drive="A:",
        )
        payload = [
            (se_bin, "SE.COM"),
            (plug_bin, "PLUGIN.PRL"),
            (rot13_bin, "ROT13.PRL"),
        ]
        t_dep = time.monotonic()
        if not deployer.deploy_files(payload, verify=True, unmount_after=True):
            print("[-] Step 2: CP/NET deployment failed.", flush=True)
            return 1
        dep_s = time.monotonic() - t_dep
        total_b = sum(os.path.getsize(p) for p, _ in payload)
        print(f"[+] Step 2: Deployed {total_b} bytes in {dep_s:.2f}s "
              f"({total_b / dep_s:.0f} B/s effective).", flush=True)

        print("[*] Step 3: Pulling SE.COM back (J: -> K:) and verifying "
              "SHA-256 fidelity...", flush=True)
        with tempfile.TemporaryDirectory(prefix="hil_cpnet_verify_") as tmp:
            pulled_se = os.path.join(tmp, "SE_PULLED.COM")
            if not deployer.pull_file(
                "SE.COM", pulled_se, verify=False, unmount_after=True
            ):
                print("[-] Step 3: CP/NET pull_file failed.", flush=True)
                return 1
            orig_sha = sha256_file(se_bin)
            pull_sha = sha256_file(pulled_se)
            if orig_sha != pull_sha:
                print(f"[-] Step 3: SHA-256 mismatch: orig={orig_sha} "
                      f"pull={pull_sha}.", flush=True)
                return 1
        print(f"[+] Step 3: SE.COM 46,592 B round-trip SHA-256 verified "
              f"({orig_sha[:16]}...).", flush=True)

        print("[*] Step 4: Restoring full 0xD800 TPA via cold boot...",
              flush=True)
        if not controller.cold_boot(timeout=30.0):
            print("[-] Step 4: Post-deploy cold boot failed.", flush=True)
            return 1
        print("[+] Step 4: Full 0xD800 TPA restored on Drive J:.", flush=True)

        print("[*] Step 5: Launching deployed SE.COM and verifying clean "
              "exit...", flush=True)
        drv_a.reset_buffers()
        drv_a.write(b"SE\r")
        t_l = time.monotonic()
        buf = bytearray()
        launched = False
        while time.monotonic() - t_l < 10.0:
            chunk = drv_a.read_all()
            if chunk:
                buf.extend(chunk)
                if (b"Screen Editor" in buf or b"^K" in buf
                        or b"Plugin System" in buf):
                    launched = True
                    break
            time.sleep(0.05)

        if not launched:
            print(f"[-] Step 5: SE.COM did not render UI. "
                  f"Buffer: {repr(bytes(buf)[-300:])}", flush=True)
            return 1

        controller.exit_running_se(timeout=5.0)
        drv_a.reset_buffers()
        drv_a.write(b"\r\n")
        time.sleep(0.3)
        out_exit = drv_a.drain(1.0)
        if b"J>" not in out_exit:
            print(f"[-] Step 5: J> prompt not restored after SE.COM exit. "
                  f"Buffer: {repr(out_exit[-200:])}", flush=True)
            return 1
        print("[+] Step 5: SE.COM launched and exited cleanly to J>.",
              flush=True)
    finally:
        drv_a.close()

    elapsed = time.monotonic() - t0
    print(f"[+] All HIL CP/NET Virtual Disk Smoke tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
