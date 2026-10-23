#!/usr/bin/env python3
"""Read TPA bytes at the editor entry/main loop in splash and edit mode."""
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


def dump(label):
    print(label, flush=True)
    print("  0000:", z("read-memory 0 8"), flush=True)
    print("  0100:", z("read-memory 256 8"), flush=True)
    print("  075B:", z("read-memory 1883 8"), flush=True)
    print("  8000:", z("read-memory 32768 8"), flush=True)
    print("  C000:", z("read-memory 49152 8"), flush=True)
    print("  pages:", z("get-memory-pages")[:200], flush=True)


try:
    ok, _ = emu.wait_for("A>", 120)
    dump("CP/M prompt")
    emu.type("SE_NEXT")
    time.sleep(8)
    dump("splash")
    ns.zrcp(emu.sock, "send-keys-ascii 250 78")
    time.sleep(4)
    dump("edit mode")
finally:
    emu.stop()
