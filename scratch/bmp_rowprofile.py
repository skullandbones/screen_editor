#!/usr/bin/env python3
"""Print per-scanline lit-pixel counts (rows with any lit pixel)."""
import struct
import sys

d = open(sys.argv[1], "rb").read()
off = struct.unpack_from("<I", d, 10)[0]
w, h = struct.unpack_from("<ii", d, 18)
stride = (w * 3 + 3) & ~3
bh = abs(h)
prof = []
for y in range(bh):
    row = (bh - 1 - y) if h > 0 else y
    base = off + row * stride
    n = sum(1 for x in range(w) if d[base + x * 3:base + x * 3 + 3]
            != b"\x00\x00\x00")
    prof.append(n)
runs = []
start = None
for y, n in enumerate(prof + [0]):
    if n and start is None:
        start = y
    if not n and start is not None:
        runs.append((start, y - 1))
        start = None
print("lit scanline runs (start,end):", runs)
if runs:
    print("pitches:", [b[0] - a[0] for a, b in zip(runs, runs[1:])])
