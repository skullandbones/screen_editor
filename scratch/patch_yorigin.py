#!/usr/bin/env python3
"""Patch bmp_console_ocr: use fixed 112 px top origin for 24 rows."""
path = "tools/bmp_console_ocr.py"
s = open(path).read()
old = """    y0 = min(ys) - 2
    y0 -= y0 % 2
"""
new = """    y0 = Y_ORIGIN
"""
assert old in s
s = s.replace(old, new, 1)
old = "CELL_H = 16\n"
new = "CELL_H = 16\nY_ORIGIN = 112  # (608 - 24 * 16) / 2: top of the 24-row console\n"
assert old in s
s = s.replace(old, new, 1)
open(path, "w").write(s)
print("[+] patched")
