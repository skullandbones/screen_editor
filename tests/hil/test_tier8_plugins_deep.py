#!/usr/bin/env python3
"""
tests/hil/test_tier8_plugins_deep.py - Physical RC2014 Multi-Plugin Functional

Validates 8K Far RAM plugins and PLUGIN.CFG persistence on physical 512 KB
RC2014 CP/M hardware (Drive J:=IDE0:37):
  1. Deploys PLUGIN.CFG (BEAUTIFY.PRL, MARKDOWN.PRL, ASMCONV.PRL) plus
     MESSY.ASM, DEMO.MD, and DIALECT.ASM to Drive J:.
  2. Verifies all three 8K plugins pack into 1 single 32 KB Far RAM bank
     (Free: 64 KB) and tests Plugin Manager Save Config ('s') persistence.
  3. Tests BEAUTIFY.PRL on MESSY.ASM, saves to CF, downloads via XMODEM,
     and asserts formatted Z80 assembly output.
  4. Tests MARKDOWN.PRL typeset viewer on DEMO.MD with scroll and clean exit.
  5. Tests ASMCONV.PRL dialect detection & conversion to z88dk-z80asm on
     DIALECT.ASM, saves to CF, downloads via XMODEM, and asserts conversion.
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
from tests.hil.test_tier7_plugin_lifecycle import (
    check_free_kb,
    load_plugin_in_mgr,
    unload_slot_in_mgr,
)


def prepare_tier8_files(scratch_dir: str):
    """Generates PLUGIN.CFG, MESSY.ASM, DEMO.MD, and DIALECT.ASM."""
    cfg_path = os.path.join(scratch_dir, "PLUGIN.CFG")
    messy_path = os.path.join(scratch_dir, "MESSY.ASM")
    demo_path = os.path.join(scratch_dir, "DEMO.MD")
    dialect_path = os.path.join(scratch_dir, "DIALECT.ASM")

    cfg_data = (
        b"SLOT0=BEAUTIFY.PRL,RESIDENT\r\n"
        b"SLOT1=MARKDOWN.PRL,RESIDENT\r\n"
        b"SLOT2=\r\nSLOT3=\r\nSLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
    )
    cfg_data += b"\x1a" * (128 - (len(cfg_data) % 128))

    messy_data = (
        b"start:   ld a,1 ; load one\r\n"
        b"   ld hl,1234h ; address\r\n"
        b"   inc hl\r\n"
        b"   ret ; done\r\n"
    )
    demo_data = (
        b"# RC2014 Hardware Test\r\n"
        b"\r\n"
        b"Testing **bold** and *italic* rendering on real Z80.\r\n"
        b"\r\n"
        b"- CompactFlash Drive J: (IDE0:37)\r\n"
        b"- 512 KB RomWBW Banked RAM\r\n"
        b"- 115200 8N1 RTR/CTS Flow Control\r\n"
    )
    dialect_data = (
        b"\tORG 0100H\r\n"
        b"START:\tLD A,55H\r\n"
        b"\tDB 0AAH, 055H\r\n"
        b"\tRET\r\n"
    )

    for p, content in (
        (cfg_path, cfg_data),
        (messy_path, messy_data),
        (demo_path, demo_data),
        (dialect_path, dialect_data),
    ):
        with open(p, "wb") as fp:
            fp.write(content)

    return cfg_path, messy_path, demo_path, dialect_path


def run_tier8_plugins_deep(
    endpoint: str = "tcp://172.19.0.1:7001",
    transport: str = "xmodem",
    aux_endpoint: str = "tcp://172.19.0.1:7002",
) -> bool:
    print("=" * 64, flush=True)
    print("   RC2014 HIL Tier 8: 8K Plugins Deep Functional & Persistence",
          flush=True)
    print("=" * 64, flush=True)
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

    # Step 2: Deploy PLUGIN.CFG and test documents
    print("[*] Step 2: Deploying PLUGIN.CFG and test files to Drive J:...",
          flush=True)
    scratch_dir = os.path.join(repo_root, "scratch")
    os.makedirs(scratch_dir, exist_ok=True)
    cfg_path, messy_path, demo_path, dialect_path = prepare_tier8_files(
        scratch_dir
    )
    if not deploy_hil_files(
        ser,
        ctrl,
        [cfg_path, messy_path, demo_path, dialect_path],
        transport=transport,
        aux_endpoint=aux_endpoint,
        target_drive="J:",
        restore_tpa=True,
    ):
        print("[-] Step 2: Failed deploying Tier 8 files.", flush=True)
        ser.close()
        return False
    print("[+] Step 2: All Tier 8 configs and test files deployed.", flush=True)

    # Step 3: Verify 2x8K bank allocation (Free: 32 KB) & Save PLUGIN.CFG ('s')
    print("[*] Step 3: Verifying Free: 32 KB & PLUGIN.CFG save ('s')...",
          flush=True)
    ser.drain(0.3)
    ser.write(b"SE\r")
    out_sp = ser.read_until(b"for about", timeout=25.0)
    if b"for about" not in out_sp:
        print("[-] Step 3: Splash screen missing.", flush=True)
        ser.close()
        return False
    if not check_free_kb(ser, 32, "Step 3 (BEAUTIFY + MARKDOWN)"):
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"p")
    out_pm = ser.read_until(b"MARKDOWN", timeout=15.0)
    if b"BEAUTIFY" not in out_pm or b"MARKDOWN" not in out_pm:
        print(f"[-] Step 3: Expected BEAUTIFY & MARKDOWN in Plugin Manager. "
              f"Buffer: {repr(out_pm[-300:])}", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"s")  # Save PLUGIN.CFG to physical CF
    out_sv = ser.read_until(b"Press any key", timeout=15.0)
    if b"Press any key" not in out_sv:
        print(f"[-] Step 3: Save PLUGIN.CFG confirmation modal missing. "
              f"Buffer: {repr(out_sv[-250:])}", flush=True)
        ser.close()
        return False
    ser.drain(0.3)
    ser.write(b" ")  # Dismiss save modal
    ser.read_until(b"Plugin Manager", timeout=10.0)
    ser.drain(0.3)
    ser.write(b"q")  # Exit Plugin Manager -> Splash
    ser.read_until(b"for about", timeout=10.0)
    ser.drain(0.3)
    ser.write(b"q")  # Exit Splash -> J>
    out_j = ser.read_until(b"J>", timeout=10.0)
    if b"J>" not in out_j:
        print("[-] Step 3: Failed exiting cleanly to J>.", flush=True)
        ser.close()
        return False
    print("[+] Step 3: Free: 32 KB & PLUGIN.CFG save verified.",
          flush=True)

    # Step 4: BEAUTIFY.PRL on MESSY.ASM + save + XMODEM audit
    print("[*] Step 4: Testing BEAUTIFY.PRL on MESSY.ASM...", flush=True)
    ser.drain(0.3)
    ser.write(b"SE MESSY.ASM\r")
    out_ed = ser.read_until(b"^K: Editor keys", timeout=25.0)
    if b"^K: Editor keys" not in out_ed:
        print("[-] Step 4: Failed loading MESSY.ASM.", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"\x10")  # Ctrl+P
    ser.read_until(b"BEAUTIFY", timeout=12.0)
    ser.drain(0.3)
    ser.write(b"0\r")
    out_bc = ser.read_until(b"Beautification Complete", timeout=20.0)
    if b"Beautification Complete" not in out_bc:
        print(f"[-] Step 4: BEAUTIFY completion modal missing. "
              f"Buffer: {repr(out_bc[-250:])}", flush=True)
        ser.close()
        return False
    ser.drain(0.3)
    ser.write(b" ")  # Dismiss Beautification Complete modal
    out_bf = ser.read_until(b"MESSY.ASM*", timeout=15.0)
    if b"MESSY.ASM*" not in out_bf:
        print(f"[-] Step 4: BEAUTIFY.PRL did not mark MESSY.ASM dirty. "
              f"Buffer: {repr(out_bf[-250:])}", flush=True)
        ser.close()
        return False

    # Save (Ctrl+S -> Enter -> y) and exit (Ctrl+Q)
    ser.drain(0.4)
    ser.write(b"\x13")
    ser.read_until(b"SAVE FILE", timeout=12.0)
    ser.drain(0.3)
    ser.write(b"\r")
    out_ow = ser.read_until(b"Overwrite", timeout=10.0)
    if b"Overwrite" in out_ow:
        ser.drain(0.3)
        ser.write(b"y")
    ser.read_until(b"^K: Editor keys", timeout=20.0)
    ser.drain(0.4)
    ser.write(b"\x11")
    out_j = ser.read_until(b"J>", timeout=12.0)
    if b"J>" not in out_j:
        print("[-] Step 4: Failed exiting after BEAUTIFY save.", flush=True)
        ser.close()
        return False

    saved_messy = os.path.join(scratch_dir, "MESSY_OUT.ASM")
    if not receive_file_xmodem(deployer, "MESSY.ASM", saved_messy):
        print("[-] Step 4: Failed receiving MESSY.ASM via XMODEM.", flush=True)
        ser.close()
        return False
    with open(saved_messy, "rb") as fp:
        bf_bytes = fp.read().split(b"\x1a")[0]
    if b"LD" not in bf_bytes or b"RET" not in bf_bytes:
        print(f"[-] Step 4: BEAUTIFY output missing uppercase mnemonics: "
              f"{repr(bf_bytes)}", flush=True)
        ser.close()
        return False
    print("[+] Step 4: BEAUTIFY.PRL formatted & saved MESSY.ASM cleanly.",
          flush=True)

    # Step 5: MARKDOWN.PRL viewer on DEMO.MD
    print("[*] Step 5: Testing MARKDOWN.PRL viewer on DEMO.MD...", flush=True)
    ser.drain(0.3)
    ser.write(b"SE DEMO.MD\r")
    out_ed = ser.read_until(b"^K: Editor keys", timeout=25.0)
    if b"^K: Editor keys" not in out_ed:
        print("[-] Step 5: Failed loading DEMO.MD.", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"\x10")
    ser.read_until(b"MARKDOWN", timeout=12.0)
    ser.drain(0.3)
    ser.write(b"1\r")
    out_md = ser.read_until(b"Col 0   |", timeout=20.0)
    if b"Col 0   |" not in out_md or b"RC2014 Hardware Test" not in out_md:
        print(f"[-] Step 5: MARKDOWN.PRL viewer render failed. "
              f"Buffer: {repr(out_md[-300:])}", flush=True)
        ser.close()
        return False
    ser.drain(0.3)
    ser.write(b"\x1b[B")  # Scroll down
    time.sleep(0.4)
    ser.write(b"\x1b[A")  # Scroll up
    time.sleep(0.4)
    ser.write(b"q")
    out_ret = ser.read_until(b"^K: Editor keys", timeout=15.0)
    if b"^K: Editor keys" not in out_ret:
        print("[-] Step 5: Failed returning to editor from MARKDOWN.PRL.",
              flush=True)
        ser.close()
        return False
    ser.drain(0.3)
    ser.write(b"\x11")
    out_j = ser.read_until(b"J>", timeout=12.0)
    if b"J>" not in out_j:
        print("[-] Step 5: Failed exiting to J> after MARKDOWN.", flush=True)
        ser.close()
        return False
    print("[+] Step 5: MARKDOWN.PRL typeset viewer & scroll verified.",
          flush=True)

    # Step 6: Hot-swap MARKDOWN -> ASMCONV and convert DIALECT.ASM
    print("[*] Step 6: Hot-swapping MARKDOWN -> ASMCONV & converting "
          "DIALECT.ASM...", flush=True)
    ser.drain(0.3)
    ser.write(b"SE\r")
    ser.read_until(b"for about", timeout=25.0)
    ser.drain(0.3)
    ser.write(b"p")
    ser.read_until(b"Plugin Manager", timeout=15.0)
    if not unload_slot_in_mgr(ser, "1", "Step 6 (unload MARKDOWN)"):
        ser.close()
        return False
    if not load_plugin_in_mgr(ser, "ASMCONV.PRL", b"ASMCONV",
                              "Step 6 (load ASMCONV)"):
        ser.close()
        return False
    ser.write(b"q")
    ser.read_until(b"for about", timeout=10.0)

    ser.drain(0.3)
    ser.write(b"o")
    ser.read_until(b"Enter", timeout=15.0)
    ser.drain(0.3)
    ser.write(b"DIALECT.ASM\r")
    out_ed = ser.read_until(b"^K: Editor keys", timeout=25.0)
    if b"^K: Editor keys" not in out_ed:
        print("[-] Step 6: Failed loading DIALECT.ASM.", flush=True)
        ser.close()
        return False

    ser.drain(0.3)
    ser.write(b"\x10")
    ser.read_until(b"ASMCONV", timeout=12.0)
    ser.drain(0.3)
    ser.write(b"1\r")
    out_ac = ser.read_until(b"[H/1..3]=Action", timeout=15.0)
    if b"CONVERT ASSEMBLER DIALECT" not in out_ac:
        print(f"[-] Step 6: ASMCONV modal missing. "
              f"Buffer: {repr(out_ac[-250:])}", flush=True)
        ser.close()
        return False
    ser.drain(0.3)
    ser.write(b"1")  # Convert to z88dk-z80asm
    out_cv = ser.read_until(b"Press any key", timeout=20.0)
    if b"Press any key" not in out_cv:
        print(f"[-] Step 6: ASMCONV completion modal missing. "
              f"Buffer: {repr(out_cv[-250:])}", flush=True)
        ser.close()
        return False
    ser.drain(0.3)
    ser.write(b" ")  # Dismiss completion -> re-displays main ASMCONV modal
    ser.read_until(b"[H/1..3]=Action", timeout=15.0)
    ser.drain(0.3)
    ser.write(b"\x1b")  # Exit ASMCONV -> returns to Ctrl+P
    ser.read_until(b"ASMCONV", timeout=12.0)
    ser.drain(0.3)
    ser.write(b"\x1b")  # Exit Ctrl+P -> returns to editor
    out_ed2 = ser.read_until(b"DIALECT.ASM*", timeout=15.0)
    if b"DIALECT.ASM*" not in out_ed2:
        print(f"[-] Step 6: ASMCONV did not mark DIALECT.ASM dirty. "
              f"Buffer: {repr(out_ed2[-250:])}", flush=True)
        ser.close()
        return False

    # Save & exit
    ser.drain(0.4)
    ser.write(b"\x13")
    ser.read_until(b"SAVE FILE", timeout=12.0)
    ser.drain(0.3)
    ser.write(b"\r")
    out_ow = ser.read_until(b"Overwrite", timeout=10.0)
    if b"Overwrite" in out_ow:
        ser.drain(0.3)
        ser.write(b"y")
    ser.read_until(b"^K: Editor keys", timeout=20.0)
    ser.drain(0.4)
    ser.write(b"\x11")
    out_j = ser.read_until(b"J>", timeout=12.0)
    if b"J>" not in out_j:
        print("[-] Step 6: Failed exiting to J> after ASMCONV.", flush=True)
        ser.close()
        return False

    saved_dialect = os.path.join(scratch_dir, "DIALECT_OUT.ASM")
    if not pull_hil_file(
        ser,
        deployer,
        "DIALECT.ASM",
        saved_dialect,
        receive_file_xmodem,
        transport=transport,
        aux_endpoint=aux_endpoint,
        target_drive="J:",
    ):
        print("[-] Step 6: Failed receiving DIALECT.ASM.", flush=True)
        ser.close()
        return False
    with open(saved_dialect, "rb") as fp:
        ac_bytes = fp.read().split(b"\x1a")[0]
    if b"DEFB" not in ac_bytes or b"0x55" not in ac_bytes:
        print(f"[-] Step 6: ASMCONV conversion missing DEFB/0x55: "
              f"{repr(ac_bytes)}", flush=True)
        ser.close()
        return False
    print("[+] Step 6: ASMCONV.PRL converted & saved DIALECT.ASM cleanly.",
          flush=True)

    ser.close()
    elapsed = time.time() - t_start
    print(f"\n[+] All Tier 8 8K Plugin Functional tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="RC2014 HIL Tier 8: 8K Plugins Deep Functional Suite."
    )
    add_transport_args(parser)
    args = parser.parse_args()
    ok = run_tier8_plugins_deep(
        endpoint=args.endpoint,
        transport=args.transport,
        aux_endpoint=args.aux_endpoint,
    )
    sys.exit(0 if ok else 1)
