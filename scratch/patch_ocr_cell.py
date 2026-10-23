#!/usr/bin/env python3
"""Patch bmp_console_ocr: per-cell background detection (colour text)."""
path = "tools/bmp_console_ocr.py"
s = open(path).read()
start = s.index("    def cell(cx, cy):")
end = s.index("    def best(bits):")
new = '''    def pix(x, y):
        row = (bh - 1 - y) if h > 0 else y
        o = off + row * stride + x * 3
        return d[o:o + 3]

    def cell(cx, cy):
        """Return 8 row bytes; background is the cell's majority colour."""
        px = [[pix(cx + i, cy + j * 2) for i in range(8)] for j in range(8)]
        counts = {}
        for row in px:
            for p in row:
                counts[p] = counts.get(p, 0) + 1
        bgc = max(counts, key=counts.get)
        rows = []
        for row in px:
            v = 0
            for p in row:
                v = (v << 1) | (1 if p != bgc else 0)
            rows.append(v)
        return tuple(rows)

'''
s = s[:start] + new + s[end:]
open(path, "w").write(s)
print("[+] patched")
