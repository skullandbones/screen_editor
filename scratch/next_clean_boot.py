#!/usr/bin/env python3
"""Boot ZEsarUX TBBlue, poll OCR text, launch .cpm, report screens."""
import os
import socket
import subprocess
import sys
import time

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = os.path.join(root, "..", "..", "tools", "zesarux", "zesarux")
mmc = os.path.join(root, "scratch", "clean.mmc")
port = 10043
p = subprocess.Popen(
    [emu, "--noconfigfile", "--machine", "TBBlue", "--enable-mmc",
     "--enable-divmmc", "--mmc-file", mmc, "--tbblue-autoconfigure-sd-already-asked", "--vo", "null", "--emulatorspeed", "400", "--ao", "null",
     "--enable-remoteprotocol", "--remoteprotocol-port", str(port)],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def rd(s, t=1.0):
    s.settimeout(t)
    data = b""
    try:
        while True:
            c = s.recv(65536)
            if not c:
                break
            data += c
            if data.endswith(b"command> "):
                break
    except Exception:
        pass
    return data.decode("latin1", "replace")


def cmd(s, c, t=1.5):
    s.sendall((c + "\n").encode())
    return rd(s, t)


def shot(s, label):
    out = cmd(s, "get-registers") + cmd(s, "get-ocr")
    print(f"--- OCR [{label}] ---\n{out}", flush=True)


try:
    s = None
    for _ in range(30):
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=1)
            break
        except OSError:
            time.sleep(0.5)
    rd(s)
    cmd(s, "hard-reset-cpu")
    for wait in (30, 30, 30, 30):
        time.sleep(wait)
        shot(s, f"boot +{wait}s")
    for step in sys.argv[1:]:
        print(f"[*] send: {step!r}", flush=True)
        cmd(s, "send-keys-string " + step.replace("\\n", "\n"))
        time.sleep(12)
        shot(s, step)
finally:
    p.kill()
