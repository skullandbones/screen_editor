#!/usr/bin/env python3
"""
tests/hil/test_tier6_monkey.py - Real Hardware Drunken Monkey Chaos Fuzzing

Executes deterministic, seeded chaos fuzzing against SE.COM and DIFF.PRL on
physical RC2014 CP/M hardware over the RTR/CTS UART bridge:
  - Dispatches randomized typing, navigation, editing, block, and control keys.
  - Periodically invokes DIFF.PRL in physical Far RAM (Bank 89h) via Ctrl+P,
    exercises diff pane/line navigation, and exits cleanly back to the editor.
  - Continuously audits the terminal stream for crash signatures (BDOS ERR,
    unexpected reboot/RomWBW banner, or unprompted drop to CP/M prompt).
  - Verifies live responsiveness via status-bar/cursor feedback and confirms
    clean exit back to the Drive J: CP/M prompt.
"""

import argparse
import json
import os
import random
import re
import sys
import tempfile
import time

repo_root = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

from tests.hil.serial_driver import SerialDriver
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.xmodem_transfer import XModemDeployer


CRASH_SIGNATURES = [
    b"BDOS ERR",
    b"Bdos Err",
    b"Boot [",
    b"RomWBW",
    b"HBIOS",
    b"Exiting SE.COM",
]


def check_crash_signatures(chunk: bytes) -> bytes:
    """Returns matched crash signature bytes if present, else empty bytes."""
    for sig in CRASH_SIGNATURES:
        if sig in chunk:
            return sig
    return b""


def choose_monkey_action(rng: random.Random):
    """Selects a weighted random editor action (label, bytes, delay)."""
    roll = rng.random()
    if roll < 0.35:
        ch = rng.choice(
            "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
            "0123456789 .,;:!?"
        )
        return (f"TYPE({ch!r})", ch.encode("ascii"), 0.08)
    if roll < 0.55:
        arrows = [
            ("UP", b"\x1b[A"),
            ("DOWN", b"\x1b[B"),
            ("RIGHT", b"\x1b[C"),
            ("LEFT", b"\x1b[D"),
        ]
        name, seq = rng.choice(arrows)
        return (name, seq, 0.12)
    if roll < 0.72:
        edits = [
            ("ENTER", b"\r"),
            ("BACKSPACE", b"\x7f"),
            ("TAB", b"\t"),
            ("CTRL_D", b"\x04"),
        ]
        name, seq = rng.choice(edits)
        return (name, seq, 0.15)
    if roll < 0.88:
        navs = [
            ("CTRL_G_BOT", b"\x07"),
            ("CTRL_T_TOP", b"\x14"),
            ("CTRL_U_PGUP", b"\x15"),
            ("CTRL_V_PGDN", b"\x16"),
        ]
        name, seq = rng.choice(navs)
        return (name, seq, 0.25)
    # Block / line editing & home/end navigation
    misc = [
        ("CTRL_B_BLK", b"\x02"),
        ("CTRL_Y_DELLINE", b"\x19"),
        ("CTRL_A_HOME", b"\x01"),
        ("CTRL_E_END", b"\x05"),
    ]
    name, seq = rng.choice(misc)
    return (name, seq, 0.20)


def _wait_editor_status(ser: SerialDriver, timeout: float = 15.0) -> tuple:
    """Wait for SE.COM editor status bar (normal or active block mode)."""
    markers = (b"^K: Editor keys", b"| Sel: ", b"^K: Block menu")
    deadline = time.time() + timeout
    buf = b""
    while time.time() < deadline:
        chunk = ser.read_all()
        if chunk:
            buf += chunk
            if any(m in buf for m in markers):
                return buf, True
        time.sleep(0.05)
    ok = any(m in buf for m in markers)
    return buf, ok


