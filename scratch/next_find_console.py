#!/usr/bin/env python3
"""Boot a Next MMC; scan machine RAM for 2-byte-cell console text.

Usage: next_find_console.py [mmc] [wait_seconds]
Finds cell-encoded (char, attr) strings such as 'A>' and 'CP/M' in the
2 MB machine RAM zone and prints the decoded 80-column rows around them.
"""
import os
import re
import socket
import subprocess
import sys
import time

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = os.path.join(root, "..", "..", "tools", "zesarux", "zesarux")
mmc = sys.argv[1] if len(sys.argv) > 1 else "scratch/clean.mmc"
wait = int(sys.argv[2]) if len(sys.argv) > 2 else 60
port = 10054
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


def read_bytes(s, addr, n):
    out = cmd(s, f"read-memory {addr} {n}", 10.0)
    hexs = out.replace("command>", "").strip()
    return bytes.fromhex(hexs) if hexs else b""


def cells(data, off):
    return "".join(chr(c) if 32 <= c < 127 else "."
                   for c in data[off:off + 160:2])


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
    cmd(s, "set-memory-zone 0")
    pat = re.compile(rb"A.>.", re.S)
    pat2 = re.compile(rb"C.P./.M", re.S)
    chunk = 0x10000
    for base in range(0, 0x200000, chunk):
        data = read_bytes(s, base, chunk)
        for rx in (pat, pat2):
            for m in rx.finditer(data):
                o = m.start()
                row0 = o - (o % 160)
                print(f"hit {rx.pattern!r} at zone0+{base + o:06x}",
                      flush=True)
                print("   |" + cells(data, o)[:80], flush=True)
finally:
    p.kill()
