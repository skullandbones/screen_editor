#!/usr/bin/env python3
"""
tests/hil/test_z80dbg_native_hil.py - Physical RC2014 HIL Native & Verify Test

Validates Z80DBG.PRL Picturesque Common-RAM native execution buffer and
lockstep hardware-vs-software verification (VERIFY mode) on physical RC2014
silicon (tcp://172.19.0.1:7001, Drive J:):
1. Cold-boots physical RC2014 to Drive J:.
2. Assembles TEST.COM (full Base/CB/ED/DD/FD/DDCB/FDCB/LDIR/CPIR/stack sweep)
   and deploys SE.COM, PLUGIN.PRL, Z80DBG.PRL, PLUGIN.CFG, TEST.ASM, TEST.COM
   via XMODEM (or uses --skip-deploy for repeat runs).
3. Runs TEST.COM natively on bare-metal physical silicon for ground truth.
4. Launches Z80DBG.PRL inside SE.COM on physical RC2014:
   - VERIFY (Lockstep) mode: runs every safe op on BOTH real silicon and
     VCPU_STEP_SW, asserting 0 diffs and 100% digest parity.
   - SIM (Safe) mode: runs TEST.COM and times wall-clock execution.
   - NATIVE (Hybrid) mode: steps + runs TEST.COM and times wall-clock speed.
5. Verifies clean Quit back to SE.COM and CP/M J> prompt.
"""

import os
import re
import subprocess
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
from tests.test_z80dbg_native_verify import TEST_COM_ASM

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def find_z80asm() -> str:
    ws = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    p = os.path.join(ws, "tools", "z88dk", "bin", "z88dk-z80asm")
    if os.path.isfile(p):
        return p
    return os.path.join(
        REPO_ROOT, "..", "screen_editor", "tools", "z88dk", "bin",
        "z88dk-z80asm",
    )


