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
Y_ORIGIN = 112  # (608 - 24 * 16) / 2: top of the 24-row console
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
    y0 = Y_ORIGIN

    def cell(cx, cy):
        rows = []
        for j in range(8):
            v = 0
            for i in range(8):
                v = (v << 1) | (1 if lit(cx + i, cy + j * 2) else 0)
            rows.append(v)
        return tuple(rows)

    def match(bits):
        dist, code = min(
            (sum(bin(a ^ b).count("1") for a, b in zip(bits, g)), c)
            for c, g in font.items())
        return chr(code) if dist <= MAX_DIST else "?"

    def best(bits):
        if not any(bits):
            return " "
        ones = sum(bin(b).count("1") for b in bits)
        if ones > 40:
            # Inverse video: a solid block is blank (or cursor), else decode the
            # inverted cell. Inverse text is reported in the same case.
            inv = tuple(~b & 0xFF for b in bits)
            return " " if not any(inv) else match(inv)
        return match(bits)

    out = []
    for r in range((bh - y0) // CELL_H):
        line = "".join(best(cell(X_ORIGIN + 8 * c, y0 + r * CELL_H))
                       for c in range(80)).rstrip()
        if line:
            out.append((r, line))
    return out


if __name__ == "__main__":
    rom = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_ROM
    rows = ocr_bmp(sys.argv[1], rom)
    print("\n".join(f"{r:2d}| {t}" for r, t in rows) or "(blank)")
