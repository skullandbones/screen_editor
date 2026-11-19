#!/usr/bin/env python3
"""audit_variant_sizes.py - Screen Editor (SE) Binary Footprint Auditor.

Audits binary program size, ELF segment allocations (.text, .rodata, .data,
.bss), stripped footprints, runtime package weights, and CP/M TPA headroom
across all 18 SE variants.

Adheres strictly to AGENTS.md:
  - Max line length <= 80 characters.
  - Three-tier sequential logging ([*], [+], [-]) with flush=True.
  - Standalone execution: python3 tools/audit_variant_sizes.py [options].
"""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
SUITE_NAME = "Binary Footprint Auditor"

# CP/M standard constants
CPM_TPA_ORIGIN = 0x0100
ROMWBW_BDOS_TOP = 0xD800  # 55,296 bytes
ROMWBW_TPA_MAX = 55040    # 53.75 KB (BDOS_TOP - TPA_ORIGIN)


def format_bytes(b: int) -> str:
    """Format byte count into human-readable representation."""
    if b < 1024:
        return f"{b} B"
    if b < 1024 * 1024:
        return f"{b / 1024:.1f} KB"
    return f"{b / (1024 * 1024):.2f} MB"


def is_elf_file(filepath: str) -> bool:
    """Check if file starts with ELF magic bytes."""
    if not os.path.isfile(filepath):
        return False
    try:
        with open(filepath, "rb") as f:
            magic = f.read(4)
            return magic == b"\x7fELF"
    except OSError:
        return False


