#!/usr/bin/env python3
"""Measure emulated CPU speed vs wall clock and key injection timing."""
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


try:
    time.sleep(40)
    print("cpu-frequency :", z("get-cpu-frequency"), flush=True)
    print("turbo speed   :", z("get-cpu-turbo-speed"), flush=True)
    print("nextreg 0x07  :", z("tbblue-get-register 7"), flush=True)
    for run in range(3):
        z("reset-tstates-partial")
        w0 = time.time()
        time.sleep(5)
        ts = z("get-tstates-partial")
        w = time.time() - w0
        print(f"partial tstates after {w:.2f}s wall: {ts}", flush=True)
finally:
    emu.stop()
