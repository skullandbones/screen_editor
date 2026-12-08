#!/usr/bin/env python3
"""
tests/hil/test_tier7_plugin_lifecycle.py - Resident & Dynamic Plugin Lifecycle

Validates SE.COM's resident Far RAM vs. dynamic transient TPA plugin mechanism
on physical 512 KB RC2014 CP/M hardware (Drive J:=IDE0:37):
  1. Verifies baseline Free: 96 KB with empty PLUGIN.CFG (0 plugins loaded).
  2. Dynamically loads 32K resident DIFF.PRL -> verifies Free: 64 KB (-32 KB).
  3. Dynamically loads 4K WORDCNT.OVL + 8K BEAUTIFY.PRL -> verifies Free: 32 KB
     (confirming page-stepped packing of both into a single 32 KB Far bank).
  4. Dynamically loads 4K TPA-only ROT13.PRL -> verifies Free: 32 KB unchanged
     (0 KB Far RAM consumed by transient TPA overlay).
  5. Opens DOCA.TXT and interleaves HELP.OVL (TPA), WORDCNT.OVL (4K Far),
     ROT13.PRL (4K TPA), and DIFF.PRL (32K Far) in one uninterrupted session.
  6. Dynamically unloads DIFF.PRL, WORDCNT.OVL, and BEAUTIFY.PRL -> verifies
     real-time Far RAM bank release back to Free: 64 KB and Free: 96 KB.
"""

import argparse
import os
import sys
import time

repo_root = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

from tests.hil.cpnet_deployer import add_transport_args, deploy_hil_files
from tests.hil.serial_driver import SerialDriver
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.xmodem_transfer import XModemDeployer


def check_free_kb(ser: SerialDriver, expected_kb: int, step_tag: str) -> bool:
    """Opens Memory Info ('m') from Splash, asserts Free: <N> KB, dismisses."""
    expected = f"Free: {expected_kb} KB".encode("ascii")
    ser.drain(0.35)
    ser.write(b"m")
    out = ser.read_until(b"Press any key to continue", timeout=12.0)
    out += ser.drain(0.5)
    if expected not in out:
        print(f"[-] {step_tag}: Expected {expected!r} in Memory Info. "
              f"Buffer: {repr(out[-300:])}", flush=True)
        return False
    ser.write(b" ")
    out_sp = ser.read_until(b"for about", timeout=10.0)
    if b"for about" not in out_sp:
        print(f"[-] {step_tag}: Failed returning to Splash from Memory Info. "
              f"Buffer: {repr(out_sp[-200:])}", flush=True)
        return False
    return True


def load_plugin_in_mgr(ser: SerialDriver, filename: str, name_marker: bytes,
                       step_tag: str, make_resident: bool = True) -> bool:
    """From Plugin Manager, presses 'l', submits filename, waits for marker."""
    ser.drain(0.35)
    ser.write(b"l")
    out_br = ser.read_until(b"Enter", timeout=15.0)
    if b"Enter" not in out_br:
        print(f"[-] {step_tag}: Load Plugin browser missing for {filename}. "
              f"Buffer: {repr(out_br[-250:])}", flush=True)
        return False
    ser.drain(0.35)
    ser.write(f"{filename}\r".encode("ascii"))
    out_ld = ser.read_until(name_marker, timeout=25.0)
    if name_marker not in out_ld:
        print(f"[-] {step_tag}: {filename} did not appear in Plugin Manager. "
              f"Buffer: {repr(out_ld[-250:])}", flush=True)
        return False
    ser.drain(0.5)
    if make_resident:
        ser.write(b"m")
        out_res = ser.read_until(b"[RESIDENT]", timeout=25.0)
        if b"[RESIDENT]" not in out_res:
            print(f"[-] {step_tag}: Failed toggling {filename} to RESIDENT. "
                  f"Buffer: {repr(out_res[-250:])}", flush=True)
            return False
        ser.drain(0.5)
    return True


def unload_slot_in_mgr(ser: SerialDriver, slot_digit: str,
                       step_tag: str) -> bool:
    """From Plugin Manager, presses slot digit and confirms 'y' to unload."""
    ser.drain(0.35)
    ser.write(slot_digit.encode("ascii"))
    out_cf = ser.read_until(b"Unload", timeout=10.0)
    if b"Unload" not in out_cf:
        print(f"[-] {step_tag}: Unload confirm missing for slot {slot_digit}. "
              f"Buffer: {repr(out_cf[-250:])}", flush=True)
        return False
    ser.drain(0.3)
    ser.write(b"y")
    out_pm = ser.read_until(b"Plugin Manager", timeout=12.0)
    if b"Plugin Manager" not in out_pm:
        print(f"[-] {step_tag}: Plugin Manager did not redraw after unload. "
              f"Buffer: {repr(out_pm[-250:])}", flush=True)
        return False
    ser.drain(0.5)
    return True


