#!/usr/bin/env python3
"""Boot a prepared Next MMC and dump tilemap registers/zones via ZRCP."""
import os
import socket
import subprocess
import sys
import time

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = os.path.join(root, "..", "..", "tools", "zesarux", "zesarux")
mmc = sys.argv[1] if len(sys.argv) > 1 else "scratch/clean.mmc"
wait = int(sys.argv[2]) if len(sys.argv) > 2 else 60
port = 10051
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
        while not data.endswith(b"command> "):
            c = s.recv(65536)
            if not c:
                break
            data += c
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
    time.sleep(wait)
    for r in (0x6B, 0x6C, 0x6E, 0x6F, 0x69, 0x15, 0x12, 0x13, 0x50, 0x51):
        print(f"reg {r:02x}:", cmd(s, f"tbblue-get-register {r}").strip())
    print(cmd(s, "get-memory-zones", 3.0))
    print(cmd(s, "get-memory-pages", 3.0))
    print(cmd(s, "get-current-memory-zone"))
finally:
    p.kill()
