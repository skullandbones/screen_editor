#!/usr/bin/env python3
"""Find the accepted ZRCP set-breakpoint condition syntax."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
import test_next_cpm_open_c_drive as t  # noqa: E402
import next_cpm_setup as ns  # noqa: E402

emu = t.Emu(t.MMC)
try:
    time.sleep(15)
    for c in ("help set-breakpoint", "enable-breakpoints",
              "set-breakpoint 1 PC=75BH", "set-breakpoint 1 PC=0x75B",
              "set-breakpoint 1 pc=1883", 'set-breakpoint 1 "PC=1883"',
              "set-breakpoint 1 PC=1883", "get-breakpoints"):
        print(f">>> {c}\n{ns.zrcp(emu.sock, c, 2.0)!r}", flush=True)
finally:
    emu.stop()
