#!/usr/bin/env python3
"""HIL Test: Live SC131 Z180 CP/NET + CPNET.PRL End-to-End Check (No PDU).

Connects to physical SC131 via ./bridgeSC131.sh:
  - Port A (ASCI0 Console, RTS/CTS):     tcp://172.19.0.1:7003
  - Port B (ASCI1 CP/NET, no-flow-ctrl): tcp://172.19.0.1:7004

Verifies without power cycling:
1. Mounts J:=SD0:37 via 'SUBMIT SE.SUB' on Drive A:.
2. Deploys SE.COM, CPNET.PRL, and DYNAMIC PLUGIN.CFG to J: (optional skips).
3. Serves /ROOT.TXT and /SC131/HELLO.TXT (2,048 B) over Port B (7004).
4. Opens CPNET.PRL inside SE.COM, traverses into /SC131, loads HELLO.TXT,
   edits Line 1 ('SC131_Z180_OK_'), saves via direct Ctrl+S, and verifies
   100% SHA-256 byte-for-byte match on Linux.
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
from tests.hil.serial_driver import SerialDriver
from tests.hil.xmodem_transfer import XModemDeployer


def main() -> int:
    t0 = time.monotonic()
    skip_deploy = "--skip-deploy" in sys.argv[1:]
    skip_se = "--skip-se" in sys.argv[1:]
    port_a = "tcp://172.19.0.1:7003"
    port_b = "tcp://172.19.0.1:7004"
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    cpnet_prl = os.path.join(REPO_ROOT, "plugins", "CPNET.PRL")

    for path in (se_bin, cpnet_prl):
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing binary: {path}", flush=True)
            return 1

    print("[*] Step 1: Connecting to SC131 Port A (7003) and mounting "
          "J:=SD0:37 via SUBMIT SE.SUB...", flush=True)
    drv_a = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
    drv_a.open()
    try:
        drv_a.drain(0.3)
        drv_a.write(b"\r")
        out_p = drv_a.drain(0.5)
        if b"J>" not in out_p:
            drv_a.write(b"\x11")
            out_q = drv_a.read_until(b"Save", timeout=3.0)
            if b"Save" in out_q:
                drv_a.drain(0.2)
                drv_a.write(b"n")
            out_p = drv_a.read_until(b"J>", timeout=5.0)
        if b"J>" not in out_p:
            drv_a.write(b"A:\r")
            drv_a.read_until(b"A>", timeout=8.0)
            drv_a.drain(0.2)
            drv_a.write(b"SUBMIT SE.SUB\r")
            out_sub = drv_a.read_until(b"J>", timeout=15.0)
            if b"J>" not in out_sub:
                print(f"[-] Step 1: SUBMIT SE.SUB did not reach J>. "
                      f"Buffer: {repr(out_sub[-250:])}", flush=True)
                return 1
        print("[+] Step 1: SC131 active at Drive J: (no power cycle).",
              flush=True)

        with tempfile.TemporaryDirectory(prefix="sc131_hil_") as tmp:
            if skip_deploy:
                print("[+] Step 2: Skipping XMODEM deploy (--skip-deploy).",
                      flush=True)
            else:
                print("[*] Step 2: Deploying binaries and DYNAMIC "
                      "PLUGIN.CFG to SC131 J:...", flush=True)
                xm = XModemDeployer(drv_a, target_drive="J:", xm_drive="A:")
                if not skip_se:
                    if not xm.send_file(se_bin, erase=True):
                        print("[-] Step 2: Failed deploying SE.COM.",
                              flush=True)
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
                print("[+] Step 2: SC131 binaries and PLUGIN.CFG deployed.",
                      flush=True)

            host_dir = os.path.join(tmp, "share")
            sub_dir = os.path.join(host_dir, "SC131")
            os.makedirs(sub_dir, exist_ok=True)
            with open(os.path.join(host_dir, "ROOT.TXT"), "wb") as fp:
                fp.write(b"SC131_ROOT_FILE\r\n")

            lines = [
                f"SC131_L{i:02d}_Z180_ASCI1_CPNET_TEST_".ljust(62, "Z")
                + "\r\n"
                for i in range(1, 33)
            ]
            orig = "".join(lines).encode("ascii")
            hello_path = os.path.join(sub_dir, "HELLO.TXT")
            with open(hello_path, "wb") as fp:
                fp.write(orig)

            with CpnetSerialServer(
                root_dir=host_dir, endpoint=port_b, baudrate=115200,
                verbose=False,
            ) as srv:
                print("[*] Step 3: Launching SE.COM and opening CPNET.PRL "
                      "over SC131 ASCI1 (7004)...", flush=True)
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
                        or b"SC131" not in out_root
                        or b"<DIR>" not in out_root):
                    print(f"[-] Step 3: CPNET:/ or SC131 <DIR> missing. "
                          f"Buffer: {repr(out_root[-300:])}", flush=True)
                    return 1
                print(f"[+] Step 3: SC131 ASCI1 CP/NET link up — 'CPNET:/' "
                      f"listed SC131 <DIR> ({srv.packets_served} pkts).",
                      flush=True)

                print("[*] Step 4: Entering /SC131, opening HELLO.TXT "
                      "(2,048 B), editing, and saving via Ctrl+S...",
                      flush=True)
                drv_a.reset_buffers()
                drv_a.write(b"\r")
                out_sub = drv_a.read_until(b"HELLO.TXT", timeout=15.0)
                out_sub += drv_a.drain(0.3)
                if b"CPNET:/SC131]" not in out_sub:
                    print(f"[-] Step 4: Failed entering /SC131. "
                          f"Buffer: {repr(out_sub[-250:])}", flush=True)
                    return 1

                drv_a.reset_buffers()
                drv_a.write(b"\x1b[B")
                time.sleep(0.2)
                drv_a.drain(0.2)
                drv_a.write(b"\r")
                out_ld = drv_a.read_until(b"CPNET:HELLO.TX", timeout=20.0)
                out_ld += drv_a.drain(0.4)
                if (b"CPNET:HELLO.TX" not in out_ld
                        or b"SC131_L01_" not in out_ld):
                    print(f"[-] Step 4: HELLO.TXT did not load cleanly. "
                          f"Buffer: {repr(out_ld[-300:])}", flush=True)
                    return 1

                edit = b"SC131_Z180_OK_"
                exp = edit + orig
                exp_sha = hashlib.sha256(exp).hexdigest()

                drv_a.reset_buffers()
                drv_a.write(edit)
                time.sleep(0.4)
                drv_a.drain(0.2)
                drv_a.write(b"\x13")
                out_sv = drv_a.read_until(b"CPNET:HELLO.TX", timeout=25.0)
                out_sv += drv_a.drain(0.5)
                if b"CPNET:HELLO.TX" not in out_sv:
                    print(f"[-] Step 4: Direct Ctrl+S failed on SC131. "
                          f"Buffer: {repr(out_sv[-300:])}", flush=True)
                    return 1

                with open(hello_path, "rb") as fp:
                    got = fp.read().rstrip(b"\x1a")
                got_sha = hashlib.sha256(got).hexdigest()
                if got_sha != exp_sha:
                    print(f"[-] Step 4: SHA-256 mismatch! "
                          f"exp={exp_sha[:16]} ({len(exp)} B), "
                          f"got={got_sha[:16]} ({len(got)} B).", flush=True)
                    return 1
                print(f"[+] Step 4: SC131 direct Ctrl+S saved /SC131/HELLO.TXT"
                      f" 100% SHA-256 ({len(got)} B, {got_sha[:16]}..., "
                      f"{srv.packets_served} pkts).", flush=True)

                drv_a.write(b"\x11")
                drv_a.read_until(b"J>", timeout=10.0)

        elapsed = time.monotonic() - t0
        print(f"[+] All SC131 End-to-End CP/NET HIL tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return 0
    finally:
        drv_a.close()


if __name__ == "__main__":
    sys.exit(main())
