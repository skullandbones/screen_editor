#!/usr/bin/env python3
"""Package hello.bin (ORG $8000) into a standard single-bank HELLO.NEX V1.2.

Uses Bank 2 ($8000..$BFFF) with default NextZXOS .nexload memory mapping:
  - Bank 5 ($4000..$7FFF) untouched for Tilemap ($6000..$7FFF) & sysvars
  - Bank 2 ($8000..$BFFF) program code & stack (SP = $BFFE, PC = $8000)
  - Bank 0 ($C000..$FFFF) untouched
"""

import argparse
import os
import struct
import sys

BANK_SIZE = 16384
ENTRY_PC = 0x8000
ENTRY_SP = 0xBFFE


def build_nex(bin_path: str, out_path: str) -> int:
    """Create a 16,896-byte single-bank .NEX V1.2 file."""
    with open(bin_path, "rb") as fp:
        code = fp.read()

    if len(code) > BANK_SIZE - 256:
        print(
            f"[-] {bin_path} too large ({len(code)} B > {BANK_SIZE - 256} B)",
            file=sys.stderr,
        )
        return 1

    bank2 = code + bytes(BANK_SIZE - len(code))

    hdr = bytearray(512)
    hdr[0:4] = b"Next"
    hdr[4:8] = b"V1.2"
    hdr[8] = 0                          # RAM required: 0 = 768K
    hdr[9] = 1                          # Number of 16KB banks: 1 (Bank 2)
    hdr[10] = 0                         # Loading screen flags: none
    hdr[11] = 1                         # Border colour: 1 (Blue)
    struct.pack_into("<HHH", hdr, 12, ENTRY_SP, ENTRY_PC, 0)
    hdr[18 + 2] = 1                     # Include Bank 2 ($8000..$BFFF)
    hdr[135] = 3                        # Core version major: 3
    hdr[136] = 0                        # Core version minor: 0
    hdr[137] = 0                        # Core version subminor: 0
    hdr[139] = 0                        # Entry bank at $C000: Bank 0

    with open(out_path, "wb") as fp:
        fp.write(hdr)
        fp.write(bank2)

    print(
        f"[+] Wrote {out_path} ({os.path.getsize(out_path)} B): "
        f"code={len(code)} B, Bank 2 only, PC=0x{ENTRY_PC:04X}, "
        f"SP=0x{ENTRY_SP:04X}",
        flush=True,
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Build HELLO.NEX diagnostic")
    parser.add_argument("--bin", required=True, help="Assembled hello.bin path")
    parser.add_argument("--out", required=True, help="Output HELLO.NEX path")
    args = parser.parse_args()
    return build_nex(args.bin, args.out)


if __name__ == "__main__":
    sys.exit(main())