def exercise_diff_plugin_cycle(ser: SerialDriver, rng: random.Random) -> bool:
    """Invokes DIFF.PRL via Ctrl+P, fuzzes navigation, and returns to editor."""
    ser.drain(0.35)
    ser.write(b"\x10")  # Ctrl+P
    out_ctx = ser.read_until(b"DIFF", timeout=12.0)
    if b"DIFF" not in out_ctx:
        print(f"[-] [DIFF-Cycle] Ctrl+P menu missing DIFF. "
              f"Buffer: {repr(out_ctx[-200:])}", flush=True)
        ser.write(b"\x1b")
        ser.drain(0.3)
        return False

    ser.drain(0.25)
    ser.write(b"0\r")
    out_cmp = ser.read_until(b"Enter filename to compare:", timeout=15.0)
    if b"COMPARE FILE" not in out_cmp:
        print(f"[-] [DIFF-Cycle] Compare File screen missing. "
              f"Buffer: {repr(out_cmp[-200:])}", flush=True)
        ser.write(b"\x1b")
        ser.drain(0.3)
        return False

    ser.drain(0.25)
    ser.write(b"OTHER.TXT\r")  # Submit OTHER.TXT after J0: prefix
    out_diff = ser.read_until(b"^K: Diff keys", timeout=20.0)
    if b"^K: Diff keys" not in out_diff:
        print(f"[-] [DIFF-Cycle] Diff viewport missing. "
              f"Buffer: {repr(out_diff[-200:])}", flush=True)
        ser.write(b"\x1b")
        ser.drain(0.3)
        return False

    # Perform 6 randomized actions inside DIFF.PRL viewport (Doc A active)
    diff_keys = [b"\x1b[A", b"\x1b[B", b"\x1b[C", b"\x1b[D", b"n", b"p", b"c"]
    for _ in range(6):
        key = rng.choice(diff_keys)
        ser.write(key)
        time.sleep(0.20)
        chunk = ser.read_all()
        sig = check_crash_signatures(chunk)
        if sig:
            raise RuntimeError(f"Crash signature {sig!r} inside DIFF.PRL")

    ser.drain(0.3)
    ser.write(b"q")
    out_ret, ok = _wait_editor_status(ser, timeout=15.0)
    if not ok and b"Save" in out_ret:
        ser.write(b"n")
        out_ret, ok = _wait_editor_status(ser, timeout=10.0)
    if not ok:
        print(f"[-] [DIFF-Cycle] Editor status missing on exit. "
              f"Buffer: {repr(out_ret[-250:])}", flush=True)
    return ok


def _find_plugin_slot(menu_bytes: bytes, name: bytes) -> bytes:
    """Locate 0..9 slot digit for a named plugin in Ctrl+P menu output."""
    text = menu_bytes.decode("latin1", errors="ignore")
    pat = r"[\[\(]?0?([0-9])[\]\)\.]?\s+" + name.decode("ascii")
    m = re.search(pat, text, re.IGNORECASE)
    if m:
        return m.group(1).encode("ascii")
    return b"0"


def deploy_monkey_fixtures(ser: SerialDriver) -> bool:
    """Stages PLUGIN.CFG (DIFF + Z80ASM), DOCA.TXT, and OTHER.TXT to J:."""
    deployer = XModemDeployer(ser, target_drive="J:", xm_drive="A:")
    cfg_raw = (
        b"SLOT0=DIFF.PRL,DYNAMIC\r\n"
        b"SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
        b"SLOT2=\r\nSLOT3=\r\nSLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
    )
    cfg_raw += b"\x1a" * (256 - len(cfg_raw))
    doca_raw = (
        b"Line 1: Alpha header\r\n"
        b"Line 2: Only in Doc A\r\n"
        b"Line 3: Common line\r\n"
        b"Line 4: Beta original\r\n"
        b"Line 5: Delta shared\r\n"
        b"Line 6: Epilogue text\r\n"
    )
    other_raw = (
        b"Line 1: Alpha header\r\n"
        b"Line 3: Common line\r\n"
        b"Line 4: Beta modified in B\r\n"
        b"Line 5: Delta shared\r\n"
        b"Line 6: Epilogue text\r\n"
    )
    with tempfile.TemporaryDirectory(prefix="hil_monkey_cfg_") as tmp:
        specs = [
            ("PLUGIN.CFG", cfg_raw),
            ("DOCA.TXT", doca_raw),
            ("OTHER.TXT", other_raw),
        ]
        for fname, data in specs:
            fpath = os.path.join(tmp, fname)
            with open(fpath, "wb") as fp:
                fp.write(data)
            if not deployer.send_file(fpath, erase=True):
                return False
    return True


