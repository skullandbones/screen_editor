#!/usr/bin/env python3
"""SE_NEXT: N (new file), type text, use control keys; decode screens."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
import test_next_cpm_open_c_drive as t  # noqa: E402
import next_cpm_setup as ns  # noqa: E402

emu = t.Emu(t.MMC)


def show(label):
    rows = emu.screen().split("\n")
    body = [r for r in rows if r.strip("~ ")]
    print(f"--- {label}", flush=True)
    for r in body[:6] + body[-1:]:
        print("   |" + r, flush=True)


def keys(*codes):
    for i in range(0, len(codes), 8):
        chunk = codes[i:i + 8]
        ns.zrcp(emu.sock, "send-keys-ascii 250 " + " ".join(map(str, chunk)))
        time.sleep(0.9 * len(chunk) + 1.5)


try:
    ok, _ = emu.wait_for("A>", 120)
    print("A> prompt:", ok, flush=True)
    emu.type("SE_NEXT")
    time.sleep(8)
    keys(ord("N"))
    show("after N")
    keys(*[ord(c) for c in "Hello"])
    show("typed Hello")
    keys(1)
    show("Ctrl+A (home)")
    keys(6)
    show("Ctrl+F (end)")
    keys(13, *[ord(c) for c in "Two"])
    show("Enter + Two")
    keys(5)
    show("Ctrl+E (up)")
finally:
    emu.stop()
