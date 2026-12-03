#!/usr/bin/env python3
"""Package SE_NEX.BIN (ORG $2000) into a ZX Spectrum Next .NEX executable.

Places SE_NEX.BIN (up to 48 KB: $2000..$DFFF) into SRAM Banks 8, 9, and 10
(8KB pages 16..21) and places a 32-byte entry stub at $FF80 in Bank 0 high
(Slot 7, 8KB page 1). On launch, the stub maps NextRegs 0x50=0xFF (ROM) and
0x51..0x56=16..21 (Slots 1..6 = $2000..$DFFF), keeps Slot 7 on page 1
($E000..$FFFF for BSS headroom), and jumps to $2000 (START).

Physical Bank 5 (pages 10..11) is left completely untouched for ZX Spectrum
Next 80x24 Hardware Tilemap VRAM.
"""

import argparse
import os
import struct
import sys

MAX_BIN_SIZE = 3 * 16384  # 49,152 bytes ($2000..$DFFF across Banks 8, 9, 10)
STUB_ADDR = 0xFF80
INITIAL_SP = 0xFF00

# Canonical .NEX V1.1/V1.2 file payload bank order: 5, 2, 0, 1, 3, 4, 6, 7, 8..
NEX_BANK_ORDER = [5, 2, 0, 1, 3, 4, 6, 7] + list(range(8, 112))


def build_boot_stub() -> bytes:
    """Assemble the 34-byte Bank 0 high ($FF80) MMU bootstrapper."""
    # $FF80: DI
    # $FF81: LD BC, 0x243B
    # $FF84: LD A, 0x50 ; OUT (C), A ; INC B ; LD A, 0xFF ; OUT (C), A ; DEC B
    # $FF8E: LD D, 0x51 ; LD E, 16 ; LD L, 6
    # $FF94: OUT (C), D ; INC B ; OUT (C), E ; DEC B ; INC D ; INC E ; DEC L
    # $FF9D: JR NZ, $FF94 (-11 = 0xF5)
    # $FF9F: JP 0x2000
    stub = bytes([
        0xF3,                    # DI
        0x01, 0x3B, 0x24,        # LD BC, 0x243B (NextReg Select)
        0x3E, 0x50,              # LD A, 0x50 (Slot 0)
        0xED, 0x79,              # OUT (C), A
        0x04,                    # INC B (0x253B NextReg Data)
        0x3E, 0xFF,              # LD A, 0xFF (Spectrum ROM)
        0xED, 0x79,              # OUT (C), A
        0x05,                    # DEC B (0x243B)
        0x16, 0x51,              # LD D, 0x51 (MMU Slot 1)
        0x1E, 0x10,              # LD E, 16 (Bank 8 low 8KB page)
        0x2E, 0x06,              # LD L, 6 (Slots 1..6 -> $2000..$DFFF)
        # LOOP ($FF94):
        0xED, 0x51,              # OUT (C), D
        0x04,                    # INC B
        0xED, 0x59,              # OUT (C), E
        0x05,                    # DEC B
        0x14,                    # INC D
        0x1C,                    # INC E
        0x2D,                    # DEC L
        0x20, 0xF5,              # JR NZ, LOOP (-11)
        0xC3, 0x00, 0x20,        # JP 0x2000 (START)
    ])
    assert len(stub) <= (0x10000 - STUB_ADDR)
    return stub


def parse_bss_end(map_path: str) -> int | None:
    """Extract BSS_END address from z80asm .map file."""
    if not map_path or not os.path.isfile(map_path):
        return None
    with open(map_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.strip().split()
            if (
                len(parts) >= 3
                and parts[0] == "BSS_END"
                and parts[1] == "="
                and parts[2].startswith("$")
            ):
                return int(parts[2][1:], 16)
    return None


def package_nex(bin_path: str, map_path: str | None, out_path: str) -> int:
    """Create the .NEX binary and validate memory boundaries."""
    with open(bin_path, "rb") as f:
        payload = f.read()

    if len(payload) > MAX_BIN_SIZE:
        print(
            f"[-] {bin_path} size {len(payload)} exceeds 48KB "
            f"({MAX_BIN_SIZE} B) 3-bank limit",
            file=sys.stderr,
        )
        return 1

    bss_end = parse_bss_end(map_path)
    if bss_end is not None and bss_end > INITIAL_SP:
        print(
            f"[-] BSS_END (0x{bss_end:04X}) exceeds INITIAL_SP "
            f"(0x{INITIAL_SP:04X})",
            file=sys.stderr,
        )
        return 1

    # Pad payload to 48 KB (Banks 8, 9, 10)
    padded = payload + bytes(MAX_BIN_SIZE - len(payload))
    bank8 = padded[0x0000:0x4000]
    bank9 = padded[0x4000:0x8000]
    bank10 = padded[0x8000:0xC000]

    # Bank 0 ($C000..$FFFF at entry): zeroed except boot stub at $FF80
    bank0 = bytearray(16384)
    stub = build_boot_stub()
    stub_off = STUB_ADDR - 0xC000
    bank0[stub_off : stub_off + len(stub)] = stub

    bank_data = {
        0: bytes(bank0),
        8: bank8,
        9: bank9,
        10: bank10,
    }

    # Build 512-byte .NEX V1.2 header
    hdr = bytearray(512)
    hdr[0:4] = b"Next"
    hdr[4:8] = b"V1.2"
    hdr[8] = 0                    # RAM required: 0 = 768K
    hdr[9] = len(bank_data)       # Number of 16KB banks (4)
    hdr[10] = 0                   # Loading screen flags: none
    hdr[11] = 0                   # Border color: black
    struct.pack_into("<HHH", hdr, 12, INITIAL_SP, STUB_ADDR, 0)
    for bank_id in bank_data:
        hdr[18 + bank_id] = 1
    hdr[131] = 0                  # Entry bank at $C000: Bank 0

    with open(out_path, "wb") as f:
        f.write(hdr)
        for bank_id in NEX_BANK_ORDER:
            if bank_id in bank_data:
                f.write(bank_data[bank_id])

    headroom = (INITIAL_SP - bss_end) if bss_end is not None else 0
    print(
        f"[+] Wrote {out_path} ({os.path.getsize(out_path)} B): "
        f"code={len(payload)} B, banks=[0,8,9,10], "
        f"BSS_END=0x{(bss_end or 0):04X} (+{headroom} B headroom)",
        flush=True,
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Package SE.NEX binary")
    parser.add_argument("--bin", required=True, help="Input SE_NEX.BIN path")
    parser.add_argument("--map", default=None, help="Input SE_NEX.map path")
    parser.add_argument("--out", required=True, help="Output SE.NEX path")
    args = parser.parse_args()
    return package_nex(args.bin, args.map, args.out)


if __name__ == "__main__":
    sys.exit(main())
