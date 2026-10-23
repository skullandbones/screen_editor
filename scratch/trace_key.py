#!/usr/bin/env python3
"""Single-step SE_NEXT after the first edit-mode key and print jumps."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
import test_next_cpm_open_c_drive as t  # noqa: E402
import next_cpm_setup as ns  # noqa: E402

emu = t.Emu(t.MMC)


def z(c, w=1.5):
    emu.sock.settimeout(0.2)
    try:
        while emu.sock.recv(65536):
            pass
    except OSError:
        pass
    return ns.zrcp(emu.sock, c, w).replace("command>", "").strip()


def regs():
    return z("get-registers", 1.0).split("\n")[0]


try:
    ok, _ = emu.wait_for("A>", 120)
    emu.type("SE_NEXT")
    time.sleep(8)
    ns.zrcp(emu.sock, "send-keys-ascii 250 78")
    time.sleep(4)
    z("enable-breakpoints")
    z("set-breakpoint 1 PC=75EH")
    print(z("get-breakpoints")[:60], flush=True)
    ns.zrcp(emu.sock, "send-keys-ascii 250 72")
    time.sleep(6)
    r = regs()
    print("at bp?:", r[:60], flush=True)
    if "PC=075e" in r.lower():
        z("set-breakpoint 1")
        prev = 0x75E
        out = []
        for i in range(4000):
            z("cpu-step", 0.5)
            r = regs()
            pc = int(r.split()[0].replace("PC=", ""), 16)
            if abs(pc - prev) > 4:
                out.append(f"{prev:04x}->{pc:04x}")
            prev = pc
            if pc < 0x100 or pc >= 0xF000:
                out.append(f"STOP pc={pc:04x} step {i}")
                break
        print(" ".join(out[-120:]), flush=True)
finally:
    emu.stop()
