#!/usr/bin/env python3
"""
mkprl.py - Digital Research CP/M 3 PRL (Page-Relocatable) and OVL (Overlay) Packager.

Wraps assembled Z80 binaries into standard CP/M 3 PRL and OVL files with a 256-byte
header and relocation bitmap.

Specification (Digital Research CP/M Plus / CP/M 3 & GSX):
  Header (256 bytes):
    00h:        00h
    01h..02h:   PROG_SIZE (16-bit word, little-endian: Code + Data size in bytes)
    03h:        00h
    04h..05h:   BSS_SIZE (16-bit word, little-endian: Uninitialized BSS size)
    06h:        00h
    07h..08h:   LOAD_ADDR (16-bit word: 0000h for PRL, target address for OVL)
    09h:        00h
    0Ah..0Bh:   BIOS_LINK (16-bit word: 0000h)
    0Ch..1Bh:   NAME (16 bytes: ASCII uppercase name, null padded)
    1Ch..1Dh:   CAPABILITIES (16-bit word: bitflags)
                  bit 0 (0x0001): TPA_EXEC   (Can run in TPA slot)
                  bit 1 (0x0002): FAR_EXEC   (Can run directly in Far RAM)
                  bit 2 (0x0004): DOC_MUTATE (Modifies document lines)
                  bit 3 (0x0008): MODAL_UI   (Draws modal dialog/screen)
    1Eh..1Fh:   ABI_VERSION (16-bit word, little-endian: target ABI, 0117h)
    20h..FFh:   Zero padding to 256 bytes
  Body:
    Code and Initialized Data (assembled origin 0100h)
  Relocation Bitmap (for PRL files only):
    (PROG_SIZE + 7) // 8 bytes.
    Bit 7 of byte 0 = first byte of code image, bit 0 = eighth byte.
    A bit set to 1 indicates an address high-byte that needs relocation bias:
      byte += (target_page - 1)
"""

import argparse
import os
import struct
import sys

CAP_TPA_EXEC   = 0x0001
CAP_FAR_EXEC   = 0x0002
CAP_DOC_MUTATE = 0x0004
CAP_MODAL_UI   = 0x0008
CAP_HAS_ABOUT  = 0x0010
CAP_HAS_CONFIG = 0x0020
CAP_SIZE_4K    = 0x0000
CAP_SIZE_8K    = 0x0040
CAP_SIZE_16K   = 0x0080
CAP_SIZE_32K   = 0x00C0
CAP_SIZE_MASK  = 0x00C0
CAP_HAS_VFS    = 0x0100

DEFAULT_ABI_VERSION = 0x0117  # Standard SE.COM Plugin ABI Version (v1.1.7)
VER_FLAG_PRESENT = 0x01
HDR_VER_OFFSET = 0x20
HDR_VER_DATE_OFFSET = 0x24
HDR_VER_DATE_LEN = 12
HDR_VER_SHA_OFFSET = 0x30
HDR_VER_SHA_LEN = 8

SIZE_MAP = {
    "4k": CAP_SIZE_4K,
    "8k": CAP_SIZE_8K,
    "16k": CAP_SIZE_16K,
    "32k": CAP_SIZE_32K,
}

SIZE_MAX_BYTES = {
    "4k": 4096,
    "8k": 8192,
    "16k": 16384,
    "32k": 32768,
}

def build_reloc_bitmap(code_100: bytes, code_200: bytes) -> bytes:
    """
    Computes CP/M 3 relocation bitmap by comparing two identical code images
    assembled at ORG 0100h and ORG 0200h.
    Wherever code_200[i] == (code_100[i] + 1) & 0xFF, that offset is an address
    high-byte that must be relocated.
    """
    if len(code_100) != len(code_200):
        raise ValueError(f"Image lengths differ: {len(code_100)} vs {len(code_200)}")

    prog_len = len(code_100)
    bitmap_len = (prog_len + 7) // 8
    bitmap = bytearray(bitmap_len)

    for i in range(prog_len):
        diff = (code_200[i] - code_100[i]) & 0xFF
        if diff == 1:
            byte_idx = i // 8
            bit_idx = 7 - (i % 8)
            bitmap[byte_idx] |= (1 << bit_idx)
        elif diff != 0:
            pass

    return bytes(bitmap)

