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
import sys
import time

repo_root = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

from tests.hil.serial_driver import SerialDriver
from tests.hil.rc2014_controller import RC2014Controller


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
    out_ret = ser.read_until(b"^K: Editor keys", timeout=15.0)
    if b"^K: Editor keys" not in out_ret and b"Save" in out_ret:
        ser.write(b"n")
        out_ret = ser.read_until(b"^K: Editor keys", timeout=10.0)
    return b"^K: Editor keys" in out_ret


def run_tier6_monkey_test(
    endpoint: str = "tcp://172.19.0.1:7001",
    steps: int = 120,
    seed: int = 2014,
    plugin_interval: int = 40,
) -> bool:
    print("=" * 60, flush=True)
    print("   RC2014 HIL Tier 6: Physical Drunken Monkey Chaos Fuzz",
          flush=True)
    print(f"   Steps: {steps} | Seed: {seed} | Plugin Cycle: every "
          f"{plugin_interval} steps", flush=True)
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

    # Step 3: Launch SE.COM with DOCA.TXT
    print("[*] Step 3: Launching SE DOCA.TXT on physical RC2014...",
          flush=True)
    ser.drain(0.3)
    ser.write(b"SE DOCA.TXT\r")
    out_ed = ser.read_until(b"^K: Editor keys", timeout=30.0)
    if b"^K: Editor keys" not in out_ed:
        print(f"[-] Step 3: Failed to launch SE DOCA.TXT. "
              f"Buffer: {repr(out_ed[-250:])}", flush=True)
        ser.close()
        return False
    ser.drain(0.4)
    print("[+] Step 3: SE DOCA.TXT active and ready for chaos fuzzing.",
          flush=True)

    # Step 4: Execute chaos fuzz loop with periodic DIFF.PRL cycles
    print(f"[*] Step 4: Executing {steps} randomized hardware chaos steps...",
          flush=True)
    plugin_cycles = 0
    total_rx_bytes = 0
    try:
        for step_num in range(1, steps + 1):
            if plugin_interval > 0 and step_num % plugin_interval == 0:
                print(f"[*] Step 4 [{step_num}/{steps}]: Invoking DIFF.PRL "
                      f"Far RAM chaos cycle...", flush=True)
                ok_plug = exercise_diff_plugin_cycle(ser, rng)
                session_log.append({
                    "step": step_num,
                    "action": "PLUGIN_DIFF_CYCLE",
                    "ok": ok_plug,
                })
                if not ok_plug:
                    print(f"[-] Step 4: DIFF.PRL chaos cycle failed at step "
                          f"{step_num}.", flush=True)
                    ctrl.exit_running_se(timeout=4.0)
                    ser.close()
                    return False
                plugin_cycles += 1
                print(f"[+] Step 4 [{step_num}/{steps}]: DIFF.PRL cycle "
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
          f"DIFF.PRL cycles, {total_rx_bytes} B RX) with zero crashes.",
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
    args = parser.parse_args()

    ok = run_tier6_monkey_test(
        endpoint=args.endpoint,
        steps=args.steps,
        seed=args.seed,
        plugin_interval=args.plugin_interval,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
