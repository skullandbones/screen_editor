#!/usr/bin/env python3
"""SE_NEXT splash -> C (configure) -> number keys; decode each screen."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
import test_next_cpm_open_c_drive as t  # noqa: E402
import next_cpm_setup as ns  # noqa: E402

emu = t.Emu(t.MMC)


def show(label):
    rows = [r for r in emu.screen().split("\n") if r.strip("~ ")]
    print(f"--- {label}", flush=True)
    for r in rows:
        print("   |" + r, flush=True)


def key(code):
    ns.zrcp(emu.sock, f"send-keys-ascii 250 {code}")
    time.sleep(4)


try:
    ok, _ = emu.wait_for("A>", 120)
    emu.type("SE_NEXT")
    time.sleep(8)
    key(ord("C"))
    show("configure screen")
    for label, code in (("4", ord("4")), ("5", ord("5")), ("3", ord("3")),
                        ("3", ord("3")), ("4", ord("4")), ("ESC", 27)):
        key(code)
        time.sleep(2)
        show(f"after {label}")
finally:
    emu.stop()
