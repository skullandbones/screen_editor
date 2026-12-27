#!/usr/bin/env python3
"""Package SE_NEX.BIN (ORG $2000) into a ZX Spectrum Next .NEX executable.

Places SE_NEX.BIN (up to 48 KB: $2000..$DFFF) into SRAM Banks 12, 13, and 14
(8KB pages 24..29) and places a 34-byte entry stub at $FF80 in Bank 15 high
(Slot 7, 8KB page 31, entryBank=15). On launch, the stub maps NextRegs
0x50=0xFF (48K ROM low) and 0x51..0x56=24..29 (Slots 1..6 = $2000..$DFFF),
keeps Slot 7 on page 31 ($E000..$FFFF for BSS headroom), and jumps to $2000.

NextZXOS reserved 8KB pages 0..17 (Banks 0..8) and Layer 2 pages 18..23
(Banks 9..11) are left completely untouched. Physical Bank 5 page 10
($4000..$5FFF, NextZXOS sysvars $5B00..$5FFF) is preserved; page 11
($6000..$7FFF) hosts the 80x24 Hardware Tilemap VRAM and embedded font.
"""

import argparse
import os
import struct
import sys

MAX_BIN_SIZE = 3 * 16384  # 49,152 bytes ($2000..$DFFF across Banks 12..14)
STUB_ADDR = 0xFF80
INITIAL_SP = 0xFF00
CODE_BANKS = (12, 13, 14)
ENTRY_BANK = 15           # 8KB pages 30..31; Slot 7 ($E000..$FFFF) = page 31
BASE_8K_PAGE = 24         # Bank 12 low 8KB page

# Canonical .NEX V1.1/V1.2 file payload bank order: 5, 2, 0, 1, 3, 4, 6, 7, 8..
NEX_BANK_ORDER = [5, 2, 0, 1, 3, 4, 6, 7] + list(range(8, 112))


def build_boot_stub() -> bytes:
    """Assemble the 34-byte Bank 15 high ($FF80) MMU bootstrapper."""
    # $FF80: DI
    # $FF81: LD BC, 0x243B
    # $FF84: LD A, 0x50 ; OUT (C), A ; INC B ; LD A, 0xFF ; OUT (C), A ; DEC B
    # $FF8E: LD D, 0x51 ; LD E, 24 ; LD L, 6
    # $FF94: OUT (C), D ; INC B ; OUT (C), E ; DEC B ; INC D ; INC E ; DEC L
    # $FF9D: JR NZ, $FF94 (-11 = 0xF5)
    # $FF9F: JP 0x2000
    stub = bytes([
        0xF3,                    # DI
        0x01, 0x3B, 0x24,        # LD BC, 0x243B (NextReg Select)
        0x3E, 0x50,              # LD A, 0x50 (Slot 0)
        0xED, 0x79,              # OUT (C), A
        0x04,                    # INC B (0x253B NextReg Data)
        0x3E, 0xFF,              # LD A, 0xFF (48K ROM low)
        0xED, 0x79,              # OUT (C), A
        0x05,                    # DEC B (0x243B)
        0x16, 0x51,              # LD D, 0x51 (MMU Slot 1)
        0x1E, BASE_8K_PAGE,      # LD E, 24 (Bank 12 low 8KB page)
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


def parse_map_symbols(map_path: str | None) -> dict[str, int]:
    """Extract key address symbols from z80asm .map file."""
    wanted = {"BSS_END", "NEXT_ESX_TRAMP_START", "NEXT_ESX_TRAMP_END"}
    found: dict[str, int] = {}
    if not map_path or not os.path.isfile(map_path):
        return found
    with open(map_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.strip().split()
            if (
                len(parts) >= 3
                and parts[0] in wanted
                and parts[1] == "="
                and parts[2].startswith("$")
            ):
                found[parts[0]] = int(parts[2][1:], 16)
    return found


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

    syms = parse_map_symbols(map_path)
    bss_end = syms.get("BSS_END")
    if bss_end is not None and bss_end > INITIAL_SP:
        print(
            f"[-] BSS_END (0x{bss_end:04X}) exceeds INITIAL_SP "
            f"(0x{INITIAL_SP:04X})",
            file=sys.stderr,
        )
        return 1

    tramp_s = syms.get("NEXT_ESX_TRAMP_START")
    tramp_e = syms.get("NEXT_ESX_TRAMP_END")
    if tramp_s is not None and tramp_e is not None:
        if not (0x8000 <= tramp_s < tramp_e <= 0xC000):
            print(
                f"[-] NEXT_ESX trampoline 0x{tramp_s:04X}..0x{tramp_e:04X} "
                "must lie strictly inside 0x8000..0xC000",
                file=sys.stderr,
            )
            return 1

    # Pad payload to 48 KB (Banks 12, 13, 14 -> 8KB pages 24..29)
    padded = payload + bytes(MAX_BIN_SIZE - len(payload))
    bank12 = padded[0x0000:0x4000]
    bank13 = padded[0x4000:0x8000]
    bank14 = padded[0x8000:0xC000]

    # Bank 15 ($C000..$FFFF at entry): zeroed except boot stub at $FF80
    bank15 = bytearray(16384)
    stub = build_boot_stub()
    stub_off = STUB_ADDR - 0xC000
    bank15[stub_off : stub_off + len(stub)] = stub

    bank_data = {
        CODE_BANKS[0]: bank12,
        CODE_BANKS[1]: bank13,
        CODE_BANKS[2]: bank14,
        ENTRY_BANK: bytes(bank15),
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
    hdr[135] = 3                  # Core version major: 3
    hdr[136] = 0                  # Core version minor: 0
    hdr[137] = 0                  # Core version subminor: 0
    hdr[139] = ENTRY_BANK         # Entry bank at $C000: Bank 15

    with open(out_path, "wb") as f:
        f.write(hdr)
        for bank_id in NEX_BANK_ORDER:
            if bank_id in bank_data:
                f.write(bank_data[bank_id])

    headroom = (INITIAL_SP - bss_end) if bss_end is not None else 0
    tramp_info = (
        f", esx_tramp=0x{tramp_s:04X}..0x{tramp_e:04X}"
        if (tramp_s is not None and tramp_e is not None)
        else ""
    )
    print(
        f"[+] Wrote {out_path} ({os.path.getsize(out_path)} B): "
        f"code={len(payload)} B, banks={sorted(bank_data)}, "
        f"entryBank={ENTRY_BANK}, BSS_END=0x{(bss_end or 0):04X} "
        f"(+{headroom} B headroom){tramp_info}",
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
