#!/usr/bin/env python3
"""Try different Enter / underscore key injections at the CP/M prompt."""
import os
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import bmp_console_ocr  # noqa: E402
import next_cpm_setup as ns  # noqa: E402

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = ns.find_emulator()
mmc = os.path.join(root, "scratch", "se_test.mmc")
port = 10060
p = subprocess.Popen(
    [emu, "--noconfigfile", "--machine", "TBBlue", "--enable-mmc",
     "--enable-divmmc", "--mmc-file", mmc,
     "--tbblue-autoconfigure-sd-already-asked", "--vo", "null",
     "--ao", "null", "--enable-remoteprotocol",
     "--remoteprotocol-port", str(port)],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def hold(s, code, t):
    ns.zrcp(s, f"send-keys-event {code} 1")
    time.sleep(t)
    ns.zrcp(s, f"send-keys-event {code} 0")
    time.sleep(0.3)


def show(s, label):
    shot = os.path.join(root, "scratch", "et.bmp")
    ns.zrcp(s, "save-screen " + shot, 3.0)
    time.sleep(2)
    rom = os.path.join(os.path.dirname(emu), "48.rom")
    rows = bmp_console_ocr.ocr_bmp(shot, rom)
    print(f"--- {label}", flush=True)
    for r, t in rows[3:]:
        print(f"  {r:2d}| {t}", flush=True)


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
    for ch in "dir":
        hold(s, ord(ch), 0.25)
    hold(s, 13, 0.8)
    time.sleep(4)
    show(s, "Enter=13 hold 0.8")
    for ch in "dir":
        hold(s, ord(ch), 0.25)
    hold(s, 10, 0.8)
    time.sleep(4)
    show(s, "Enter=10 hold 0.8")
    for ch in "dir":
        hold(s, ord(ch), 0.25)
    ns.zrcp(s, "send-keys-ascii 13")
    time.sleep(4)
    show(s, "send-keys-ascii 13")
    ns.zrcp(s, "send-keys-string _")
    time.sleep(2)
    show(s, "send-keys-string _")
    hold(s, 95, 0.5)
    time.sleep(2)
    show(s, "event 95 hold")
finally:
    p.kill()
