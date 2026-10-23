#!/usr/bin/env python3
"""Launch ZEsarUX with ZRCP, dump help and a few state queries."""
import os
import socket
import subprocess
import time

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = os.path.join(root, "..", "..", "tools", "zesarux", "zesarux")
mmc = os.path.join(root, "disks", "tbblue.mmc")
port = 10042
p = subprocess.Popen(
    [emu, "--noconfigfile", "--machine", "TBBlue", "--enable-mmc",
     "--enable-divmmc", "--mmc-file", mmc, "--vo", "null", "--ao", "null",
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


try:
    s = None
    for _ in range(30):
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=1)
            break
        except OSError:
            time.sleep(0.5)
    print(rd(s)[-200:], flush=True)
    s.sendall(b"help\n")
    print(rd(s, 2.0), flush=True)
finally:
    p.kill()
