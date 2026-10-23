#!/usr/bin/env python3
"""Print ZRCP 'help <command>' text for the given commands."""
import os
import socket
import subprocess
import sys
import time

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = os.path.join(root, "..", "..", "tools", "zesarux", "zesarux")
port = 10061
p = subprocess.Popen(
    [emu, "--noconfigfile", "--machine", "TBBlue", "--vo", "null",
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


try:
    s = None
    for _ in range(30):
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=1)
            break
        except OSError:
            time.sleep(0.5)
    rd(s)
    for c in sys.argv[1:]:
        s.sendall(f"help {c}\n".encode())
        print(f"== {c}\n{rd(s, 2.0)}", flush=True)
finally:
    p.kill()