def parse_version_tuple(ver_str):
    """Parses 'MAJOR.MINOR.PATCH' into (major, minor, patch) ints (0..255)."""
    parts = ver_str.strip().split(".")
    if len(parts) != 3:
        raise ValueError(f"Invalid version string: {ver_str!r}")
    nums = tuple(int(p) for p in parts)
    if any(n < 0 or n > 255 for n in nums):
        raise ValueError(f"Version component out of 0..255: {ver_str!r}")
    return nums


def create_header(name: str, prog_size: int, bss_size: int = 0,
                  load_addr: int = 0, capabilities: int = 0,
                  abi_version: int = DEFAULT_ABI_VERSION,
                  version=None, ver_date: str = "",
                  ver_sha: str = "") -> bytes:
    header = bytearray(256)
    header[0] = 0x00
    struct.pack_into("<H", header, 0x01, prog_size)
    header[0x03] = 0x00
    struct.pack_into("<H", header, 0x04, bss_size)
    header[0x06] = 0x00
    struct.pack_into("<H", header, 0x07, load_addr)
    header[0x09] = 0x00
    struct.pack_into("<H", header, 0x0A, 0x0000)

    clean_name = name.strip().upper().encode("ascii", errors="replace")[:11]
    header[0x0C:0x0C + len(clean_name)] = clean_name
    header[0x0C + len(clean_name)] = 0x00

    struct.pack_into("<H", header, 0x1C, capabilities)
    struct.pack_into("<H", header, 0x1E, abi_version)

    if version is not None:
        if isinstance(version, str):
            maj, mn, pat = parse_version_tuple(version)
        else:
            maj, mn, pat = version
        header[HDR_VER_OFFSET] = maj & 0xFF
        header[HDR_VER_OFFSET + 1] = mn & 0xFF
        header[HDR_VER_OFFSET + 2] = pat & 0xFF
        header[HDR_VER_OFFSET + 3] = VER_FLAG_PRESENT
        if ver_date:
            dbytes = ver_date.strip().encode("ascii", errors="replace")[
                :HDR_VER_DATE_LEN - 1
            ]
            header[HDR_VER_DATE_OFFSET:HDR_VER_DATE_OFFSET + len(dbytes)] = (
                dbytes
            )
        if ver_sha:
            sbytes = ver_sha.strip().encode("ascii", errors="replace")[
                :HDR_VER_SHA_LEN - 1
            ]
            header[HDR_VER_SHA_OFFSET:HDR_VER_SHA_OFFSET + len(sbytes)] = (
                sbytes
            )

    return bytes(header)


