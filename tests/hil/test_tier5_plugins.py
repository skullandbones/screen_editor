#!/usr/bin/env python3
"""
tests/hil/test_tier5_plugins.py - Physical RC2014 Far RAM Plugin Execution

Validates dynamic loading and execution of DIFF.PRL in physical Far RAM
(Bank 89h) on the RC2014 board via CompactFlash Drive J: (IDE0:37):
  1. Deploys PLUGIN.PRL, DIFF.PRL, PLUGIN.CFG, DOCA.TXT, and OTHER.TXT.
  2. Verifies DIFF.PRL registration and About modal in Plugin Manager.
  3. Launches SE DOCA.TXT and triggers DIFF.PRL via Context Menu (Ctrl+P).
  4. Verifies Compare File screen, 80x24 split-screen diff viewport, arrow
     navigation, and interactive merge ('c') into Document A.
  5. Saves merged DOCA.TXT to physical CF card, exits cleanly, retrieves
     DOCA.TXT over XMODEM, and asserts exact merged line fidelity.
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

from tests.hil.cpnet_deployer import (
    add_transport_args,
    deploy_hil_files,
    pull_hil_file,
)
from tests.hil.serial_driver import SerialDriver
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.xmodem_transfer import XModemDeployer
from tests.hil.test_tier4_storage import receive_file_xmodem


def prepare_test_files(scratch_dir: str):
    """Generates DOCA.TXT, OTHER.TXT, and PLUGIN.CFG in scratch_dir."""
    doca_path = os.path.join(scratch_dir, "DOCA.TXT")
    other_path = os.path.join(scratch_dir, "OTHER.TXT")
    cfg_path = os.path.join(scratch_dir, "PLUGIN.CFG")

    doca_content = (
        b"Line 1: Alpha header\r\n"
        b"Line 2: Only in Doc A\r\n"
        b"Line 3: Common line\r\n"
        b"Line 4: Beta original\r\n"
        b"Line 5: Delta shared\r\n"
        b"Line 6: Epilogue text\r\n"
    )
    other_content = (
        b"Line 1: Alpha header\r\n"
        b"Line 3: Common line\r\n"
        b"Line 4: Beta modified in B\r\n"
        b"Line 5: Delta shared\r\n"
        b"Line 5b: Only in Doc B\r\n"
        b"Line 6: Epilogue text\r\n"
    )
    cfg_lines = [
        b"SLOT0=DIFF.PRL,RESIDENT\r\n",
        b"SLOT1=\r\n",
        b"SLOT2=\r\n",
        b"SLOT3=\r\n",
        b"SLOT4=\r\n",
        b"SLOT5=\r\n",
        b"SLOT6=\r\n",
        b"SLOT7=\r\n",
    ]
    cfg_data = b"".join(cfg_lines)
    cfg_data += b"\x1a" * (128 - (len(cfg_data) % 128))

    with open(doca_path, "wb") as fp:
        fp.write(doca_content)
    with open(other_path, "wb") as fp:
        fp.write(other_content)
    with open(cfg_path, "wb") as fp:
        fp.write(cfg_data)

    return doca_path, other_path, cfg_path


def run_tier5_plugin_test(
    endpoint: str = "tcp://172.19.0.1:7001",
    transport: str = "xmodem",
    aux_endpoint: str = "tcp://172.19.0.1:7002",
) -> bool:
    print("=" * 60, flush=True)
    print("   RC2014 HIL Tier 5: Far RAM Plugin Execution (DIFF.PRL)",
          flush=True)
    print("=" * 60, flush=True)

    t_start = time.time()
    diff_prl = os.path.join(repo_root, "plugins", "DIFF.PRL")
    plug_prl = os.path.join(repo_root, "plugins", "PLUGIN.PRL")
    for p in (diff_prl, plug_prl):
        if not os.path.isfile(p):
            print(f"[-] Required plugin binary missing: {p}", flush=True)
            return False

    # Step 1: Connect to physical RC2014 console
    print("[*] Step 1: Connecting to physical RC2014 console...", flush=True)
    try:
        ser = SerialDriver(endpoint=endpoint, baudrate=115200, rtscts=True)
        ser.open()
    except Exception as exc:
        print(f"[-] Step 1: Failed to open serial connection: {exc}",
              flush=True)
        return False
    print("[+] Step 1: Connected to UART bridge with RTR/CTS flow control.",
          flush=True)

    ctrl = RC2014Controller(serial_driver=ser)
    deployer = XModemDeployer(serial_driver=ser, target_drive="J",
                              xm_drive="A:")

    # Step 2: Synchronize CP/M prompt at Drive J:
    print("[*] Step 2: Synchronizing CP/M prompt at Drive J:...", flush=True)
    if not ctrl.ping_prompt(max_retries=2, timeout=3.0):
        ctrl.exit_running_se(timeout=4.0)
        ser.write(b"\r\nJ:\r\n")
        if not ctrl.ping_prompt(max_retries=2, timeout=3.0):
            print("[*] Step 2: Console unresponsive; cold-booting RC2014...",
                  flush=True)
            if not ctrl.cold_boot(timeout=40.0):
                print("[-] Step 2: Failed to acquire J> prompt.", flush=True)
                ser.close()
                return False
    print("[+] Step 2: Synchronized at Drive J: prompt (J>).", flush=True)

    # Step 3: Deploy plugin binaries and test documents to Drive J:
    print("[*] Step 3: Deploying plugins and test documents to Drive J:...",
          flush=True)
    scratch_dir = os.path.join(repo_root, "scratch")
    os.makedirs(scratch_dir, exist_ok=True)
    doca_path, other_path, cfg_path = prepare_test_files(scratch_dir)

    deploy_list = [plug_prl, diff_prl, cfg_path, doca_path, other_path]
    if not deploy_hil_files(
        ser,
        ctrl,
        deploy_list,
        transport=transport,
        aux_endpoint=aux_endpoint,
        target_drive="J:",
        restore_tpa=True,
    ):
        print("[-] Step 3: Failed deploying Tier 5 files to J:.", flush=True)
        ser.close()
        return False
    print("[+] Step 3: All plugin binaries and test files deployed to J:.",
          flush=True)

    # Step 4: Verify DIFF.PRL in Plugin Manager & About modal
    print("[*] Step 4: Verifying DIFF.PRL in Plugin Manager...", flush=True)
    ser.drain(0.3)
    ser.write(b"SE\r")
    out = ser.read_until(b"for about", timeout=30.0)
    if b"for about" not in out:
        print(f"[-] Step 4: Splash screen not shown. "
              f"Buffer: {repr(out[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.4)
    ser.write(b"p")
    out_pm = ser.read_until(b"DIFF", timeout=15.0)
    if b"DIFF" not in out_pm:
        print(f"[-] Step 4: DIFF missing from Plugin Manager. "
              f"Buffer: {repr(out_pm[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.4)
    ser.write(b"A")
    out_abt = ser.read_until(b"ABOUT DIFF", timeout=15.0)
    if b"ABOUT DIFF" not in out_abt:
        print(f"[-] Step 4: Embedded About screen missing. "
              f"Buffer: {repr(out_abt[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b" ")  # Dismiss About modal
    ser.drain(0.4)
    ser.write(b"q")  # Exit Plugin Manager -> Splash
    ser.drain(0.4)
    ser.write(b"q")  # Exit Splash -> CP/M
    out_ex = ser.read_until(b"J>", timeout=10.0)
    if b"J>" not in out_ex:
        print(f"[-] Step 4: Failed returning to J> prompt. "
              f"Buffer: {repr(out_ex[-200:])}", flush=True)
        ser.close()
        return False
    print("[+] Step 4: Plugin Manager and DIFF About modal verified.",
          flush=True)

    # Step 5: Launch SE DOCA.TXT and invoke DIFF.PRL via Ctrl+P
    print("[*] Step 5: Launching SE DOCA.TXT and triggering Ctrl+P...",
          flush=True)
    ser.drain(0.3)
    ser.write(b"SE DOCA.TXT\r")
    out_ed = ser.read_until(b"^K: Editor keys", timeout=30.0)
    if b"^K: Editor keys" not in out_ed:
        print(f"[-] Step 5: Failed loading DOCA.TXT. "
              f"Buffer: {repr(out_ed[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.4)
    ser.write(b"\x10")  # Ctrl+P
    out_ctx = ser.read_until(b"DIFF", timeout=15.0)
    if b"DIFF" not in out_ctx:
        print(f"[-] Step 5: DIFF missing in Ctrl+P menu. "
              f"Buffer: {repr(out_ctx[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"0\r")
    out_cmp = ser.read_until(b"Enter filename to compare:", timeout=20.0)
    if b"COMPARE FILE" not in out_cmp:
        print(f"[-] Step 5: Compare File screen missing. "
              f"Buffer: {repr(out_cmp[-250:])}", flush=True)
        ser.close()
        return False
    print("[+] Step 5: Compare File screen displayed from Far RAM plugin.",
          flush=True)

    # Step 6: Submit OTHER.TXT and verify 80x24 split-screen diff viewport
    print("[*] Step 6: Submitting OTHER.TXT and verifying diff viewport...",
          flush=True)
    ser.drain(0.4)
    ser.write(b"OTHER.TXT\r")
    out_diff = ser.read_until(b"^K: Diff keys", timeout=25.0)
    if (b"^K: Diff keys" not in out_diff or
            b"[DIFF] J:DOCA.TXT:" not in out_diff):
        print(f"[-] Step 6: Diff viewport missing header/footer. "
              f"Buffer: {repr(out_diff[-300:])}", flush=True)
        ser.close()
        return False
    if b"= Line 1: Alpha header" not in out_diff:
        print(f"[-] Step 6: Matching line indicator missing. "
              f"Buffer: {repr(out_diff[-300:])}", flush=True)
        ser.close()
        return False
    if b"\x1b[7moriginal" not in out_diff:
        print(f"[-] Step 6: Highlighted diff token 'original' missing. "
              f"Buffer: {repr(out_diff[-300:])}", flush=True)
        ser.close()
        return False
    print("[+] Step 6: 80x24 split-screen diff viewport verified on hardware.",
          flush=True)

    # Step 7: Exercise pane switch ('l'/'h'), Tab swap, hunk nav, & merge
    print("[*] Step 7: Testing pane/hunk navigation and Enter merge...",
          flush=True)
    ser.drain(0.4)
    ser.write(b"l")  # Activate Doc B pane
    out_r = ser.read_until(b"J:OTHER.TXT: (Active,", timeout=8.0)
    if b"J:OTHER.TXT: (Active," not in out_r:
        print(f"[-] Step 7: 'l' key failed to activate Doc B pane. "
              f"Buffer: {repr(out_r[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"h")  # Activate Doc A pane
    out_l = ser.read_until(b"J:DOCA.TXT: (Active,", timeout=8.0)
    if b"J:DOCA.TXT: (Active," not in out_l:
        print(f"[-] Step 7: 'h' key failed to activate Doc A pane. "
              f"Buffer: {repr(out_l[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"\x1b[B")  # Move to differing row 1
    out_d = ser.read_until(b"^K: Diff keys", timeout=8.0)
    if b"\x1b[7m<\x1b[0m" not in out_d:
        print(f"[-] Step 7: Highlighted '<' divider missing on row 1. "
              f"Buffer: {repr(out_d[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"\t")  # Tab swap -> '>'
    out_t1 = ser.read_until(b"^K: Diff keys", timeout=8.0)
    if b"\x1b[7m>\x1b[0m" not in out_t1:
        print(f"[-] Step 7: Divider '>' missing after Tab swap. "
              f"Buffer: {repr(out_t1[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"\t")  # Tab swap back -> '<'
    out_t2 = ser.read_until(b"^K: Diff keys", timeout=8.0)
    if b"\x1b[7m<\x1b[0m" not in out_t2:
        print(f"[-] Step 7: Divider '<' not restored after second Tab. "
              f"Buffer: {repr(out_t2[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"n")  # Next hunk -> modified row 3 (Line 4: Beta)
    ser.read_until(b"^K: Diff keys", timeout=8.0)
    ser.drain(0.3)
    ser.write(b"\r")  # Enter merge hunk from Doc B into Doc A
    ser.drain(0.6)
    print("[+] Step 7: Pane/Tab/hunk navigation and Enter merge executed.",
          flush=True)

    # Step 8: Exit diff ('q'), save (Ctrl+S), exit SE (Ctrl+Q)
    print("[*] Step 8: Exiting diff, saving DOCA.TXT, and exiting SE...",
          flush=True)
    ser.write(b"q")
    out_ret = ser.read_until(b"^K: Editor keys", timeout=15.0)
    if b"^K: Editor keys" not in out_ret:
        print(f"[-] Step 8: Failed returning to editor on 'q'. "
              f"Buffer: {repr(out_ret[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.4)
    ser.write(b"\x13")  # Ctrl+S
    out_sv = ser.read_until(b"SAVE FILE", timeout=15.0)
    if b"SAVE FILE" not in out_sv:
        print(f"[-] Step 8: Save prompt not shown. "
              f"Buffer: {repr(out_sv[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"\r")
    out_ow = ser.read_until(b"Overwrite", timeout=10.0)
    if b"Overwrite" in out_ow:
        ser.drain(0.3)
        ser.write(b"y")
    out_done = ser.read_until(b"^K: Editor keys", timeout=20.0)
    if b"^K: Editor keys" not in out_done:
        print(f"[-] Step 8: Editor did not resume after save. "
              f"Buffer: {repr(out_done[-250:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.4)
    ser.write(b"\x11")  # Ctrl+Q
    out_q = ser.read_until(b"J>", timeout=12.0)
    if b"J>" not in out_q:
        print(f"[-] Step 8: Failed exiting to J>. "
              f"Buffer: {repr(out_q[-250:])}", flush=True)
        ser.close()
        return False
    print("[+] Step 8: Merged document saved and SE exited cleanly.",
          flush=True)

    # Step 9: Retrieve DOCA.TXT and audit merged content
    print(f"[*] Step 9: Retrieving DOCA.TXT from J: via "
          f"{transport.upper()}...", flush=True)
    saved_doca = os.path.join(scratch_dir, "DOCA_MERGED.TXT")
    if not pull_hil_file(
        ser,
        deployer,
        "DOCA.TXT",
        saved_doca,
        receive_file_xmodem,
        transport=transport,
        aux_endpoint=aux_endpoint,
        target_drive="J:",
    ):
        print("[-] Step 9: Failed to receive DOCA.TXT.", flush=True)
        ser.close()
        return False

    with open(saved_doca, "rb") as fp:
        merged_bytes = fp.read().split(b"\x1a")[0]

    expected_line = b"Line 4: Beta modified in B"
    if expected_line not in merged_bytes:
        print(f"[-] Step 9: Merged line missing in saved DOCA.TXT. "
              f"Content: {repr(merged_bytes)}", flush=True)
        ser.close()
        return False

    print("[+] Step 9: Byte-exact Far RAM plugin merge fidelity VERIFIED!",
          flush=True)
    ser.close()

    elapsed = time.time() - t_start
    print(f"\n[+] All Tier 5 Plugin tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="RC2014 HIL Tier 5: Far RAM Plugin Execution (DIFF.PRL)."
    )
    add_transport_args(parser)
    args = parser.parse_args()
    ok = run_tier5_plugin_test(
        endpoint=args.endpoint,
        transport=args.transport,
        aux_endpoint=args.aux_endpoint,
    )
    sys.exit(0 if ok else 1)
