#!/usr/bin/env python3
"""Find why SE_NEXT quits at the first key in edit mode (breakpoints)."""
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
    return z("get-registers").split("\n")[0][:75]


try:
    ok, _ = emu.wait_for("A>", 120)
    print("A> prompt:", ok, flush=True)
    emu.type("SE_NEXT")
    time.sleep(8)
    ns.zrcp(emu.sock, "send-keys-ascii 250 78")  # N: new file
    time.sleep(4)
    print("edit mode regs:", regs(), flush=True)
    z("enable-breakpoints")
    for idx, cond in ((1, "PC=9F2H"), (2, "PC=0")):
        z(f"set-breakpoint {idx} {cond}")
    print(z("get-breakpoints")[:90], flush=True)
    ns.zrcp(emu.sock, "send-keys-ascii 250 72")  # H
    time.sleep(6)
    r = regs()
    print("after H:", r, flush=True)
    sp = int(r.split("SP=")[1].split()[0], 16)
    print("stack:", z(f"read-memory {sp} 24"), flush=True)
    print("mem@0000:", z("read-memory 0 8"), flush=True)
finally:
    emu.stop()
