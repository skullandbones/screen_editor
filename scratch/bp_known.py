#!/usr/bin/env python3
"""Verify ZRCP breakpoints fire on a known-hit address (BIOS idle)."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
import test_next_cpm_open_c_drive as t  # noqa: E402
import next_cpm_setup as ns  # noqa: E402

emu = t.Emu(t.MMC)


def z(c, w=1.5):
    emu.sock.settimeout(0.3)
    try:
        while emu.sock.recv(65536):
            pass
    except OSError:
        pass
    return ns.zrcp(emu.sock, c, w).replace("command>", "").strip()


try:
    ok, _ = emu.wait_for("A>", 120)
    print("A> prompt:", ok, flush=True)
    for i in range(4):
        print("regs:", z("get-registers").split("\n")[0][:30], flush=True)
        time.sleep(0.3)
    z("enable-breakpoints")
    z("set-breakpoint 1 PC=7C87H")
    z("set-breakpoint 2 PC=7C80H")
    z("set-breakpoint 3 PC=7C6AH")
    time.sleep(3)
    for i in range(3):
        print("regs after bp:", z("get-registers").split("\n")[0][:30],
              flush=True)
        time.sleep(0.5)
    print(z("get-breakpoints")[:100], flush=True)
finally:
    emu.stop()
