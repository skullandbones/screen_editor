#!/usr/bin/env python3
"""Hard-reset TBBlue, wait, send keys, print OCR and PC after each."""
import os
import socket
import subprocess
import sys
import time

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = os.path.join(root, "..", "..", "tools", "zesarux", "zesarux")
mmc = os.path.join(root, "scratch", "clean.mmc")
port = 10045
SHOT = os.path.join(root, "scratch", "shot.bmp")
SEQ = [0]
p = subprocess.Popen(
    [emu, "--noconfigfile", "--machine", "TBBlue", "--enable-mmc",
     "--enable-divmmc", "--mmc-file", mmc,
     "--tbblue-autoconfigure-sd-already-asked", "--vo", "null",
     "--ao", "null", "--enable-remoteprotocol",
     "--remoteprotocol-port", str(port)],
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


def show(s, label):
    regs = cmd(s, "get-registers").strip().split("\n")[0][:60]
    SEQ[0] += 1
    cmd(s, "save-screen " + SHOT.replace(".bmp", f"{SEQ[0]}.bmp"))
    ocr = [ln.rstrip() for ln in cmd(s, "get-ocr").split("\n")]
    ocr = [ln for ln in ocr if ln.strip() and "command>" not in ln]
    print(f"--- [{label}] {regs}", flush=True)
    print("\n".join(ocr), flush=True)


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
    time.sleep(40)
    show(s, "booted")
    for step in sys.argv[1:]:
        print(f"[*] keys: {step!r}", flush=True)
        if step.startswith("HOLD:"):
            k = step[5:]
            cmd(s, f"send-keys-event {k} 1")
            time.sleep(1.5)
            cmd(s, f"send-keys-event {k} 0")
        elif step == "SPACE":
            cmd(s, "send-keys-ascii 32")
        elif step == "ENTER":
            cmd(s, "send-keys-ascii 13")
        else:
            cmd(s, "send-keys-string " + step)
        time.sleep(8)
        show(s, step)
finally:
    p.kill()