def exercise_z80asm_plugin_cycle(
    ser: SerialDriver, rng: random.Random
) -> bool:
    """Invokes Z80ASM.PRL via Ctrl+P, fuzzes Report/Error modals, returns."""
    ser.drain(0.35)
    ser.write(b"\x10")  # Ctrl+P
    out_ctx = ser.read_until(b"Z80ASM", timeout=12.0)
    if b"Z80ASM" not in out_ctx:
        print(f"[-] [Z80ASM-Cycle] Ctrl+P menu missing Z80ASM. "
              f"Buffer: {repr(out_ctx[-200:])}", flush=True)
        ser.write(b"\x1b")
        ser.drain(0.3)
        return False

    slot_key = _find_plugin_slot(out_ctx, b"Z80ASM")
    ser.drain(0.25)
    ser.write(slot_key + b"\r")

    # Wait for either Z80 ASSEMBLER REPORT or Z80 ASSEMBLER - N ERROR(S)
    deadline = time.time() + 25.0
    out_asm = b""
    while time.time() < deadline:
        chunk = ser.read_all()
        if chunk:
            out_asm += chunk
            sig = check_crash_signatures(chunk)
            if sig:
                raise RuntimeError(
                    f"Crash signature {sig!r} inside Z80ASM.PRL"
                )
            if (b"Z80 ASSEMBLER REPORT" in out_asm or
                    b"ERROR(S)" in out_asm):
                break
        time.sleep(0.1)

    if b"Z80 ASSEMBLER REPORT" in out_asm:
        # Optionally exercise .SYM export on physical Drive J:
        if rng.random() < 0.5:
            ser.drain(0.2)
            ser.write(b"s")
            out_sym = ser.read_until(b"Wrote .SYM file", timeout=10.0)
            sig = check_crash_signatures(out_sym)
            if sig:
                raise RuntimeError(f"Crash signature {sig!r} on .SYM export")
        ser.drain(0.25)
        ser.write(rng.choice([b"\r", b"\x1b"]))
    elif b"ERROR(S)" in out_asm:
        # Fuzz Up/Down scrolling in Error Modal, then Enter (jump) or ESC
        err_keys = [b"\x1b[A", b"\x1b[B"]
        for _ in range(4):
            ser.write(rng.choice(err_keys))
            time.sleep(0.20)
            chunk = ser.read_all()
            sig = check_crash_signatures(chunk)
            if sig:
                raise RuntimeError(
                    f"Crash signature {sig!r} in Z80ASM error modal"
                )
        ser.drain(0.25)
        ser.write(rng.choice([b"\r", b"\x1b"]))
    else:
        print(f"[-] [Z80ASM-Cycle] Assembler modal missing. "
              f"Buffer: {repr(out_asm[-250:])}", flush=True)
        ser.write(b"\x1b")
        ser.drain(0.3)
        return False

    out_ret, ok = _wait_editor_status(ser, timeout=15.0)
    if not ok:
        print(f"[-] [Z80ASM-Cycle] Editor status missing on exit. "
              f"Buffer: {repr(out_ret[-250:])}", flush=True)
    return ok


