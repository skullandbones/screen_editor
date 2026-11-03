#!/usr/bin/env python3
"""Sample the PC in splash and edit mode to see where SE_NEXT executes."""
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


def samples(label, n=14):
    pcs = []
    for _ in range(n):
        r = z("get-registers").split("\n")[0]
        pcs.append(r.split()[0].replace("PC=", ""))
        time.sleep(0.13)
    print(f"{label}: {' '.join(pcs)}", flush=True)


try:
    ok, _ = emu.wait_for("A>", 120)
    samples("CP/M prompt")
    emu.type("SE_NEXT")
    time.sleep(8)
    samples("splash")
    ns.zrcp(emu.sock, "send-keys-ascii 250 78")
    time.sleep(4)
    samples("edit mode")
finally:
    emu.stop()
