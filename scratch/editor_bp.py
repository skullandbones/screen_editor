#!/usr/bin/env python3
"""Breakpoints on SE_NEXT main loop key read and Ctrl+Q handler."""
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


def regs():
    return z("get-registers").split("\n")[0][:70]


try:
    ok, text = emu.wait_for("A>", 120)
    print("A> prompt:", ok, flush=True)
    print(z("enable-breakpoints"), flush=True)
    for idx, cond in ((1, "PC=75BH"), (2, "PC=9F2H"), (3, "PC=100H")):
        print(z(f"set-breakpoint {idx} {cond}"), flush=True)
    print(z("get-breakpoints")[:120], flush=True)
    emu.type("SE_NEXT SAMPLE.TXT")
    time.sleep(25)
    print(z("get-breakpoints")[:200], flush=True)
    print("after launch:", regs(), flush=True)
    print("mem@075B:", z("read-memory 1883 8"), flush=True)
finally:
    emu.stop()
