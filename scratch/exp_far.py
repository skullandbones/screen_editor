#!/usr/bin/env python3
"""Replace SE_NEXT.COM on A:, start it, press N, type text; decode."""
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
    for r in rows[:8] + rows[-1:]:
        print("   |" + r, flush=True)


def keys(*codes):
    for i in range(0, len(codes), 8):
        chunk = codes[i:i + 8]
        ns.zrcp(emu.sock, "send-keys-ascii 250 " + " ".join(map(str, chunk)))
        time.sleep(0.9 * len(chunk) + 1.5)


try:
    ok, _ = emu.wait_for("A>", 120)
    emu.type("ERA SE_NEXT.COM")
    time.sleep(4)
    emu.type("IMPORT C:/SE_NEXT.COM A:")
    time.sleep(8)
    show("after import")
    emu.type("SE_NEXT")
    time.sleep(8)
    keys(ord("N"))
    show("after N")
    keys(*[ord(c) for c in "Hello"])
    show("typed Hello")
    keys(13, *[ord(c) for c in "Two"])
    show("Enter + Two")
finally:
    emu.stop()
