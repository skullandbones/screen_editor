#!/usr/bin/env python3
"""Show raw ZRCP read-memory / hexdump replies after a short boot."""
import os
import socket
import subprocess
import time

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = os.path.join(root, "..", "..", "tools", "zesarux", "zesarux")
port = 10053
p = subprocess.Popen(
    [emu, "--noconfigfile", "--machine", "TBBlue", "--enable-mmc",
     "--enable-divmmc", "--mmc-file", "scratch/clean.mmc",
     "--tbblue-autoconfigure-sd-already-asked", "--vo", "null",
     "--ao", "null", "--enable-remoteprotocol",
     "--remoteprotocol-port", str(port)],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def rd(s, t=1.0):
    s.settimeout(t)
    data = b""
    try:
        while not data.endswith(b"command> "):
            c = s.recv(1 << 20)
            if not c:
                break
            data += c
    except Exception:
        pass
    return data.decode("latin1", "replace")


def cmd(s, c, t=2.0):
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
    time.sleep(10)
    for c in ("read-memory 16384 16", "set-memory-zone 0",
              "read-memory 114688 16", "hexdump 114688 32",
              "get-current-memory-zone"):
        print(f">>> {c}\n{cmd(s, c)!r}", flush=True)
finally:
    p.kill()
