#!/usr/bin/env python3
"""Text-only OCR of a ZX Spectrum Next 80-column console screenshot.

Decodes a 704x608 24-bit BMP saved by ZEsarUX (ZRCP save-screen) of the
NextCPM console into ASCII by matching 8x8 cells against the ZX Spectrum
48K ROM font. No image is displayed or uploaded; only text is produced.

Usage: python3 tools/bmp_console_ocr.py file.bmp [48.rom]

Part of SE.COM / ZX Spectrum Next Modular Screen Editor Architecture.
"""

import os
import struct
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROM = os.path.join(SCRIPT_DIR, "..", "..", "..", "tools",
                           "zesarux", "48.rom")
X_ORIGIN = 32
CELL_H = 16
MAX_DIST = 12


def load_font(rom_path):
    """Return {char code: 8 row bytes} from the ROM charset at 0x3D00."""
    with open(rom_path, "rb") as f:
        rom = f.read()
    font = {}
    for code in range(32, 127):
        base = 0x3D00 + (code - 32) * 8
        font[code] = tuple(rom[base:base + 8])
    return font


def ocr_bmp(bmp_path, rom_path=DEFAULT_ROM):
    """Return the console rows as a list of (row number, text)."""
    font = load_font(rom_path)
    with open(bmp_path, "rb") as f:
        d = f.read()
    off = struct.unpack_from("<I", d, 10)[0]
    w, h = struct.unpack_from("<ii", d, 18)
    stride = (w * 3 + 3) & ~3
    bh = abs(h)

    def lit(x, y):
        row = (bh - 1 - y) if h > 0 else y
        o = off + row * stride + x * 3
        return d[o:o + 3] != b"\x00\x00\x00"

    ys = [y for y in range(bh) for x in range(X_ORIGIN, X_ORIGIN + 640, 2)
          if lit(x, y)]
    if not ys:
        return []
    y0 = min(ys) - 2
    y0 -= y0 % 2

    def pix(x, y):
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

    def best(bits):
        if not any(bits):
            return " "
        dist, code = min(
            (sum(bin(a ^ b).count("1") for a, b in zip(bits, g)), c)
            for c, g in font.items())
        return chr(code) if dist <= MAX_DIST else "?"

    def decode(xo, yo):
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


if __name__ == "__main__":
    rom = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_ROM
    rows = ocr_bmp(sys.argv[1], rom)
    print("\n".join(f"{r:2d}| {t}" for r, t in rows) or "(blank)")