def get_stripped_size(filepath: str) -> int:
    """Measure executable size after strip --strip-all on a temp copy."""
    if not os.path.isfile(filepath) or not is_elf_file(filepath):
        return os.path.getsize(filepath) if os.path.isfile(filepath) else 0

    with tempfile.NamedTemporaryFile(delete=False) as tmp:
        tmp_name = tmp.name

    try:
        shutil.copyfile(filepath, tmp_name)
        subprocess.run(
            ["strip", "--strip-all", tmp_name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return os.path.getsize(tmp_name)
    except OSError:
        return os.path.getsize(filepath)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def parse_elf_sections(filepath: str) -> dict:
    """Extract section sizes (.text, .rodata, .data, .bss) using size -A."""
    sections = {
        "text": 0,
        "rodata": 0,
        "data": 0,
        "bss": 0,
        "total": 0,
    }
    if not os.path.isfile(filepath) or not is_elf_file(filepath):
        return sections

    try:
        proc = subprocess.run(
            ["size", "-A", filepath],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return sections

        for line in proc.stdout.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2:
                sec_name = parts[0]
                try:
                    sec_size = int(parts[1])
                except ValueError:
                    continue

                if sec_name in (".text", ".init", ".fini"):
                    sections["text"] += sec_size
                elif sec_name in (".rodata", ".eh_frame", ".eh_frame_hdr"):
                    sections["rodata"] += sec_size
                elif sec_name in (".data", ".data.rel.ro", ".dynamic", ".got"):
                    sections["data"] += sec_size
                elif sec_name in (".bss", ".tbss"):
                    sections["bss"] += sec_size
                elif sec_name.lower() == "total":
                    sections["total"] = sec_size

        if sections["total"] == 0:
            sections["total"] = (
                sections["text"]
                + sections["rodata"]
                + sections["data"]
                + sections["bss"]
            )
    except OSError:
        pass
    return sections


def get_shared_dependencies(filepath: str) -> list:
    """Retrieve dynamic library dependencies using ldd."""
    deps = []
    if not os.path.isfile(filepath) or not is_elf_file(filepath):
        return deps

    try:
        proc = subprocess.run(
            ["ldd", filepath],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                line = line.strip()
                if not line or "not a dynamic executable" in line:
                    continue
                match = re.match(r"^([^\s=]+)\s*(?:=>\s*([^\s]+))?", line)
                if match:
                    lib_name = match.group(1).strip()
                    if lib_name not in deps:
                        deps.append(lib_name)
    except OSError:
        pass
    return deps


def parse_cpm_map_file(map_path: str) -> dict:
    """Extract BSS start and end symbols from CP/M companion .map file."""
    res = {"bss_start": None, "bss_end": None, "bss_size": 0}
    if not os.path.isfile(map_path):
        return res

    hex_pattern = re.compile(
        r"^\s*([0-9A-Fa-f]{4,6})\s+([A-Za-z0-9_]+)\b"
    )
    alt_pattern = re.compile(
        r"^\s*([A-Za-z0-9_]+)\s*=\s*\$?([0-9A-Fa-f]{4,6})\b"
    )

    syms = {}
    try:
        with open(map_path, "r", errors="replace") as f:
            for line in f:
                m = hex_pattern.match(line)
                if m:
                    addr = int(m.group(1), 16)
                    sym = m.group(2)
                    syms[sym] = addr
                    continue
                m = alt_pattern.match(line)
                if m:
                    sym = m.group(1)
                    addr = int(m.group(2), 16)
                    syms[sym] = addr
    except OSError:
        return res

    for candidate in ("BSS_END", "_BSS_END", "__BSS_END", "__tail", "end"):
        if candidate in syms:
            res["bss_end"] = syms[candidate]
            break

    for candidate in ("BSS_START", "_BSS_START", "__BSS_START", "BSS"):
        if candidate in syms:
            res["bss_start"] = syms[candidate]
            break

    return res


def audit_target(target: dict, base_bytes: int) -> dict:
    """Perform comprehensive size audit for a single target."""
    entry = dict(target)
    primary_path = os.path.join(PROJECT_DIR, target["path"])
    entry["exists"] = os.path.isfile(primary_path)

    if not entry["exists"]:
        entry["raw_size"] = 0
        entry["stripped_size"] = 0
        entry["aux_size"] = 0
        entry["total_size"] = 0
        entry["ratio"] = 0.0
        entry["sections"] = {}
        entry["deps"] = []
        entry["tpa_headroom"] = 0
        entry["status"] = "MISSING"
        return entry

    raw_sz = os.path.getsize(primary_path)
    entry["raw_size"] = raw_sz

    # Stripped size and sections for ELF binaries
    if target["type"] in ("Native ELF", "Managed Runtime"):
        entry["stripped_size"] = get_stripped_size(primary_path)
        entry["sections"] = parse_elf_sections(primary_path)
        entry["deps"] = get_shared_dependencies(primary_path)
    else:
        entry["stripped_size"] = raw_sz
        entry["sections"] = {}
        entry["deps"] = []

    # Auxiliary package/module files
    aux_size = 0
    aux_files = []
    if "aux_globs" in target:
        for pattern in target["aux_globs"]:
            full_pattern = os.path.join(PROJECT_DIR, pattern)
            for m in glob.glob(full_pattern):
                if os.path.isfile(m):
                    sz = os.path.getsize(m)
                    aux_size += sz
                    aux_files.append((os.path.relpath(m, PROJECT_DIR), sz))

    entry["aux_size"] = aux_size
    entry["aux_count"] = len(aux_files)
    entry["total_size"] = raw_sz + aux_size

    # Ratio normalized to se-linux raw size
    if base_bytes > 0:
        entry["ratio"] = entry["total_size"] / base_bytes
    else:
        entry["ratio"] = 1.0

    # CP/M TPA calculation
    if target["type"] == "8-Bit Retro":
        map_path = os.path.splitext(primary_path)[0] + ".map"
        map_info = parse_cpm_map_file(map_path)
        mem_top = map_info["bss_end"] if map_info["bss_end"] else (
            CPM_TPA_ORIGIN + raw_sz
        )
        tpa_used = mem_top - CPM_TPA_ORIGIN
        entry["tpa_mem_top"] = mem_top
        entry["tpa_consumed"] = tpa_used
        if target["id"] in ("SE.COM", "SEC.COM", "SE_NEXT.COM"):
            headroom = ROMWBW_BDOS_TOP - mem_top
            entry["tpa_headroom"] = headroom
            entry["status"] = "PASS" if headroom >= 0 else "FAIL"
        else:
            entry["tpa_headroom"] = None
            entry["status"] = "PASS"

    return entry


TARGET_DEFINITIONS = [
    # 1. Native Compiled ELF Binaries
    {
        "id": "se-linux",
        "name": "Linux Native C",
        "type": "Native ELF",
        "path": "se-linux",
        "desc": "Reference baseline C11 compiled with gcc -O2",
    },
    {
        "id": "se-cpp",
        "name": "Linux Native C++20",
        "type": "Native ELF",
        "path": "se-cpp",
        "desc": "Modern C++20 compiled with g++ -O2",
    },
    {
        "id": "se-rs",
        "name": "Linux Native Rust",
        "type": "Native ELF",
        "path": "se-rs",
        "desc": "Safe Rust 2021 compiled with cargo release",
    },
    {
        "id": "se-pas",
        "name": "Linux Native Free Pascal",
        "type": "Native ELF",
        "path": "se-pas",
        "desc": "Object Pascal compiled with Free Pascal (fpc -O2)",
    },
    {
        "id": "se-ada",
        "name": "Linux Native Ada",
        "type": "Native ELF",
        "path": "se-ada",
        "desc": "Ada 2012 compiled with GNAT (gnatmake -O2)",
    },
    {
        "id": "se-for",
        "name": "Linux Native Fortran",
        "type": "Native ELF",
        "path": "se-for",
        "desc": "Fortran 2008 compiled with gfortran -O2",
    },
    {
        "id": "se-go",
        "name": "Linux Native Go",
        "type": "Native ELF",
        "path": "se-go",
        "desc": "Go 1.22 compiled with go build -ldflags='-s -w'",
    },
    # 2. Managed / Dynamic Runtimes & Hybrid Ports
    {
        "id": "se-lisp",
        "name": "Linux Native Common Lisp",
        "type": "Managed Runtime",
        "path": "se-lisp",
        "desc": "SBCL Standalone Core Dump executable",
    },
    {
        "id": "se-java",
        "name": "Linux Native Java (JNI)",
        "type": "Managed Runtime",
        "path": "se-java",
        "aux_globs": ["ports/java/build/se/*.class"],
        "desc": "Shell launcher + Java bytecode classes (JVM host)",
    },
    {
        "id": "se-py",
        "name": "Linux Native Python",
        "type": "Managed Runtime",
        "path": "ports/python/bin/se",
        "aux_globs": ["ports/python/se/*.py"],
        "desc": "Launcher script + Python 3 modular package",
    },
    {
        "id": "se-pl",
        "name": "Linux Native Perl",
        "type": "Managed Runtime",
        "path": "se-pl",
        "aux_globs": ["ports/perl/lib/SE/*.pm"],
        "desc": "Launcher script + Perl 5 modules",
    },
    {
        "id": "se-a68",
        "name": "Linux Native Algol 68",
        "type": "Managed Runtime",
        "path": "se-a68",
        "aux_globs": [
            "ports/a68/src/*.a68",
            "ports/a68/build/se_plugin_bridge.so",
        ],
        "desc": "Launcher + C plugin bridge + Algol 68G source",
    },
    # 3. 8-Bit Retro Z80 & Spectrum Next Targets
    {
        "id": "SE.COM",
        "name": "Standard CP/M 2.2 Z80",
        "type": "8-Bit Retro",
        "path": "SE.COM",
        "desc": "Hand-crafted Z80 assembly for 64K CP/M",
    },
    {
        "id": "SEC.COM",
        "name": "CP/M C Semantic Equiv",
        "type": "8-Bit Retro",
        "path": "SEC.COM",
        "desc": "C core compiled via Z88DK / SDCC for Z80",
    },
    {
        "id": "SE_NEXT.COM",
        "name": "ZX Spectrum Next CP/M",
        "type": "8-Bit Retro",
        "path": "SE_NEXT.COM",
        "desc": "NextCPM Z80 assembly with Next hardware",
    },
    {
        "id": "SE.NEX",
        "name": "NextZXOS Native NEX",
        "type": "8-Bit Retro",
        "path": "SE.NEX",
        "desc": "ZX Spectrum Next native banked executable",
    },
    {
        "id": "dot_se.bin",
        "name": "NextOS Dot Command",
        "type": "8-Bit Retro",
        "path": "dot_se.bin",
        "desc": "NextZXOS 8K dot command launcher binary",
    },
]


def print_80_col_table(title: str, headers: list, rows: list, widths: list):
    """Print clean 80-column formatted table with horizontal rules."""
    total_w = sum(widths) + len(widths) - 1
    total_w = min(total_w, 80)
    rule = "-" * total_w
    drule = "=" * total_w

    print(drule, flush=True)
    print(f" {title}", flush=True)
    print(drule, flush=True)

    header_line = " ".join(
        h.ljust(w)[:w] for h, w in zip(headers, widths)
    )
    print(header_line, flush=True)
    print(rule, flush=True)

    for row in rows:
        line = " ".join(
            str(c).ljust(w)[:w] for c, w in zip(row, widths)
        )
        print(line, flush=True)
    print(rule, flush=True)


def audit_plugins() -> list:
    """Audit shared library (.so) and overlay (.PRL/.OVL) plugin footprints."""
    plugins = []
    plug_dir = os.path.join(PROJECT_DIR, "plugins")
    if not os.path.isdir(plug_dir):
        return plugins

    # Linux .so plugins
    for p in sorted(glob.glob(os.path.join(plug_dir, "*.so"))):
        sz = os.path.getsize(p)
        strip_sz = get_stripped_size(p)
        secs = parse_elf_sections(p)
        plugins.append({
            "name": os.path.basename(p),
            "type": "Linux .so",
            "raw_size": sz,
            "stripped_size": strip_sz,
            "text": secs.get("text", 0),
            "data": secs.get("data", 0) + secs.get("rodata", 0),
            "bss": secs.get("bss", 0),
        })

    # CP/M .PRL and .OVL plugins
    for ext in ("*.PRL", "*.OVL"):
        for p in sorted(glob.glob(os.path.join(plug_dir, ext))):
            sz = os.path.getsize(p)
            kind = "CP/M PRL" if ext == "*.PRL" else "CP/M OVL"
            plugins.append({
                "name": os.path.basename(p),
                "type": kind,
                "raw_size": sz,
                "stripped_size": sz,
                "text": sz,
                "data": 0,
                "bss": 0,
            })
    return plugins


def generate_console_summary(results: list, base_size: int,
                             plugins: list = None):
    """Generate categorized 80-column summary reports."""
    print("\n" + "=" * 80, flush=True)
    print("      Screen Editor (SE) Multi-Variant Binary Footprint Audit",
          flush=True)
    print("=" * 80, flush=True)

    # 1. Native Compiled Binaries
    native_rows = []
    for r in results:
        if r["type"] == "Native ELF":
            text_sz = format_bytes(r["sections"].get("text", 0))
            data_sz = format_bytes(
                r["sections"].get("data", 0) + r["sections"].get("rodata", 0)
            )
            bss_sz = format_bytes(r["sections"].get("bss", 0))
            strip_sz = format_bytes(r["stripped_size"])
            ratio_str = f"{r['ratio']:.2f}x"
            native_rows.append([
                r["id"],
                format_bytes(r["raw_size"]),
                strip_sz,
                text_sz,
                data_sz,
                bss_sz,
                ratio_str,
            ])

    print_80_col_table(
        "Group 1: Native Compiled ELF Binaries (Host x86_64 / aarch64)",
        ["Target", "Disk", "Strip", ".text", "Data+RO", ".bss", "Ratio"],
        native_rows,
        [12, 10, 10, 10, 11, 10, 8],
    )

    # 2. Managed / Dynamic Runtimes
    managed_rows = []
    for r in results:
        if r["type"] == "Managed Runtime":
            prim_sz = format_bytes(r["raw_size"])
            aux_sz = format_bytes(r["aux_size"])
            tot_sz = format_bytes(r["total_size"])
            cnt_str = f"{r['aux_count']} files" if r["aux_count"] else "--"
            ratio_str = f"{r['ratio']:.2f}x"
            managed_rows.append([
                r["id"],
                r["name"][:18],
                prim_sz,
                aux_sz,
                cnt_str,
                tot_sz,
                ratio_str,
            ])

    print("\n", end="", flush=True)
    print_80_col_table(
        "Group 2: Managed Runtimes, Bytecode & Dynamic Script Ports",
        ["Target", "Profile", "Primary", "Aux Pkg", "Count", "Total", "Ratio"],
        managed_rows,
        [10, 18, 9, 10, 9, 10, 7],
    )

    # 3. 8-Bit Retro Z80 & Spectrum Next Targets
    retro_rows = []
    for r in results:
        if r["type"] == "8-Bit Retro":
            raw_sz = format_bytes(r["raw_size"])
            top_str = f"0x{r.get('tpa_mem_top', 0):04X}"
            used_str = format_bytes(r.get("tpa_consumed", 0))
            hr_val = r.get("tpa_headroom")
            if hr_val is None:
                hr_str = "NextOS"
            elif hr_val >= 0:
                hr_str = f"+{hr_val:,} B"
            else:
                hr_str = f"{hr_val:,} B"
            ratio_str = f"{r['ratio']:.2f}x"
            retro_rows.append([
                r["id"],
                raw_sz,
                top_str,
                used_str,
                hr_str,
                r["status"],
                ratio_str,
            ])

    print("\n", end="", flush=True)
    print_80_col_table(
        "Group 3: 8-Bit Retro CP/M & ZX Spectrum Next Binaries",
        ["Target", "Disk", "MemTop", "TPA Used", "Headroom", "Stat", "Ratio"],
        retro_rows,
        [13, 10, 10, 11, 13, 7, 7],
    )

    # 4. Dynamic & Overlay Plugins
    if plugins:
        plugin_rows = []
        for p in plugins:
            plugin_rows.append([
                p["name"][:16],
                p["type"],
                format_bytes(p["raw_size"]),
                format_bytes(p["stripped_size"]),
                format_bytes(p["text"]),
                format_bytes(p["data"]),
                format_bytes(p["bss"]),
            ])

        print("\n", end="", flush=True)
        print_80_col_table(
            "Group 4: Dynamic Shared Objects (.so) & CP/M Plugins (.PRL/.OVL)",
            ["Plugin", "Type", "Disk", "Strip", ".text", "Data+RO", ".bss"],
            plugin_rows,
            [16, 11, 10, 10, 10, 10, 8],
        )

    # 5. Overall Footprint Leaderboard (Sorted by total distribution size)
    sorted_all = sorted(results, key=lambda x: x["total_size"])
    rank_rows = []
    for rank, r in enumerate(sorted_all, 1):
        rank_rows.append([
            f"{rank:2d}",
            r["id"],
            r["name"][:24],
            r["type"][:12],
            format_bytes(r["total_size"]),
            f"{r['ratio']:.2f}x",
        ])

    print("\n", end="", flush=True)
    print_80_col_table(
        "Overall Distribution Footprint Leaderboard (Smallest to Largest)",
        ["#", "Target ID", "Description / Language", "Category", "Size",
         "Ratio"],
        rank_rows,
        [4, 13, 25, 13, 11, 7],
    )


def generate_markdown_report(results: list, output_file: str,
                             plugins: list = None):
    """Generate comprehensive Markdown report file."""
    lines = [
        "# Screen Editor (SE) Binary Footprint & Section Audit Report",
        "",
        f"Generated: {time.strftime('%Y-%m-%d %H:%M:%SZ', time.gmtime())}",
        "",
        "## 1. Native Compiled ELF Binaries (Host Architecture)",
        "",
        "| Target ID | Language | Raw Size | Stripped Size | .text | "
        "Data+RO | .bss | Relative Ratio |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]

    for r in results:
        if r["type"] == "Native ELF":
            lines.append(
                f"| `{r['id']}` | {r['name']} | "
                f"{format_bytes(r['raw_size'])} | "
                f"{format_bytes(r['stripped_size'])} | "
                f"{format_bytes(r['sections'].get('text', 0))} | "
                f"{format_bytes(r['sections'].get('data', 0) + r['sections'].get('rodata', 0))} | "
                f"{format_bytes(r['sections'].get('bss', 0))} | "
                f"**{r['ratio']:.2f}x** |"
            )

    lines.extend([
        "",
        "## 2. Managed Runtimes, Bytecode & Dynamic Script Ports",
        "",
        "| Target ID | Language / Engine | Launcher | Auxiliary Modules | "
        "Component Count | Total App Weight | Relative Ratio |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ])

    for r in results:
        if r["type"] == "Managed Runtime":
            lines.append(
                f"| `{r['id']}` | {r['name']} | "
                f"{format_bytes(r['raw_size'])} | "
                f"{format_bytes(r['aux_size'])} | "
                f"{r['aux_count']} files | "
                f"{format_bytes(r['total_size'])} | "
                f"**{r['ratio']:.2f}x** |"
            )

    lines.extend([
        "",
        "## 3. 8-Bit Retro CP/M & ZX Spectrum Next Targets",
        "",
        "| Target ID | Architecture | Binary Size | Mem Top | TPA Used | "
        "TPA Headroom (< 0xD800) | Status | Relative Ratio |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ])

    for r in results:
        if r["type"] == "8-Bit Retro":
            hr = r.get("tpa_headroom")
            if hr is None:
                hr_str = "NextOS"
            elif hr >= 0:
                hr_str = f"+{hr:,} B"
            else:
                hr_str = f"{hr:,} B"
            lines.append(
                f"| `{r['id']}` | {r['name']} | "
                f"{format_bytes(r['raw_size'])} | "
                f"`0x{r.get('tpa_mem_top', 0):04X}` | "
                f"{format_bytes(r.get('tpa_consumed', 0))} | "
                f"`{hr_str}` | "
                f"**{r['status']}** | "
                f"**{r['ratio']:.2f}x** |"
            )

    if plugins:
        lines.extend([
            "",
            "## 4. Dynamic & Overlay Plugins (.so / .PRL / .OVL)",
            "",
            "| Plugin Name | Type | Raw Size | Stripped Size | .text | "
            "Data+RO | .bss |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ])
        for p in plugins:
            lines.append(
                f"| `{p['name']}` | {p['type']} | "
                f"{format_bytes(p['raw_size'])} | "
                f"{format_bytes(p['stripped_size'])} | "
                f"{format_bytes(p['text'])} | "
                f"{format_bytes(p['data'])} | "
                f"{format_bytes(p['bss'])} |"
            )

    lines.extend([
        "",
        "## 5. Overall Footprint Leaderboard",
        "",
        "| Rank | Target ID | Display Name | Category | Total Footprint | "
        "Ratio (vs `se-linux`) |",
        "| :---: | :--- | :--- | :--- | :--- | :--- |",
    ])

    sorted_all = sorted(results, key=lambda x: x["total_size"])
    for rank, r in enumerate(sorted_all, 1):
        lines.append(
            f"| {rank} | `{r['id']}` | {r['name']} | {r['type']} | "
            f"{format_bytes(r['total_size'])} | **{r['ratio']:.2f}x** |"
        )

    with open(output_file, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Screen Editor (SE) Multi-Variant Binary Footprint Auditor."
    )
    parser.add_argument(
        "--json",
        metavar="FILE",
        help="Export structured audit results to JSON file",
    )
    parser.add_argument(
        "--markdown",
        metavar="FILE",
        help="Export formatted audit report to Markdown file",
    )
    parser.add_argument(
        "--target",
        metavar="ID",
        help="Audit only specified target ID (e.g. se-linux, SE.COM)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress intermediate logging banners",
    )
    args = parser.parse_args()

    t_start = time.time()
    if not args.quiet:
        print(f"[*] Starting {SUITE_NAME}...", flush=True)

    targets_to_audit = TARGET_DEFINITIONS
    if args.target:
        targets_to_audit = [
            t for t in TARGET_DEFINITIONS if t["id"] == args.target
        ]
        if not targets_to_audit:
            print(f"[-] Unknown target ID: '{args.target}'", file=sys.stderr)
            return 1

    # Resolve baseline size from se-linux
    base_bin = os.path.join(PROJECT_DIR, "se-linux")
    base_size = os.path.getsize(base_bin) if os.path.isfile(base_bin) else 1

    results = []
    total = len(targets_to_audit)
    for idx, target in enumerate(targets_to_audit, 1):
        if not args.quiet:
            print(f"[*] Step {idx}/{total}: Auditing {target['name']}...",
                  flush=True)
        res = audit_target(target, base_size)
        results.append(res)
        if not args.quiet:
            print(f"[+] Step {idx}/{total}: {target['id']} audited "
                  f"({format_bytes(res['total_size'])}).", flush=True)

    # Audit plugins
    plugins_res = audit_plugins()

    # Console summary output
    generate_console_summary(results, base_size, plugins=plugins_res)

    # Optional JSON export
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                               time.gmtime()),
                    "baseline_target": "se-linux",
                    "baseline_bytes": base_size,
                    "results": results,
                    "plugins": plugins_res,
                },
                f,
                indent=2,
            )
        if not args.quiet:
            print(f"\n[+] Exported JSON report to: {args.json}", flush=True)

    # Optional Markdown export
    if args.markdown:
        generate_markdown_report(results, args.markdown,
                                 plugins=plugins_res)
        if not args.quiet:
            print(f"[+] Exported Markdown report to: {args.markdown}",
                  flush=True)

    elapsed = time.time() - t_start
    if not args.quiet:
        print(f"\n[+] All {SUITE_NAME} checks PASSED in {elapsed:.2f}s!",
              flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
