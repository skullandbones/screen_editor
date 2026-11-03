#!/usr/bin/env python3
"""Create a PLUS3DOS NextBASIC autoexec.bas containing one dot command.

Usage: make_autoexec.py <out.bas> [dot command line, default ".cpm"]
"""
import struct
import sys

out = sys.argv[1]
text = sys.argv[2] if len(sys.argv) > 2 else ".cpm"
line = (" " + text + "\r").encode("latin1")
body = struct.pack(">H", 10) + struct.pack("<H", len(line)) + line
total = 128 + len(body)
hdr = bytearray(128)
hdr[0:8] = b"PLUS3DOS"
hdr[8] = 0x1A
hdr[9] = 1
hdr[10] = 0
struct.pack_into("<I", hdr, 11, total)
hdr[15] = 0  # BASIC program
struct.pack_into("<H", hdr, 16, len(body))
struct.pack_into("<H", hdr, 18, 10)  # autostart line
struct.pack_into("<H", hdr, 20, len(body))
hdr[127] = sum(hdr[:127]) & 0xFF
open(out, "wb").write(bytes(hdr) + body)
print(f"[+] wrote {out}: {total} bytes, body {body!r}")
