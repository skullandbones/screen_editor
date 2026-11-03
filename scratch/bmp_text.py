#!/usr/bin/env python3
"""Render a BMP region as 1-bit ASCII at fine scale (text only)."""
import struct
import sys

path = sys.argv[1]
x0, y0, x1, y1 = (int(v) for v in sys.argv[2:6])
cw = int(sys.argv[6]) if len(sys.argv) > 6 else 3
d = open(path, "rb").read()
off = struct.unpack_from("<I", d, 10)[0]
w, h = struct.unpack_from("<ii", d, 18)
stride = (w * 3 + 3) & ~3
bh = abs(h)


def px(x, y):
    row = (bh - 1 - y) if h > 0 else y
    o = off + row * stride + x * 3
    return tuple(d[o:o + 3])


bg = px(x0 + 1, y0 + 1)
for y in range(y0, y1, cw * 2):
    line = ""
    for x in range(x0, x1, cw):
        line += "#" if px(x, y) != bg else " "
    print(line.rstrip())