def run_tier6_monkey_test(
    endpoint: str = "tcp://172.19.0.1:7001",
    steps: int = 120,
    seed: int = 2014,
    plugin_interval: int = 40,
    plugin_mode: str = "all",
    target_file: str = "DOCA.TXT",
) -> bool:
    print("=" * 60, flush=True)
    print("   RC2014 HIL Tier 6: Physical Drunken Monkey Chaos Fuzz",
          flush=True)
    print(f"   Steps: {steps} | Seed: {seed} | Plugin: {plugin_mode} "
          f"(every {plugin_interval} steps)", flush=True)
    print("=" * 60, flush=True)

    t_start = time.time()
    rng = random.Random(seed)
    session_log = []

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

    # Step 2: Synchronize CP/M prompt at Drive J:
    print("[*] Step 2: Synchronizing CP/M prompt at Drive J:...", flush=True)
    if not ctrl.ping_prompt(max_retries=2, timeout=3.0):
        ctrl.exit_running_se(timeout=4.0)
        ser.write(b"\r\nJ:\r\n")
        if not ctrl.ping_prompt(max_retries=2, timeout=3.0):
            print("[*] Soft recovery failed; triggering PDU cold boot...",
                  flush=True)
            if not ctrl.cold_boot(timeout=30.0):
                print("[-] Step 2: Cold boot failed to acquire J> prompt.",
                      flush=True)
                ser.close()
                return False
    print("[+] Step 2: Synchronized at Drive J: prompt (J>).", flush=True)

    # Ensure PLUGIN.CFG (DIFF + Z80ASM) and compare fixtures exist on J:
    print("[*] Step 2b: Staging PLUGIN.CFG, DOCA.TXT, and OTHER.TXT to J:...",
          flush=True)
    if not deploy_monkey_fixtures(ser):
        print("[-] Step 2b: Failed staging monkey fixtures to Drive J:.",
              flush=True)
        ser.close()
        return False
    print("[+] Step 2b: Monkey fixtures staged to Drive J:.", flush=True)

    # Step 3: Launch SE.COM with target file
    print(f"[*] Step 3: Launching SE {target_file} on physical RC2014...",
          flush=True)
    ser.drain(0.3)
    ser.write(f"SE {target_file}\r".encode("ascii"))
    out_ed = ser.read_until(b"^K: Editor keys", timeout=30.0)
    if b"^K: Editor keys" not in out_ed:
        print(f"[-] Step 3: Failed to launch SE {target_file}. "
              f"Buffer: {repr(out_ed[-250:])}", flush=True)
        ser.close()
        return False
    ser.drain(0.4)
    print(f"[+] Step 3: SE {target_file} active and ready for chaos fuzzing.",
          flush=True)

    # Step 4: Execute chaos fuzz loop with periodic plugin cycles
    print(f"[*] Step 4: Executing {steps} randomized hardware chaos steps...",
          flush=True)
    plugin_cycles = 0
    total_rx_bytes = 0
    try:
        for step_num in range(1, steps + 1):
            if plugin_interval > 0 and step_num % plugin_interval == 0:
                if plugin_mode == "z80asm":
                    use_z80asm = True
                elif plugin_mode == "diff":
                    use_z80asm = False
                else:
                    use_z80asm = (plugin_cycles % 2 == 1)

                pname = "Z80ASM.PRL" if use_z80asm else "DIFF.PRL"
                print(f"[*] Step 4 [{step_num}/{steps}]: Invoking {pname} "
                      f"Far RAM chaos cycle...", flush=True)
                if use_z80asm:
                    ok_plug = exercise_z80asm_plugin_cycle(ser, rng)
                else:
                    ok_plug = exercise_diff_plugin_cycle(ser, rng)
                session_log.append({
                    "step": step_num,
                    "action": f"PLUGIN_{pname}_CYCLE",
                    "ok": ok_plug,
                })
                if not ok_plug:
                    print(f"[-] Step 4: {pname} chaos cycle failed at step "
                          f"{step_num}.", flush=True)
                    ctrl.exit_running_se(timeout=4.0)
                    ser.close()
                    return False
                plugin_cycles += 1
                print(f"[+] Step 4 [{step_num}/{steps}]: {pname} cycle "
                      f"#{plugin_cycles} completed cleanly.", flush=True)
                continue

            label, payload, delay = choose_monkey_action(rng)
            ser.write(payload)
            time.sleep(delay)
            chunk = ser.read_all()
            total_rx_bytes += len(chunk)
            session_log.append({
                "step": step_num,
                "action": label,
                "rx_bytes": len(chunk),
            })

            sig = check_crash_signatures(chunk)
            if sig:
                print(f"[-] Step 4: Crash signature {sig!r} detected at step "
                      f"{step_num} ({label}). Buffer: {repr(chunk[-250:])}",
                      flush=True)
                ser.close()
                return False

            if step_num % 30 == 0:
                print(f"[*] Step 4 progress: {step_num}/{steps} actions "
                      f"(RX: {total_rx_bytes} B, plugins: {plugin_cycles})...",
                      flush=True)
    except Exception as exc:
        print(f"[-] Step 4: Exception during chaos run: {exc}", flush=True)
        ser.close()
        return False

    print(f"[+] Step 4: Completed {steps} chaos steps ({plugin_cycles} "
          f"plugin cycles, {total_rx_bytes} B RX) with zero crashes.",
          flush=True)

    # Step 5: Verify editor liveness via Ctrl+T (Jump to Top)
    print("[*] Step 5: Verifying physical editor liveness (Ctrl+T)...",
          flush=True)
    ser.drain(0.35)
    ser.write(b"\x14")  # Ctrl+T
    out_live = ser.read_until(b"Line    1/", timeout=10.0)
    if b"Line    1/" not in out_live:
        print(f"[-] Step 5: Editor unresponsive to Ctrl+T after fuzzing. "
              f"Buffer: {repr(out_live[-250:])}", flush=True)
        ctrl.exit_running_se(timeout=4.0)
        ser.close()
        return False
    print("[+] Step 5: Editor liveness verified (status bar Line 1/...).",
          flush=True)

    # Step 6: Clean exit discarding fuzzed modifications and confirm J>
    print("[*] Step 6: Exiting SE.COM (discarding edits) to CP/M J>...",
          flush=True)
    ctrl.exit_running_se(timeout=5.0)
    if not ctrl.ping_prompt(max_retries=3, timeout=4.0):
        print("[-] Step 6: Failed to confirm J> prompt after monkey exit.",
              flush=True)
        ser.close()
        return False
    print("[+] Step 6: Clean exit to Drive J: prompt (J>) confirmed.",
          flush=True)

    ser.close()

    # Save replay log
    scratch_dir = os.path.join(repo_root, "scratch")
    os.makedirs(scratch_dir, exist_ok=True)
    log_path = os.path.join(scratch_dir, "hil_monkey_session.json")
    with open(log_path, "w", encoding="utf-8") as fp:
        json.dump({
            "seed": seed,
            "steps": steps,
            "plugin_cycles": plugin_cycles,
            "total_rx_bytes": total_rx_bytes,
            "actions": session_log,
        }, fp, indent=2)

    elapsed = time.time() - t_start
    print(f"\n[+] All Tier 6 Hardware Monkey tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL Tier 6 Drunken Monkey Chaos Fuzzing"
    )
    parser.add_argument("--endpoint", default="tcp://172.19.0.1:7001")
    parser.add_argument("--steps", type=int, default=120)
    parser.add_argument("--seed", type=int, default=2014)
    parser.add_argument("--plugin-interval", type=int, default=40)
    parser.add_argument(
        "--plugin", choices=["all", "diff", "z80asm"], default="all",
        help="Plugin(s) to fuzz during chaos cycles (default: all)"
    )
    parser.add_argument(
        "--file", dest="target_file", default=None,
        help="Document to open in SE.COM (default: HILASM.ASM for z80asm, "
             "else DOCA.TXT)"
    )
    args = parser.parse_args()

    t_file = args.target_file
    if t_file is None:
        t_file = "HILASM.ASM" if args.plugin == "z80asm" else "DOCA.TXT"

    ok = run_tier6_monkey_test(
        endpoint=args.endpoint,
        steps=args.steps,
        seed=args.seed,
        plugin_interval=args.plugin_interval,
        plugin_mode=args.plugin,
        target_file=t_file,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