def make_prl(name: str, code_100: bytes, code_200: bytes = None,
             bss_size: int = 0, load_addr: int = 0, is_ovl: bool = False,
             capabilities: int = CAP_TPA_EXEC, size: str = "4k",
             abi_version: int = DEFAULT_ABI_VERSION,
             version=None, ver_date: str = "",
             ver_sha: str = "") -> bytes:
    size = size.lower()
    if size not in SIZE_MAP:
        raise ValueError(
            f"Invalid size '{size}', must be '4k', '8k', '16k', or '32k'")
    max_slot = SIZE_MAX_BYTES[size]
    prog_size = len(code_100)
    if prog_size > max_slot:
        raise ValueError(
            f"Plugin code size {prog_size} exceeds {size.upper()} "
            f"slot limit ({max_slot} bytes)")

    size_flag = SIZE_MAP[size]
    capabilities = (capabilities & ~CAP_SIZE_MASK) | size_flag

    if size == "8k":
        if capabilities & CAP_TPA_EXEC:
            bitmap_sz = 0 if is_ovl else (prog_size + 7) // 8
            total_tpa = 256 + prog_size + bss_size + bitmap_sz
            if total_tpa > 5120:
                raise ValueError(
                    f"8K plugin runtime footprint ({total_tpa} B) exceeds "
                    f"5,120-byte TPA overlay slot"
                )
        if not (capabilities & (CAP_TPA_EXEC | CAP_FAR_EXEC)):
            capabilities |= CAP_FAR_EXEC
    elif size in ("16k", "32k"):
        if capabilities & CAP_TPA_EXEC:
            raise ValueError(
                f"{size.upper()} plugins cannot execute in TPA overlay slot "
                f"(restricted to <=8KB plugins fitting within 5KB slot)"
            )
        capabilities |= CAP_FAR_EXEC

    if is_ovl:
        header = create_header(name, prog_size, bss_size, load_addr,
                               capabilities, abi_version,
                               version=version, ver_date=ver_date,
                               ver_sha=ver_sha)
        return header + code_100
    else:
        if code_200 is not None:
            bitmap = build_reloc_bitmap(code_100, code_200)
        else:
            bitmap = bytes((prog_size + 7) // 8)
        header = create_header(name, prog_size, bss_size, load_addr=0,
                               capabilities=capabilities,
                               abi_version=abi_version,
                               version=version, ver_date=ver_date,
                               ver_sha=ver_sha)
        return header + code_100 + bitmap

def main():
    parser = argparse.ArgumentParser(description="Package Z80 binaries into CP/M 3 PRL/OVL format.")
    parser.add_argument("image_100", help="Binary assembled at ORG 0100h (or target address for OVL)")
    parser.add_argument("image_200", nargs="?", default=None,
                        help="Binary assembled at ORG 0200h (optional, for automatic relocation bitmap generation)")
    parser.add_argument("-o", "--output", required=True, help="Output .PRL or .OVL filename")
    parser.add_argument("-n", "--name", required=True, help="Plugin name (up to 15 chars)")
    parser.add_argument("--ovl", action="store_true", help="Generate CP/M 3 Overlay (OVL) without relocation bitmap")
    parser.add_argument("--load-addr", type=lambda x: int(x, 0), default=0,
                        help="Target execution address (e.g. 0xA84F for TPA slot overlay, 0x1000 for Far RAM slot)")
    parser.add_argument("--bss", type=lambda x: int(x, 0), default=0, help="BSS uninitialized size in bytes")
    parser.add_argument("--size", choices=["4k", "8k", "16k", "32k"],
                        default=None,
                        help="Slot size class: 4k (default), 8k, 16k, or 32k")
    parser.add_argument("--size-4k", dest="size_4k", action="store_true",
                        help="Alias for --size 4k")
    parser.add_argument("--size-8k", dest="size_8k", action="store_true",
                        help="Alias for --size 8k")
    parser.add_argument("--size-16k", dest="size_16k", action="store_true",
                        help="Alias for --size 16k")
    parser.add_argument("--size-32k", dest="size_32k", action="store_true",
                        help="Alias for --size 32k")
    parser.add_argument("--tpa", action="store_true", default=None,
                        help="Can run in TPA slot (4KB plugins only)")
    parser.add_argument("--far", action="store_true", default=False,
                        help="Can run directly in Far RAM")
    parser.add_argument("--mutate", action="store_true", default=False,
                        help="Modifies document lines")
    parser.add_argument("--modal", action="store_true", default=False,
                        help="Draws modal dialog/screen")
    parser.add_argument("--has-about", action="store_true", default=False,
                        help="Implements embedded About screen")
    parser.add_argument("--has-config", action="store_true", default=False,
                        help="Implements embedded Configuration screen")
    parser.add_argument("--has-vfs", action="store_true", default=False,
                        help="Implements Headless VFS (Action 3 at ENTRY+9)")
    parser.add_argument("--caps", type=lambda x: int(x, 0), default=None,
                        help="Explicit 16-bit capabilities bitmask override")
    parser.add_argument("--abi-version", type=lambda x: int(x, 0),
                        default=DEFAULT_ABI_VERSION,
                        help="Target Plugin ABI version word (default: 0x0117)")
    parser.add_argument("--version", default=None,
                        help="Explicit plugin SemVer X.Y.Z (overrides registry)")
    parser.add_argument("--ver-date", default="",
                        help="Explicit ISO-8601 release date YYYY-MM-DD")
    parser.add_argument("--ver-sha", default="",
                        help="Explicit 7-char git short SHA (header 0x30)")
    parser.add_argument("--registry", default=None,
                        help="Path to plugins/VERSIONS.TXT registry")
    parser.add_argument("--no-registry", action="store_true", default=False,
                        help="Skip automatic lookup in plugins/VERSIONS.TXT")

    args = parser.parse_args()

    size = "4k"
    if args.size:
        size = args.size.lower()
    elif args.size_8k:
        size = "8k"
    elif args.size_16k:
        size = "16k"
    elif args.size_32k:
        size = "32k"
    elif args.size_4k:
        size = "4k"

    with open(args.image_100, "rb") as f:
        code_100 = f.read()

    code_200 = None
    if args.image_200:
        with open(args.image_200, "rb") as f:
            code_200 = f.read()

    if args.caps is not None:
        caps = args.caps
        if (not args.size and not args.size_4k and not args.size_8k
                and not args.size_16k and not args.size_32k):
            sz_bits = caps & CAP_SIZE_MASK
            if sz_bits == CAP_SIZE_8K:
                size = "8k"
            elif sz_bits == CAP_SIZE_16K:
                size = "16k"
            elif sz_bits == CAP_SIZE_32K:
                size = "32k"
            else:
                size = "4k"
    else:
        caps = 0
        if size in ("16k", "32k"):
            if args.tpa:
                parser.error(
                    f"{size.upper()} plugins cannot use --tpa (TPA overlay "
                    f"execution is strictly restricted to <=8KB plugins)"
                )
            caps |= CAP_FAR_EXEC
        elif size == "8k":
            if args.tpa:
                code_sz = len(code_100)
                bm_sz = 0 if args.ovl else (code_sz + 7) // 8
                tot_tpa = 256 + code_sz + args.bss + bm_sz
                if tot_tpa > 5120:
                    parser.error(
                        f"8K plugins cannot use --tpa (footprint {tot_tpa} B "
                        f"exceeds 5,120-byte TPA overlay slot)"
                    )
                caps |= CAP_TPA_EXEC
            if args.far:
                caps |= CAP_FAR_EXEC
            if not args.tpa and not args.far:
                caps |= CAP_FAR_EXEC
        else:
            if args.tpa is not None:
                if args.tpa:
                    caps |= CAP_TPA_EXEC
            else:
                caps |= CAP_TPA_EXEC
            if args.far:
                caps |= CAP_FAR_EXEC

        if args.mutate:
            caps |= CAP_DOC_MUTATE
        if args.modal:
            caps |= CAP_MODAL_UI
        if args.has_about:
            caps |= CAP_HAS_ABOUT
        if args.has_config:
            caps |= CAP_HAS_CONFIG
        if args.has_vfs:
            caps |= CAP_HAS_VFS

        caps = (caps & ~CAP_SIZE_MASK) | SIZE_MAP[size]

    version = args.version
    ver_date = args.ver_date
    ver_sha = args.ver_sha
    if version is None and not args.no_registry:
        tools_dir = os.path.dirname(os.path.abspath(__file__))
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import plugin_versions as pv
        reg_path = args.registry or pv.DEFAULT_REGISTRY
        if args.registry:
            entry = pv.lookup_version(args.name, section="cpm", path=reg_path)
            version = (entry["major"], entry["minor"], entry["patch"])
            ver_date = ver_date or entry["date"]
            ver_sha = ver_sha or entry["sha"]
        elif os.path.isfile(reg_path):
            reg = pv.load_registry(reg_path)
            entry = reg["cpm"].get(args.name.strip().upper())
            if entry:
                version = (entry["major"], entry["minor"], entry["patch"])
                ver_date = ver_date or entry["date"]
                ver_sha = ver_sha or entry["sha"]

    result = make_prl(
        name=args.name,
        code_100=code_100,
        code_200=code_200,
        bss_size=args.bss,
        load_addr=args.load_addr,
        is_ovl=args.ovl,
        capabilities=caps,
        size=size,
        abi_version=args.abi_version,
        version=version,
        ver_date=ver_date,
        ver_sha=ver_sha,
    )

    with open(args.output, "wb") as f:
        f.write(result)

    ver_disp = (
        f"{version[0]}.{version[1]}.{version[2]}"
        if isinstance(version, tuple)
        else (version or "unversioned")
    )
    print(
        f"[+] Successfully wrote {len(result)} bytes to {args.output} "
        f"(Name: {args.name}, Ver: {ver_disp}, Size: {size.upper()}, "
        f"Caps: 0x{caps:04X})"
    )

if __name__ == "__main__":
    main()
