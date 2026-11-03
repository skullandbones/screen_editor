#!/usr/bin/env python3
"""Drive SE_NEXT on the Next CP/M emulator and print decoded screens."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
import test_next_cpm_open_c_drive as t  # noqa: E402
import next_cpm_setup as ns  # noqa: E402


def show(emu, label):
    text = emu.screen()
    print(f"--- {label}", flush=True)
    for line in text.split("\n")[:8] + text.split("\n")[-2:]:
        print("   |" + line, flush=True)


def keys(emu, *codes):
    ns.zrcp(emu.sock, "send-keys-ascii 250 " + " ".join(map(str, codes)))
    time.sleep(0.9 * len(codes) + 2)


emu = t.Emu(t.MMC)
try:
    ok, text = emu.wait_for("A>", 120)
    print("A> prompt:", ok, flush=True)
    emu.type("SE_NEXT SAMPLE.TXT")
    time.sleep(8)
    show(emu, "opened")
    for label, code in (("Ctrl+X down", 24), ("Ctrl+T bottom", 20),
                        ("Ctrl+G top", 7), ("type 'k'", ord("k")),
                        ("type 'm'", ord("m"))):
        keys(emu, code)
        show(emu, label)
finally:
    emu.stop()