def main() -> int:
    t0 = time.monotonic()
    skip_deploy = "--skip-deploy" in sys.argv[1:]
    port_a = "tcp://172.19.0.1:7001"

    bins = [
        os.path.join(REPO_ROOT, "SE.COM"),
        os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"),
        os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL"),
    ]
    for p in bins:
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing required binary: {p}", flush=True)
            return 1

    print("[*] Step 1: Connecting to RC2014 Port A and cold-booting...",
          flush=True)
    drv = SerialDriver(endpoint=port_a, baudrate=115200, timeout=2.0)
    drv.open()
    ctrl = RC2014Controller(drv, target_drive="J:")

    try:
        if not ctrl.cold_boot(timeout=35.0):
            print("[-] Step 1: RC2014 cold boot failed.", flush=True)
            return 1
        print("[+] Step 1: Physical RC2014 booted cleanly to Drive J:.",
              flush=True)

        with tempfile.TemporaryDirectory(prefix="hil_z80dbg_nat_") as tmp:
            test_asm = os.path.join(tmp, "TEST.ASM")
            test_com = os.path.join(tmp, "TEST.COM")
            cfg_p = os.path.join(tmp, "PLUGIN.CFG")

            with open(test_asm, "wb") as f:
                f.write(TEST_COM_ASM.replace("\n", "\r\n").encode("ascii"))
            res = subprocess.run(
                [find_z80asm(), "-b", f"-o={test_com}", test_asm],
                capture_output=True, text=True,
            )
            if res.returncode != 0:
                print(f"[-] Step 2: Failed assembling TEST.ASM. "
                      f"Buffer: {repr(res.stderr)}", flush=True)
                return 1

            cfg_b = b"SLOT0=Z80DBG.PRL,DYNAMIC\r\n"
            cfg_b += b"\x1a" * (256 - len(cfg_b))
            with open(cfg_p, "wb") as f:
                f.write(cfg_b)

            xm = XModemDeployer(drv, target_drive="J:", xm_drive="A:")
            deploy_list = [test_asm, test_com, cfg_p]
            if not skip_deploy:
                deploy_list = bins + deploy_list
            print(f"[*] Step 2: Deploying {len(deploy_list)} file(s) to "
                  "physical RC2014 J: via XMODEM...", flush=True)
            for fpath in deploy_list:
                if not xm.send_file(fpath, erase=True):
                    print(f"[-] Step 2: XMODEM deploy failed for {fpath}.",
                          flush=True)
                    return 1
            print("[+] Step 2: Deployment to Drive J: succeeded.", flush=True)

            print("[*] Step 3: Running TEST.COM bare-metal on physical "
                  "RC2014 silicon...", flush=True)
            drv.reset_buffers()
            drv.write(b"TEST\r")
            out_gt = drv.read_until(b"J>", timeout=15.0)
            plain_gt = strip_ansi(out_gt)
            m = re.search(rb"VFY_OK:([0-9A-F]{4})", plain_gt)
            if not m:
                print(f"[-] Step 3: Bare-metal TEST.COM digest missing. "
                      f"Buffer: {repr(plain_gt[-400:])}", flush=True)
                return 1
            golden_tag = b"VFY_OK:" + m.group(1)
            print(f"[+] Step 3: Physical silicon ground truth: "
                  f"{golden_tag.decode('ascii')}.", flush=True)

            print("[*] Step 4: Launching SE TEST.ASM -> Z80DBG.PRL and "
                  "running VERIFY (Lockstep) on silicon...", flush=True)
            drv.reset_buffers()
            drv.write(b"SE TEST.ASM\r")
            out_se = drv.read_until(b"Col 0", timeout=30.0)
            out_se += drv.drain(0.6)
            if b"Editor keys" not in strip_ansi(out_se):
                print(f"[-] Step 4: SE.COM failed opening TEST.ASM. "
                      f"Buffer: {repr(strip_ansi(out_se)[-350:])}", flush=True)
                return 1

            drv.write(b"\x10")
            out_cp = drv.read_until(b"Z80DBG", timeout=15.0)
            out_cp += drv.drain(0.3)
            if b"Z80DBG" not in strip_ansi(out_cp):
                print(f"[-] Step 4: Ctrl+P missing Z80DBG. "
                      f"Buffer: {repr(strip_ansi(out_cp)[-350:])}", flush=True)
                return 1
            drv.write(b"\r")
            out_d = drv.read_until(b"TEST.COM [PAUSED]", timeout=25.0)
            out_d += drv.drain(0.5)
            if b"TEST.COM [PAUSED]" not in strip_ansi(out_d):
                print(f"[-] Step 4: Z80DBG failed loading TEST.COM. "
                      f"Buffer: {repr(strip_ansi(out_d)[-400:])}", flush=True)
                return 1

            # Toggle default NATIVE -> VERIFY (Lockstep) via [V]
            drv.write(b"v")
            out_v = drv.read_until(b"VERIFY (Lockstep)", timeout=12.0)
            out_v += drv.drain(0.3)
            if b"VERIFY (Lockstep)" not in strip_ansi(out_v):
                print(f"[-] Step 4: [V] did not switch to VERIFY mode. "
                      f"Buffer: {repr(strip_ansi(out_v)[-400:])}", flush=True)
                return 1

            t_v0 = time.monotonic()
            drv.write(b"r")
            out_vr = drv.read_until(b"[EXITED: Ctrl+] Debug]", timeout=60.0)
            out_vr += drv.drain(0.5)
            t_v = time.monotonic() - t_v0
            plain_vr = strip_ansi(out_vr)
            if b"VFY @" in plain_vr or b"[FAULT]" in plain_vr:
                print(f"[-] Step 4: LOCKSTEP HARDWARE MISMATCH! "
                      f"Buffer: {repr(plain_vr[-600:])}", flush=True)
                return 1
            if golden_tag not in plain_vr:
                print(f"[-] Step 4: VERIFY mode digest mismatch. "
                      f"Buffer: {repr(plain_vr[-600:])}", flush=True)
                return 1
            drv.write(b"\x1d")
            drv.read_until(b"[EXITED]", timeout=12.0)
            drv.drain(0.4)
            print(f"[+] Step 4: Physical silicon VERIFY (Lockstep) passed "
                  f"with 0 diffs ({golden_tag.decode('ascii')}) in {t_v:.2f}s!",
                  flush=True)

            print("[*] Step 5: Benchmarking SIM (Safe) vs NATIVE (Hybrid) "
                  "on physical RC2014...", flush=True)
            drv.write(b"v")
            drv.read_until(b"SIM (Safe)", timeout=10.0)
            drv.drain(0.3)
            t_s0 = time.monotonic()
            drv.write(b"r")
            out_sr = drv.read_until(b"[EXITED: Ctrl+] Debug]", timeout=45.0)
            out_sr += drv.drain(0.4)
            t_s = time.monotonic() - t_s0
            if golden_tag not in strip_ansi(out_sr):
                print(f"[-] Step 5: SIM mode digest mismatch. "
                      f"Buffer: {repr(strip_ansi(out_sr)[-400:])}", flush=True)
                return 1
            drv.write(b"\x1d")
            drv.read_until(b"[EXITED]", timeout=12.0)
            drv.drain(0.4)

            drv.write(b"v")
            drv.read_until(b"NATIVE (Hybrid)", timeout=10.0)
            drv.drain(0.3)
            t_n0 = time.monotonic()
            drv.write(b"r")
            out_nr = drv.read_until(b"[EXITED: Ctrl+] Debug]", timeout=45.0)
            out_nr += drv.drain(0.4)
            t_n = time.monotonic() - t_n0
            if golden_tag not in strip_ansi(out_nr):
                print(f"[-] Step 5: NATIVE mode digest mismatch. "
                      f"Buffer: {repr(strip_ansi(out_nr)[-400:])}", flush=True)
                return 1
            drv.write(b"\x1d")
            drv.read_until(b"[EXITED]", timeout=12.0)
            drv.drain(0.4)
            print(f"[+] Step 5: SIM={t_s:.2f}s, NATIVE={t_n:.2f}s, "
                  f"VERIFY={t_v:.2f}s — all matched "
                  f"{golden_tag.decode('ascii')}.", flush=True)

            print("[*] Step 6: Exiting Z80DBG.PRL and SE.COM back to J>...",
                  flush=True)
            drv.write(b"q")
            drv.read_until(b"Editor keys", timeout=15.0)
            drv.drain(0.4)
            drv.write(b"\x11")
            out_ex = drv.read_until(b"J>", timeout=15.0)
            if b"J>" not in strip_ansi(out_ex):
                print(f"[-] Step 6: Failed returning to J>. "
                      f"Buffer: {repr(out_ex[-250:])}", flush=True)
                return 1
            print("[+] Step 6: Clean exit to J> verified.", flush=True)

            elapsed = time.monotonic() - t0
            print(f"[+] All Physical RC2014 Native & Lockstep HIL tests "
                  f"PASSED in {elapsed:.2f}s!", flush=True)
            return 0
    finally:
        drv.close()


if __name__ == "__main__":
    sys.exit(main())
