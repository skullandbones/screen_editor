#!/usr/bin/env python3
"""Patch next_text_dump.py read_bytes to parse contiguous hex."""
path = "scratch/next_text_dump.py"
src = open(path).read()
old = """    hexs = out.replace("command>", "").split()
    return bytes(int(h, 16) for h in hexs if len(h) == 2)"""
new = """    hexs = out.replace("command>", "").strip()
    return bytes.fromhex(hexs) if hexs else b\"\""""
assert old in src
open(path, "w").write(src.replace(old, new))
print("[+] patched")