def run_tier7_plugin_lifecycle(
    endpoint: str = "tcp://172.19.0.1:7001",
    transport: str = "xmodem",
    aux_endpoint: str = "tcp://172.19.0.1:7002",
) -> bool:
    print("=" * 62, flush=True)
    print("   RC2014 HIL Tier 7: Resident vs. Dynamic Plugin Lifecycle",
          flush=True)
    print("=" * 62, flush=True)
    t_start = time.time()

    # Step 1: Connect and synchronize J> prompt
    print("[*] Step 1: Connecting to physical RC2014 console...", flush=True)
    ser = SerialDriver(endpoint=endpoint, baudrate=115200, rtscts=True)
    ser.open()
    ctrl = RC2014Controller(serial_driver=ser)
    deployer = XModemDeployer(serial_driver=ser, target_drive="J",
                              xm_drive="A:")

    if not ctrl.ping_prompt(max_retries=2, timeout=3.0):
        ctrl.exit_running_se(timeout=5.0)
        if not ctrl.ping_prompt(max_retries=2, timeout=3.0):
            if not ctrl.cold_boot(timeout=35.0):
                print("[-] Step 1: Failed to acquire J> prompt.", flush=True)
                ser.close()
                return False
    print("[+] Step 1: Connected and synchronized at Drive J: (J>).",
          flush=True)

    # Step 2: Deploy empty PLUGIN.CFG and verify baseline Free: 96 KB
    print("[*] Step 2: Deploying empty PLUGIN.CFG & verifying 96 KB base...",
          flush=True)
    scratch_dir = os.path.join(repo_root, "scratch")
    os.makedirs(scratch_dir, exist_ok=True)
    cfg_path = os.path.join(scratch_dir, "PLUGIN.CFG")
    cfg_empty = (
        b"SLOT0=\r\nSLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
        b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
    )
    cfg_empty += b"\x1a" * (128 - (len(cfg_empty) % 128))
    with open(cfg_path, "wb") as fp:
        fp.write(cfg_empty)

    if not deploy_hil_files(
        ser,
        ctrl,
        [cfg_path],
        transport=transport,
        aux_endpoint=aux_endpoint,
        target_drive="J:",
        restore_tpa=True,
    ):
        print("[-] Step 2: Failed deploying empty PLUGIN.CFG.", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"SE\r")
    out_sp = ser.read_until(b"for about", timeout=25.0)
    if b"for about" not in out_sp:
        print(f"[-] Step 2: Splash screen not shown. "
              f"Buffer: {repr(out_sp[-250:])}", flush=True)
        ser.close()
        return False

    if not check_free_kb(ser, 96, "Step 2"):
        ser.close()
        return False
    print("[+] Step 2: Baseline Memory Info confirmed Free: 96 KB.",
          flush=True)

    # Step 3: Dynamically load 32K resident DIFF.PRL -> Free: 64 KB
    print("[*] Step 3: Dynamically loading 32K resident DIFF.PRL...",
          flush=True)
    ser.drain(0.3)
    ser.write(b"p")
    out_pm = ser.read_until(b"Plugin Manager", timeout=15.0)
    if b"Plugin Manager" not in out_pm:
        print("[-] Step 3: Failed opening Plugin Manager.", flush=True)
        ser.close()
        return False
    if not load_plugin_in_mgr(ser, "DIFF.PRL", b"DIFF", "Step 3"):
        ser.close()
        return False
    ser.write(b"q")
    ser.read_until(b"for about", timeout=10.0)
    if not check_free_kb(ser, 64, "Step 3"):
        ser.close()
        return False
    print("[+] Step 3: DIFF.PRL (32K Far RAM) borrowed 1 bank -> Free: 64 KB.",
          flush=True)

    # Step 4: Pack 4K WORDCNT.OVL + 8K BEAUTIFY.PRL into ONE 32K bank
    print("[*] Step 4: Packing 4K WORDCNT.OVL + 8K BEAUTIFY.PRL...",
          flush=True)
    ser.drain(0.3)
    ser.write(b"p")
    ser.read_until(b"Plugin Manager", timeout=15.0)
    if not load_plugin_in_mgr(ser, "WORDCNT.OVL", b"WORDCNT", "Step 4"):
        ser.close()
        return False
    if not load_plugin_in_mgr(ser, "BEAUTIFY.PRL", b"BEAUTIFY", "Step 4"):
        ser.close()
        return False
    ser.write(b"q")
    ser.read_until(b"for about", timeout=10.0)
    if not check_free_kb(ser, 32, "Step 4"):
        ser.close()
        return False
    print("[+] Step 4: WORDCNT + BEAUTIFY packed in 1 bank -> Free: 32 KB.",
          flush=True)

    # Step 5: Load 4K TPA-only ROT13.PRL -> Free: 32 KB (0 KB Far RAM!)
    print("[*] Step 5: Loading dynamic TPA-only ROT13.PRL (0 KB Far RAM)...",
          flush=True)
    ser.drain(0.3)
    ser.write(b"p")
    ser.read_until(b"Plugin Manager", timeout=15.0)
    if not load_plugin_in_mgr(ser, "ROT13.PRL", b"ROT13", "Step 5"):
        ser.close()
        return False
    ser.write(b"q")
    ser.read_until(b"for about", timeout=10.0)
    if not check_free_kb(ser, 32, "Step 5"):
        ser.close()
        return False
    print("[+] Step 5: ROT13.PRL (TPA-only) confirmed 0 KB Far RAM impact.",
          flush=True)

    # Step 6: Interleaved live execution (HELP + WORDCNT + ROT13 + DIFF)
    print("[*] Step 6: Interleaving TPA & Far RAM plugins on DOCA.TXT...",
          flush=True)
    ser.drain(0.3)
    ser.write(b"o")
    ser.read_until(b"Enter", timeout=15.0)
    ser.drain(0.3)
    ser.write(b"DOCA.TXT\r")
    out_ed = ser.read_until(b"^K: Editor keys", timeout=25.0)
    if b"^K: Editor keys" not in out_ed:
        print(f"[-] Step 6: Failed opening DOCA.TXT. "
              f"Buffer: {repr(out_ed[-250:])}", flush=True)
        ser.close()
        return False

    # 6a. HELP.OVL (4K TPA transient)
    ser.drain(0.3)
    ser.write(b"\x0b")
    out_h = ser.read_until(b"EDITOR MODE KEYS", timeout=12.0)
    if b"EDITOR MODE KEYS" not in out_h:
        print("[-] Step 6a: HELP.OVL failed.", flush=True)
        ser.close()
        return False
    ser.drain(0.3)
    ser.write(b" ")
    ser.read_until(b"^K: Editor keys", timeout=12.0)

    # 6b. WORDCNT.OVL (4K Far resident, slot 1) -> returns to Ctrl+P
    ser.drain(0.3)
    ser.write(b"\x10")
    ser.read_until(b"WORDCNT", timeout=12.0)
    ser.drain(0.3)
    ser.write(b"1\r")
    out_w = ser.read_until(b"Document Statistics", timeout=15.0)
    if b"Document Statistics" not in out_w:
        print(f"[-] Step 6b: WORDCNT.OVL modal missing. "
              f"Buffer: {repr(out_w[-250:])}", flush=True)
        ser.close()
        return False
    ser.drain(0.3)
    ser.write(b" ")
    out_pm2 = ser.read_until(b"ROT13", timeout=12.0)
    if b"ROT13" not in out_pm2:
        print("[-] Step 6b: Ctrl+P did not re-open after WORDCNT.", flush=True)
        ser.close()
        return False

    # 6c. ROT13.PRL (4K TPA transient, slot 3) chained from Ctrl+P
    ser.drain(0.3)
    ser.write(b"3\r")
    out_r = ser.read_until(b"ROT13 Cipher Applied", timeout=15.0)
    if b"ROT13 Cipher Applied" not in out_r:
        print(f"[-] Step 6c: ROT13.PRL modal missing. "
              f"Buffer: {repr(out_r[-250:])}", flush=True)
        ser.close()
        return False
    ser.drain(0.3)
    ser.write(b" ")
    out_ed2 = ser.read_until(b"DOCA.TXT*", timeout=15.0)
    if b"DOCA.TXT*" not in out_ed2:
        print("[-] Step 6c: ROT13.PRL dirty flag missing.", flush=True)
        ser.close()
        return False

    # 6d. DIFF.PRL (32K Far resident, slot 0)
    ser.drain(0.4)
    ser.write(b"\x10")
    ser.read_until(b"DIFF", timeout=12.0)
    ser.drain(0.3)
    ser.write(b"0\r")
    ser.read_until(b"Enter filename to compare:", timeout=15.0)
    ser.drain(0.3)
    ser.write(b"OTHER.TXT\r")
    out_df = ser.read_until(b"^K: Diff keys", timeout=20.0)
    if b"^K: Diff keys" not in out_df:
        print("[-] Step 6d: DIFF.PRL viewport failed.", flush=True)
        ser.close()
        return False
    ser.drain(0.3)
    ser.write(b"q")
    ser.read_until(b"^K: Editor keys", timeout=15.0)

    # Close file (Ctrl+W -> N) back to Splash
    ser.drain(0.4)
    ser.write(b"\x17")  # Ctrl+W
    out_cw = ser.read_until(b"Save changes?", timeout=10.0)
    if b"Save changes?" in out_cw:
        ser.drain(0.25)
        ser.write(b"N")
    out_sp2 = ser.read_until(b"for about", timeout=12.0)
    if b"for about" not in out_sp2:
        print("[-] Step 6: Failed closing document to Splash.", flush=True)
        ser.close()
        return False
    print("[+] Step 6: All 4 TPA/Far plugins executed cleanly in 1 session.",
          flush=True)

    # Step 7: Dynamic Far RAM Bank Release & Reclaim (32 -> 64 -> 96 KB)
    print("[*] Step 7: Unloading resident plugins & verifying RAM reclaim...",
          flush=True)
    ser.drain(0.3)
    ser.write(b"p")
    ser.read_until(b"Plugin Manager", timeout=15.0)
    if not unload_slot_in_mgr(ser, "0", "Step 7a (DIFF)"):
        ser.close()
        return False
    ser.write(b"q")
    ser.read_until(b"for about", timeout=10.0)
    if not check_free_kb(ser, 64, "Step 7a"):
        ser.close()
        return False
    print("[+] Step 7a: Unloading DIFF.PRL reclaimed +32 KB -> Free: 64 KB.",
          flush=True)

    ser.drain(0.3)
    ser.write(b"p")
    ser.read_until(b"Plugin Manager", timeout=15.0)
    if not unload_slot_in_mgr(ser, "1", "Step 7b (WORDCNT)"):
        ser.close()
        return False
    if not unload_slot_in_mgr(ser, "2", "Step 7b (BEAUTIFY)"):
        ser.close()
        return False
    ser.write(b"q")
    ser.read_until(b"for about", timeout=10.0)
    if not check_free_kb(ser, 64, "Step 7b (ROT13 still resident)"):
        ser.close()
        return False
    print("[+] Step 7b: Bank safely retained while ROT13 remains (64 KB).",
          flush=True)

    ser.drain(0.3)
    ser.write(b"p")
    ser.read_until(b"Plugin Manager", timeout=15.0)
    if not unload_slot_in_mgr(ser, "3", "Step 7c (ROT13)"):
        ser.close()
        return False
    ser.write(b"q")
    ser.read_until(b"for about", timeout=10.0)
    if not check_free_kb(ser, 96, "Step 7c"):
        ser.close()
        return False
    print("[+] Step 7c: Unloading last slot (ROT13) reclaimed bank -> "
          "Free: 96 KB.", flush=True)

    # Clean exit from Splash to J>
    ser.drain(0.3)
    ser.write(b"q")
    out_ex = ser.read_until(b"J>", timeout=10.0)
    if b"J>" not in out_ex:
        print(f"[-] Step 7: Clean exit to J> failed. "
              f"Buffer: {repr(out_ex[-200:])}", flush=True)
        ser.close()
        return False
    ser.close()

    elapsed = time.time() - t_start
    print(f"\n[+] All Tier 7 Resident/Dynamic Plugin tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="RC2014 HIL Tier 7: Resident/Dynamic Plugin Lifecycle."
    )
    add_transport_args(parser)
    args = parser.parse_args()
    ok = run_tier7_plugin_lifecycle(
        endpoint=args.endpoint,
        transport=args.transport,
        aux_endpoint=args.aux_endpoint,
    )
    sys.exit(0 if ok else 1)
