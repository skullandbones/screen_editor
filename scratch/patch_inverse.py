#!/usr/bin/env python3
"""Patch bmp_console_ocr.best(): decode inverse-video cells."""
path = "tools/bmp_console_ocr.py"
s = open(path).read()
start = s.index("    def best(bits):")
end = s.index("    out = []")
new = '''    def match(bits):
        dist, code = min(
            (sum(bin(a ^ b).count("1") for a, b in zip(bits, g)), c)
            for c, g in font.items())
        return chr(code) if dist <= MAX_DIST else "?"

    def best(bits):
        if not any(bits):
            return " "
        ones = sum(bin(b).count("1") for b in bits)
        if ones > 40:
            # Inverse video: a solid block is a cursor, else decode the
            # inverted cell. Inverse text is reported in the same case.
            inv = tuple(~b & 0xFF for b in bits)
            return "#" if not any(inv) else match(inv)
        return match(bits)

'''
open(path, "w").write(s[:start] + new + s[end:])
print("[+] patched")
