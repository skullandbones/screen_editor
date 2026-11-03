#!/usr/bin/env python3
"""Render a BMP region as 1px-wide ASCII (x step 1, y step 2).

Usage: bmp_glyphs.py file x0 y0 x1 y1
Non-background (vs. pixel at x0,y0) pixels print as '#'.
"""
import struct
import sys

d = open(sys.argv[1], "rb").read()
x0, y0, x1, y1 = (int(v) for v in sys.argv[2:6])
off = struct.unpack_from("<I", d, 10)[0]
w, h = struct.unpack_from("<ii", d, 18)
stride = (w * 3 + 3) & ~3
bh = abs(h)


def px(x, y):
    row = (bh - 1 - y) if h > 0 else y
    o = off + row * stride + x * 3
    return tuple(d[o:o + 3])


bg = px(x0, y0)
for y in range(y0, y1, 2):
    print("".join("#" if px(x, y) != bg else "." for x in range(x0, x1)))
