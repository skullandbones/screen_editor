#!/usr/bin/env python3
"""Start SE_NEXT with no file, press A, decode and hash both screens."""
import hashlib
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
import test_next_cpm_open_c_drive as t  # noqa: E402
import next_cpm_setup as ns  # noqa: E402

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = t.Emu(t.MMC)


def snap(label, name):
    text = emu.screen()
    dst = os.path.join(root, "scratch", name)
    shutil.copy(emu.shot, dst)
    md5 = hashlib.md5(open(dst, "rb").read()).hexdigest()[:8]
    print(f"--- {label} (md5 {md5}, {dst})", flush=True)
    for line in text.split("\n"):
        print("   |" + line, flush=True)


try:
    ok, _ = emu.wait_for("A>", 120)
    print("A> prompt:", ok, flush=True)
    emu.type("SE_NEXT")
    time.sleep(8)
    snap("splash", "splash1.bmp")
    ns.zrcp(emu.sock, "send-keys-ascii 250 65")
    time.sleep(5)
    snap("after 'A'", "splash2.bmp")
    ns.zrcp(emu.sock, "send-keys-ascii 250 97")
    time.sleep(5)
    snap("after 'a'", "splash3.bmp")
finally:
    emu.stop()
