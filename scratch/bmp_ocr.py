#!/usr/bin/env python3
"""Text-only OCR of a Next 80-column console BMP using the ZX ROM font.

Usage: bmp_ocr.py file.bmp [x_origin] [cell_h]
Cells are 8 px wide and cell_h px tall (default 16, glyph rows doubled).
The row origin is taken from the first non-background pixel row.
"""
import os
import struct
import sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
rom = open(os.path.join(root, "..", "..", "tools", "zesarux", "48.rom"),
           "rb").read()
FONT = {}
for code in range(32, 127):
    base = 0x3D00 + (code - 32) * 8
    FONT[code] = tuple(rom[base:base + 8])

d = open(sys.argv[1], "rb").read()
xo = int(sys.argv[2]) if len(sys.argv) > 2 else 32
ch = int(sys.argv[3]) if len(sys.argv) > 3 else 16
off = struct.unpack_from("<I", d, 10)[0]
w, h = struct.unpack_from("<ii", d, 18)
stride = (w * 3 + 3) & ~3
bh = abs(h)


def px(x, y):
    row = (bh - 1 - y) if h > 0 else y
    o = off + row * stride + x * 3
    return tuple(d[o:o + 3])


bg = (0, 0, 0)
ys = [y for y in range(bh) for x in range(xo, xo + 640, 2)
      if px(x, y) != bg and y < bh]
if not ys:
    print("(blank)")
    sys.exit(0)
y0 = min(ys) - 2
y0 -= y0 % 2


def cell_bits(cx, cy):
    rows = []
    for j in range(8):
        y = cy + j * (ch // 8)
        v = 0
        for i in range(8):
            v = (v << 1) | (1 if px(cx + i, y) != bg else 0)
        rows.append(v)
    return tuple(rows)


def best(bits):
    if not any(bits):
        return " "
    scored = []
    for code, g in FONT.items():
        dist = sum(bin(a ^ b).count("1") for a, b in zip(bits, g))
        scored.append((dist, code))
    scored.sort()
    return chr(scored[0][1]) if scored[0][0] <= 12 else "?"


for r in range((bh - y0) // ch):
    line = "".join(best(cell_bits(xo + 8 * c, y0 + r * ch))
                   for c in range(80))
    if line.strip():
        print(f"{r:2d}| {line.rstrip()}")
