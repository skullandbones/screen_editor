#!/usr/bin/env python3
"""Print bounding box and background of non-background pixels in a BMP."""
import struct
import sys

d = open(sys.argv[1], "rb").read()
off = struct.unpack_from("<I", d, 10)[0]
w, h = struct.unpack_from("<ii", d, 18)
stride = (w * 3 + 3) & ~3
bh = abs(h)


def px(x, y):
    row = (bh - 1 - y) if h > 0 else y
    o = off + row * stride + x * 3
    return tuple(d[o:o + 3])


counts = {}
for y in range(0, bh, 4):
    for x in range(0, w, 4):
        p = px(x, y)
        counts[p] = counts.get(p, 0) + 1
print("colors:", sorted(counts.items(), key=lambda kv: -kv[1])[:6])
bg = px(w // 2, bh // 2)
print("center color:", bg)
xs, ys = [], []
for y in range(bh):
    for x in range(w):
        if px(x, y) != bg:
            xs.append(x)
            ys.append(y)
print("bbox of non-center-color:", min(xs), min(ys), max(xs), max(ys))
