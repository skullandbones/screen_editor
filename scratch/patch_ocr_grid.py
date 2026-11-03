#!/usr/bin/env python3
"""Patch bmp_console_ocr: auto-detect the cell grid offset."""
path = "tools/bmp_console_ocr.py"
s = open(path).read()
start = s.index("    out = []\n    for r in range((bh - y0) // CELL_H):")
end = s.index("    return out\n", start) + len("    return out\n")
new = '''    def decode(xo, yo):
        """Decode the whole grid; return (rows, matched, total) counts."""
        rows, good, total = [], 0, 0
        for r in range((bh - yo) // CELL_H):
            chars = []
            for c in range(80):
                bits = cell(xo + 8 * c, yo + r * CELL_H)
                ch = best(bits)
                if any(bits):
                    total += 1
                    good += ch != "?"
                chars.append(ch)
            line = "".join(chars).rstrip()
            if line:
                rows.append((r, line))
        return rows, good, total

    best_run = None
    for dy in range(0, CELL_H, 2):
        for dx in range(8):
            rows, good, total = decode(X_ORIGIN + dx - 2, y0 + dy - 8)
            if best_run is None or good > best_run[1]:
                best_run = (rows, good, total)
    return best_run[0]
'''
s = s[:start] + new + s[end:]
open(path, "w").write(s)
print("[+] patched")
