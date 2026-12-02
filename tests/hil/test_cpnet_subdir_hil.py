#!/usr/bin/env python3
"""HIL Test: Linux Subdirectory Traversal (FNC 0x80..0x83) on RC2014.

Validates Option 3 (optional CPNET.PRL subdirectory browsing + direct Ctrl+S
save-back inside nested Linux subdirectories on physical RC2014 hardware):
1. Creates /ROOT.TXT and /SUB1/SUB2/DEEP.TXT (1,024 B) on Linux host.
2. Opens CPNET.PRL in SE.COM, verifies 'CPNET:/' banner and SUB1 <DIR>.
3. Traverses SUB1 -> SUB2 via [Enter], verifies 'CPNET:/SUB1/SUB2' banner.
4. Opens DEEP.TXT, edits Line 1 ('SUBDIR_EDIT_'), saves via direct Ctrl+S,
   and asserts 100% SHA-256 match on /SUB1/SUB2/DEEP.TXT.
5. Re-opens CPNET.PRL and navigates back up via [Backspace] to 'CPNET:/'.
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
    skip_se = "--skip-se" in sys.argv[1:]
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

        with tempfile.TemporaryDirectory(prefix="hil_cpnet_sub_") as tmp:
            print("[*] Step 2: Deploying updated CPNET.PRL and PLUGIN.CFG "
                  "to J:...", flush=True)
            xm = XModemDeployer(drv_a, target_drive="J:", xm_drive="A:")
            if not skip_se:
                if not xm.send_file(se_bin, erase=True):
                    print("[-] Step 2: Failed deploying SE.COM.", flush=True)
                    return 1
            if not xm.send_file(cpnet_prl, erase=True):
                print("[-] Step 2: Failed deploying CPNET.PRL.", flush=True)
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
                print("[-] Step 2: Failed deploying PLUGIN.CFG.", flush=True)
                return 1
            print("[+] Step 2: Binaries and DYNAMIC PLUGIN.CFG deployed.",
                  flush=True)

            host_dir = os.path.join(tmp, "host_share")
            sub2 = os.path.join(host_dir, "SUB1", "SUB2")
            os.makedirs(sub2, exist_ok=True)
            with open(os.path.join(host_dir, "ROOT.TXT"), "wb") as fp:
                fp.write(b"ROOT_LEVEL_FILE\r\n")

            lines = [
                f"DEEP_L{i:02d}_SUBDIR_CPNET_TEST_".ljust(62, "X") + "\r\n"
                for i in range(1, 17)
            ]
            orig_bytes = "".join(lines).encode("ascii")
            deep_path = os.path.join(sub2, "DEEP.TXT")
            with open(deep_path, "wb") as fp:
                fp.write(orig_bytes)

            with CpnetSerialServer(
                root_dir=host_dir, endpoint=port_b, baudrate=115200,
                verbose=False,
            ) as srv:
                print("[*] Step 3: Launching SE.COM and opening CPNET.PRL "
                      "at root '/'...", flush=True)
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
                out_root = drv_a.read_until(b"ROOT.TXT", timeout=20.0)
                out_root += drv_a.drain(0.4)
                if (b"CPNET:/]" not in out_root
                        or b"SUB1" not in out_root
                        or b"<DIR>" not in out_root):
                    print(f"[-] Step 3: Root CPNET:/ or SUB1 <DIR> missing. "
                          f"Buffer: {repr(out_root[-300:])}", flush=True)
                    return 1
                print(f"[+] Step 3: Root 'CPNET:/' listed SUB1 <DIR> and "
                      f"ROOT.TXT ({srv.packets_served} pkts).", flush=True)

                print("[*] Step 4: Traversing SUB1 -> SUB2 and opening "
                      "DEEP.TXT...", flush=True)
                # Index 0 is SUB1 -> Enter
                drv_a.reset_buffers()
                drv_a.write(b"\r")
                out_s1 = drv_a.read_until(b"SUB2", timeout=15.0)
                out_s1 += drv_a.drain(0.3)
                if b"CPNET:/SUB1]" not in out_s1 or b".." not in out_s1:
                    print(f"[-] Step 4: Failed entering /SUB1. "
                          f"Buffer: {repr(out_s1[-300:])}", flush=True)
                    return 1

                # Index 0 is '..', Index 1 is SUB2 -> Down + Enter
                drv_a.reset_buffers()
                drv_a.write(b"\x1b[B")
                time.sleep(0.2)
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                out_s2 = drv_a.read_until(b"DEEP.TXT", timeout=15.0)
                out_s2 += drv_a.drain(0.3)
                if b"CPNET:/SUB1/SUB2]" not in out_s2:
                    print(f"[-] Step 4: Failed entering /SUB1/SUB2. "
                          f"Buffer: {repr(out_s2[-300:])}", flush=True)
                    return 1

                # Index 0 is '..', Index 1 is DEEP.TXT -> Down + Enter
                drv_a.reset_buffers()
                drv_a.write(b"\x1b[B")
                time.sleep(0.2)
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                out_ld = drv_a.read_until(b"CPNET:DEEP.TXT", timeout=20.0)
                out_ld += drv_a.drain(0.4)
                if (b"CPNET:DEEP.TXT" not in out_ld
                        or b"DEEP_L01_" not in out_ld):
                    print(f"[-] Step 4: DEEP.TXT did not load cleanly. "
                          f"Buffer: {repr(out_ld[-300:])}", flush=True)
                    return 1
                print(f"[+] Step 4: Traversed /SUB1/SUB2 and loaded DEEP.TXT "
                      f"({srv.packets_served} pkts).", flush=True)

                print("[*] Step 5: Editing DEEP.TXT and saving via direct "
                      "Ctrl+S into /SUB1/SUB2/DEEP.TXT...", flush=True)
                edit = b"SUBDIR_EDIT_"
                exp = edit + orig_bytes
                exp_sha = hashlib.sha256(exp).hexdigest()

                drv_a.reset_buffers()
                drv_a.write(edit)
                time.sleep(0.4)
                drv_a.drain(0.2)
                drv_a.write(b"\x13")
                out_sv = drv_a.read_until(b"CPNET:DEEP.TXT", timeout=25.0)
                out_sv += drv_a.drain(0.5)
                if b"CPNET:DEEP.TXT" not in out_sv:
                    print(f"[-] Step 5: Direct Ctrl+S did not redraw editor. "
                          f"Buffer: {repr(out_sv[-300:])}", flush=True)
                    return 1

                with open(deep_path, "rb") as fp:
                    got = fp.read().rstrip(b"\x1a")
                got_sha = hashlib.sha256(got).hexdigest()
                if got_sha != exp_sha:
                    print(f"[-] Step 5: SHA-256 mismatch! "
                          f"exp={exp_sha[:16]} ({len(exp)} B), "
                          f"got={got_sha[:16]} ({len(got)} B).", flush=True)
                    return 1
                print(f"[+] Step 5: Direct Ctrl+S saved /SUB1/SUB2/DEEP.TXT "
                      f"100% SHA-256 ({len(got)} B, {got_sha[:16]}..., "
                      f"{srv.packets_served} pkts).", flush=True)

                print("[*] Step 6: Re-opening CPNET.PRL and navigating back "
                      "to '/' via Backspace...", flush=True)
                drv_a.reset_buffers()
                drv_a.write(b"\x10")
                drv_a.read_until(b"CPNET", timeout=12.0)
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                drv_a.read_until(b"CPNET:/SUB1/SUB2]", timeout=15.0)
                drv_a.drain(0.3)

                # Backspace -> /SUB1
                drv_a.reset_buffers()
                drv_a.write(b"\x08")
                out_up1 = drv_a.read_until(b"CPNET:/SUB1]", timeout=15.0)
                if b"CPNET:/SUB1]" not in out_up1:
                    print(f"[-] Step 6: First Backspace did not reach /SUB1. "
                          f"Buffer: {repr(out_up1[-250:])}", flush=True)
                    return 1
                drv_a.drain(0.3)

                # Backspace -> /
                drv_a.reset_buffers()
                drv_a.write(b"\x08")
                out_up2 = drv_a.read_until(b"ROOT.TXT", timeout=15.0)
                if b"CPNET:/]" not in out_up2 or b"ROOT.TXT" not in out_up2:
                    print(f"[-] Step 6: Second Backspace did not reach '/'. "
                          f"Buffer: {repr(out_up2[-250:])}", flush=True)
                    return 1
                print(f"[+] Step 6: Navigated back to 'CPNET:/' via "
                      f"Backspace ({srv.packets_served} pkts).", flush=True)

                # Clean exit to J>
                drv_a.write(b"\x1b")
                drv_a.drain(0.4)
                drv_a.write(b"\x11")
                drv_a.read_until(b"J>", timeout=10.0)

        elapsed = time.monotonic() - t0
        print(f"[+] All CPNET: Subdirectory Navigation HIL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0

    finally:
        drv_a.close()


if __name__ == "__main__":
    sys.exit(main())
