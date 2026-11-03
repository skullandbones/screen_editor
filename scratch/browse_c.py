#!/usr/bin/env python3
"""SE_NEXT splash -> O -> list C: via the open-file prompt; decode."""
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


def keys(*codes):
    for i in range(0, len(codes), 8):
        chunk = codes[i:i + 8]
        ns.zrcp(emu.sock, "send-keys-ascii 250 " + " ".join(map(str, chunk)))
        time.sleep(0.9 * len(chunk) + 1.5)


try:
    ok, _ = emu.wait_for("A>", 120)
    emu.type("SE_NEXT")
    time.sleep(8)
    keys(ord("O"))
    show("after O")
    for spec in ("*.TXT", "A:", "C1:", "1C:", "C:/", "C:*.*"):
        keys(*[ord(c) for c in spec], 13)
        time.sleep(5)
        show(f"after {spec!r} + Enter")
        keys(32)  # dismiss any dialog / reset
        time.sleep(2)
finally:
    emu.stop()
