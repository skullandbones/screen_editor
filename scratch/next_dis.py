#!/usr/bin/env python3
"""Hard-reset TBBlue, wait, dump disassembly around PC via ZRCP."""
import os
import socket
import subprocess
import time

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = os.path.join(root, "..", "..", "tools", "zesarux", "zesarux")
mmc = os.path.join(root, "scratch", "clean.mmc")
port = 10044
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
    print(cmd(s, "get-registers"))
    print(cmd(s, "enter-cpu-step"))
    print(cmd(s, "get-registers"))
    print(cmd(s, "disassemble 54000 25", 3.0))
    print(cmd(s, "disassemble 54080 25", 3.0))
    for a in range(0xd2e0, 0xd360, 16):
        print(f"{a:04x}", cmd(s, f"read-memory {a} 16").strip())
    print(cmd(s, "get-machine"))
finally:
    p.kill()
