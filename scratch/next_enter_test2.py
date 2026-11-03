#!/usr/bin/env python3
"""Test send-keys-ascii (time first) for Enter and underscore."""
import os
import subprocess
import sys
import time
import socket

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import bmp_console_ocr  # noqa: E402
import next_cpm_setup as ns  # noqa: E402

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = ns.find_emulator()
mmc = os.path.join(root, "scratch", "se_test.mmc")
port = 10062
p = subprocess.Popen(
    [emu, "--noconfigfile", "--machine", "TBBlue", "--enable-mmc",
     "--enable-divmmc", "--mmc-file", mmc,
     "--tbblue-autoconfigure-sd-already-asked", "--vo", "null",
     "--ao", "null", "--enable-remoteprotocol",
     "--remoteprotocol-port", str(port)],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def show(s, label):
    shot = os.path.join(root, "scratch", "et2.bmp")
    ns.zrcp(s, "save-screen " + shot, 3.0)
    time.sleep(2)
    rom = os.path.join(os.path.dirname(emu), "48.rom")
    print(f"--- {label}", flush=True)
    for r, t in bmp_console_ocr.ocr_bmp(shot, rom)[3:]:
        print(f"  {r:2d}| {t}", flush=True)


def ascii_line(s, text):
    codes = " ".join(str(ord(c)) for c in text) + " 13"
    ns.zrcp(s, f"send-keys-ascii 250 {codes}")
    time.sleep(0.5 * (len(text) + 3) + 3)


try:
    s = None
    for _ in range(40):
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=1)
            break
        except OSError:
            time.sleep(0.5)
    ns.zrcp(s, "")
    ns.zrcp(s, "hard-reset-cpu")
    time.sleep(60)
    ascii_line(s, "dir")
    show(s, "ascii dir")
    ascii_line(s, "import SE_NEXT.COM")
    time.sleep(10)
    show(s, "ascii import")
    ascii_line(s, "dir")
    show(s, "dir after import")
finally:
    p.kill()
