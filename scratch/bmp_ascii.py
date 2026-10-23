#!/usr/bin/env python3
"""Render a BMP as coarse ASCII art (text only; no image upload)."""
import struct
import sys

path = sys.argv[1]
cols = int(sys.argv[2]) if len(sys.argv) > 2 else 100
d = open(path, "rb").read()
off = struct.unpack_from("<I", d, 10)[0]
w, h = struct.unpack_from("<ii", d, 18)
bpp = struct.unpack_from("<H", d, 28)[0]
print(f"bmp {w}x{h} bpp={bpp} bytes={len(d)}")
bh = abs(h)
bw = bpp // 8
stride = (w * bw + 3) & ~3
cw = max(1, w // cols)
ch = cw * 2
colors = {}


def px(x, y):
    row = (bh - 1 - y) if h > 0 else y
    o = off + row * stride + x * bw
    return tuple(d[o:o + 3])


ramp = " .:-=+*#%@"
for y in range(0, bh, ch):
    line = ""
    for x in range(0, w, cw):
        p = px(x, y)
        colors[p] = colors.get(p, 0) + 1
        lum = sum(p) / 3
        line += ramp[int(lum / 256 * len(ramp))]
    print(line.rstrip())
print("top colors:", sorted(colors.items(), key=lambda kv: -kv[1])[:5])
