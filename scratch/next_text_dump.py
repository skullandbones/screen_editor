#!/usr/bin/env python3
"""Boot a prepared Next MMC and print the 80x32 tilemap console as text.

Usage: next_text_dump.py [mmc] [wait_seconds] [zone_offset_hex]
Reads the tilemap base from NextReg 0x6E, then decodes the character
byte of each 2-byte tilemap cell from the machine RAM zone.
"""
import os
import socket
import subprocess
import sys
import time

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
emu = os.path.join(root, "..", "..", "tools", "zesarux", "zesarux")
mmc = sys.argv[1] if len(sys.argv) > 1 else "scratch/clean.mmc"
wait = int(sys.argv[2]) if len(sys.argv) > 2 else 60
port = 10052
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


def reg(s, n):
    return int(cmd(s, f"tbblue-get-register {n}").split("H")[0].split()[-1],
               16)


def read_bytes(s, addr, n):
    out = cmd(s, f"read-memory {addr} {n}", 5.0)
    hexs = out.replace("command>", "").strip()
    return bytes.fromhex(hexs) if hexs else b""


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
    r6b, r6e = reg(s, 0x6B), reg(s, 0x6E)
    print(f"tilemap ctrl={r6b:02x} base={r6e:02x}", flush=True)
    bank = 7 if r6e & 0x40 else 5
    off = (r6e & 0x3F) * 256
    cmd(s, "set-memory-zone 0")
    # Next 16K bank N = 8K pages 2N,2N+1; assume RAM zone starts at page 0
    start = bank * 0x4000 + off
    if len(sys.argv) > 3:
        start = int(sys.argv[3], 16)
    data = read_bytes(s, start, 80 * 32 * 2)
    print(f"read {len(data)} bytes from zone0+{start:x}", flush=True)
    for row in range(32):
        cells = data[row * 160:(row + 1) * 160:2]
        line = "".join(chr(c) if 32 <= c < 127 else "." for c in cells)
        if line.strip(". "):
            print(f"{row:2d}| {line.rstrip()}", flush=True)
finally:
    p.kill()
