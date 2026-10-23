#!/usr/bin/env python3
"""Drive SE_NEXT edit mode with real Spectrum matrix key combinations."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import test_next_cpm_open_c_drive as t  # noqa: E402
import next_cpm_setup as ns  # noqa: E402
import next_keymatrix as km  # noqa: E402

emu = t.Emu(t.MMC)


def show(label):
    rows = [r for r in emu.screen().split("\n") if r.strip("~ ")]
    print(f"--- {label}", flush=True)
    for r in rows[:5] + rows[-1:]:
        print("   |" + r, flush=True)


def press(name):
    km.press(ns.zrcp, emu.sock, name)


try:
    ok, _ = emu.wait_for("A>", 120)
    emu.type("SE_NEXT")
    time.sleep(8)
    press("n")
    time.sleep(2)
    show("after n (new file)")
    km.type_text(ns.zrcp, emu.sock, "hello")
    time.sleep(2)
    show("typed hello")
    press("ENTER")
    km.type_text(ns.zrcp, emu.sock, "two")
    time.sleep(2)
    show("Enter + two")
    press("UP")
    time.sleep(2)
    show("UP (CS+7)")
    press("LEFT")
    time.sleep(2)
    show("LEFT (CS+5)")
    press("^A")
    time.sleep(2)
    show("^A (EXTEND+A, home)")
finally:
    emu.stop()
