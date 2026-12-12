#!/usr/bin/env python3
"""
tools/plugin_versions.py - SE Plugin Version Registry Parser & Generator

Reads and validates plugins/VERSIONS.TXT (separate [cpm] and [linux] sections),
generates C/Z80 build-time version headers, and provides version bump helpers.
"""

import argparse
import datetime
import os
import re
import struct
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PLUGINS_DIR = os.path.join(REPO_ROOT, "plugins")
DEFAULT_REGISTRY = os.path.join(DEFAULT_PLUGINS_DIR, "VERSIONS.TXT")
DEFAULT_C_HEADER = os.path.join(DEFAULT_PLUGINS_DIR, "plugin_versions.h")
DEFAULT_ASM_INC = os.path.join(DEFAULT_PLUGINS_DIR, "plugin_versions.inc")
DEFAULT_VER_GEN_DIR = os.path.join(DEFAULT_PLUGINS_DIR, "ver_gen")

HDR_MIN_SIZE = 256
HDR_VER_OFFSET = 0x20
HDR_VER_DATE_OFFSET = 0x24
HDR_VER_DATE_LEN = 12
VER_FLAG_PRESENT = 0x01
ELF_VER_SECTION = b".se_version"
LEA_RIP_RE = re.compile(
    r"lea\s+0x[0-9a-fA-F]+\(%rip\),%rax\s+#\s+([0-9a-fA-F]+)"
)
AARCH64_ADRP_RE = re.compile(r"\badrp\s+x0,\s*(?:0x)?([0-9a-fA-F]+)")
AARCH64_ADD_RE = re.compile(r"\badd\s+x0,\s*x0,\s*#0x([0-9a-fA-F]+)")
AARCH64_ADR_RE = re.compile(r"\badr\s+x0,\s*(?:0x)?([0-9a-fA-F]+)")

VALID_SECTIONS = ("cpm", "linux")
PLUGIN_ID_RE = re.compile(r"^[A-Z0-9_$-]{1,8}$")
SEMVER_RE = re.compile(r"^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$")
DATE_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})$")

EXPECTED_CPM_PLUGINS = (
    "ASMCONV", "BEAUTIFY", "BIGPLUG", "CPNET", "DIFF", "FATFS", "FILEMGR",
    "GIT", "HALFPLUG", "HELP", "HELPNEXT", "HIBERN", "MARKDOWN", "MIDPLUG",
    "NEXTFS", "PLUGIN", "ROT13", "SECZ80", "TERM", "WORDCNT", "Z80ASM",
    "Z80DBG",
)

EXPECTED_LINUX_PLUGINS = (
    "ASMCONV", "BEAUTIFY", "FILEMGR", "MARKDOWN", "ROT13", "WORDCNT",
    "Z80ASM",
)


def parse_semver(ver_str):
    """Parses 'MAJOR.MINOR.PATCH' into (major, minor, patch) ints in 0..255."""
    m = SEMVER_RE.match(ver_str.strip())
    if not m:
        raise ValueError(f"Invalid semantic version: {ver_str!r}")
    parts = tuple(int(x) for x in m.groups())
    for val in parts:
        if not (0 <= val <= 255):
            raise ValueError(
                f"Version component {val} out of uint8 range (0..255) "
                f"in {ver_str!r}"
            )
    return parts


def validate_date(date_str):
    """Validates ISO-8601 date string YYYY-MM-DD."""
    m = DATE_RE.match(date_str.strip())
    if not m:
        raise ValueError(f"Invalid ISO-8601 date: {date_str!r}")
    year, month, day = (int(x) for x in m.groups())
    datetime.date(year, month, day)
    return date_str.strip()


def load_registry(path=DEFAULT_REGISTRY):
    """
    Loads plugins/VERSIONS.TXT and returns:
      {
        "cpm":   { "NAME": { "major": int, "minor": int, "patch": int,
                             "version": "X.Y.Z", "date": "YYYY-MM-DD" }, ... },
        "linux": { ... },
      }
    """
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Plugin version registry not found: {path}")

    reg = {sec: {} for sec in VALID_SECTIONS}
    cur_sec = None

    with open(path, "r", encoding="ascii") as fp:
        for lineno, raw_line in enumerate(fp, 1):
            line = raw_line.strip()
            if not line or line.startswith("#") or line.startswith(";"):
                continue
            if line.startswith("[") and line.endswith("]"):
                sec = line[1:-1].strip().lower()
                if sec not in VALID_SECTIONS:
                    raise ValueError(
                        f"{path}:{lineno}: unknown section [{sec}] "
                        f"(expected [cpm] or [linux])"
                    )
                cur_sec = sec
                continue
            if cur_sec is None:
                raise ValueError(
                    f"{path}:{lineno}: entry outside [cpm]/[linux] section: "
                    f"{line!r}"
                )
            if "=" not in line:
                raise ValueError(
                    f"{path}:{lineno}: expected 'NAME = X.Y.Z YYYY-MM-DD', "
                    f"got {line!r}"
                )
            lhs, rhs = line.split("=", 1)
            name = lhs.strip().upper()
            if not PLUGIN_ID_RE.match(name):
                raise ValueError(
                    f"{path}:{lineno}: invalid plugin ID {name!r}"
                )
            if name in reg[cur_sec]:
                raise ValueError(
                    f"{path}:{lineno}: duplicate [{cur_sec}] entry {name!r}"
                )
            tokens = rhs.split()
            if len(tokens) != 2:
                raise ValueError(
                    f"{path}:{lineno}: expected '<X.Y.Z> <YYYY-MM-DD>', "
                    f"got {rhs.strip()!r}"
                )
            maj, mn, pat = parse_semver(tokens[0])
            date_str = validate_date(tokens[1])
            reg[cur_sec][name] = {
                "major": maj,
                "minor": mn,
                "patch": pat,
                "version": f"{maj}.{mn}.{pat}",
                "date": date_str,
            }

    return reg


def lookup_version(name, section="cpm", path=DEFAULT_REGISTRY):
    """Returns version dict for plugin `name` in section 'cpm' or 'linux'."""
    reg = load_registry(path)
    sec = section.lower()
    if sec not in reg:
        raise ValueError(f"Unknown section: {section!r}")
    key = name.strip().upper()
    if key not in reg[sec]:
        raise KeyError(
            f"Plugin {key!r} not registered under [{sec}] in {path}"
        )
    return reg[sec][key]


def check_registry(path=DEFAULT_REGISTRY):
    """Validates registry structure and completeness against known plugins."""
    reg = load_registry(path)
    errors = []

    for name in EXPECTED_CPM_PLUGINS:
        if name not in reg["cpm"]:
            errors.append(f"Missing [cpm] plugin entry: {name}")
    for name in EXPECTED_LINUX_PLUGINS:
        if name not in reg["linux"]:
            errors.append(f"Missing [linux] plugin entry: {name}")

    return reg, errors


def generate_c_header(reg, out_path=DEFAULT_C_HEADER):
    """Generates plugins/plugin_versions.h with separate CPM & LINUX macros."""
    lines = [
        "/* Auto-generated from plugins/VERSIONS.TXT - do not edit manually */",
        "#ifndef SE_PLUGIN_VERSIONS_H",
        "#define SE_PLUGIN_VERSIONS_H",
        "",
    ]
    for sec, pfx in (("cpm", "SE_CPM_PLUG_VER"), ("linux", "SE_LNX_PLUG_VER")):
        lines.append(f"/* [{sec}] plugin versions */")
        for name in sorted(reg[sec].keys()):
            e = reg[sec][name]
            lines.append(f"#define {pfx}_{name}_MAJ  {e['major']}")
            lines.append(f"#define {pfx}_{name}_MIN  {e['minor']}")
            lines.append(f"#define {pfx}_{name}_PAT  {e['patch']}")
            lines.append(
                f"#define {pfx}_{name}_STR  \"{e['version']}\""
            )
            lines.append(
                f"#define {pfx}_{name}_DATE \"{e['date']}\""
            )
        lines.append("")
    lines.append("#endif /* SE_PLUGIN_VERSIONS_H */")
    content = "\n".join(lines) + "\n"
    _write_if_changed(out_path, content)
    return out_path


def generate_asm_inc(reg, out_path=DEFAULT_ASM_INC,
                     ver_gen_dir=DEFAULT_VER_GEN_DIR):
    """
    Generates plugins/plugin_versions.inc (EQU constants) and per-plugin
    inline Z80 string snippets under plugins/ver_gen/ for About dialogs.
    """
    lines = [
        "; Auto-generated from plugins/VERSIONS.TXT - do not edit manually",
        "",
    ]
    os.makedirs(ver_gen_dir, exist_ok=True)
    for name in sorted(reg["cpm"].keys()):
        e = reg["cpm"][name]
        lines.append(f"VER_{name}_MAJ\tEQU\t{e['major']}")
        lines.append(f"VER_{name}_MIN\tEQU\t{e['minor']}")
        lines.append(f"VER_{name}_PAT\tEQU\t{e['patch']}")
        low = name.lower()
        ver_raw = e["version"]
        ver_pad6 = f"{ver_raw:<6}"[:6]
        _write_if_changed(
            os.path.join(ver_gen_dir, f"ver_{low}.inc"),
            f"\tDB\t\"{ver_pad6}\"\n",
        )
        _write_if_changed(
            os.path.join(ver_gen_dir, f"ver_{low}_raw.inc"),
            f"\tDB\t\"{ver_raw}\"\n",
        )
        _write_if_changed(
            os.path.join(ver_gen_dir, f"date_{low}.inc"),
            f"\tDB\t\"{e['date']}\"\n",
        )
    content = "\n".join(lines) + "\n"
    _write_if_changed(out_path, content)
    return out_path


def _write_if_changed(path, content):
    """Writes UTF-8/ASCII LF file only when contents differ (make-friendly)."""
    raw = content.encode("ascii")
    if os.path.isfile(path):
        with open(path, "rb") as fp:
            if fp.read() == raw:
                return
    with open(path, "wb") as fp:
        fp.write(raw)


def bump_version(section, name, part, path=DEFAULT_REGISTRY, date_str=None):
    """Bumps major/minor/patch for a plugin entry and updates its date."""
    sec = section.lower()
    if sec not in VALID_SECTIONS:
        raise ValueError(f"Invalid section {section!r} (use cpm or linux)")
    key = name.strip().upper()
    if part not in ("major", "minor", "patch"):
        raise ValueError(f"Invalid bump part {part!r}")
    reg = load_registry(path)
    if key not in reg[sec]:
        raise KeyError(f"Plugin {key!r} not found under [{sec}] in {path}")

    entry = reg[sec][key]
    maj, mn, pat = entry["major"], entry["minor"], entry["patch"]
    if part == "major":
        maj, mn, pat = maj + 1, 0, 0
    elif part == "minor":
        mn, pat = mn + 1, 0
    else:
        pat = pat + 1
    if max(maj, mn, pat) > 255:
        raise ValueError("Bumped version component exceeds uint8 limit (255)")

    new_ver = f"{maj}.{mn}.{pat}"
    new_date = validate_date(
        date_str or datetime.date.today().isoformat()
    )

    with open(path, "r", encoding="ascii") as fp:
        src_lines = fp.readlines()

    out_lines = []
    cur_sec = None
    replaced = False
    for raw_line in src_lines:
        stripped = raw_line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            cur_sec = stripped[1:-1].strip().lower()
            out_lines.append(raw_line)
            continue
        if (cur_sec == sec and "=" in stripped
                and not stripped.startswith("#")):
            lhs = stripped.split("=", 1)[0].strip().upper()
            if lhs == key:
                out_lines.append(f"{key:<8} = {new_ver:<6} {new_date}\n")
                replaced = True
                continue
        out_lines.append(raw_line)

    if not replaced:
        raise RuntimeError(f"Failed to locate [{sec}] {key} in {path}")

    with open(path, "wb") as fp:
        fp.write("".join(out_lines).encode("ascii"))
    return entry["version"], new_ver, new_date


def inspect_cpm_binary(path):
    """Reads version and ISO date from a CP/M .PRL/.OVL 256-byte header."""
    if not os.path.isfile(path):
        return None, None, "MISSING"
    with open(path, "rb") as fp:
        hdr = fp.read(HDR_MIN_SIZE)
    if len(hdr) < HDR_MIN_SIZE:
        return None, None, "UNVER"
    maj, mn, pat, flags = struct.unpack_from("<BBBB", hdr, HDR_VER_OFFSET)
    if not (flags & VER_FLAG_PRESENT):
        return None, None, "UNVER"
    raw_date = hdr[HDR_VER_DATE_OFFSET:HDR_VER_DATE_OFFSET + HDR_VER_DATE_LEN]
    date_str = raw_date.split(b"\x00", 1)[0].decode("ascii", "replace").strip()
    return f"{maj}.{mn}.{pat}", date_str, "PRESENT"


def _elf64_read_section(data, section_name):
    """Reads raw bytes of a named ELF64 section without executing code."""
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4] != 2:
        return None
    if data[5] == 1:
        endian = "<"
    elif data[5] == 2:
        endian = ">"
    else:
        return None
    e_shoff = struct.unpack_from(endian + "Q", data, 40)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(
        endian + "HHH", data, 58
    )
    if (e_shoff == 0 or e_shentsize < 64 or e_shnum == 0
            or e_shstrndx >= e_shnum):
        return None
    if e_shoff + e_shnum * e_shentsize > len(data):
        return None
    str_hdr = e_shoff + e_shstrndx * e_shentsize
    str_off, str_sz = struct.unpack_from(endian + "QQ", data, str_hdr + 24)
    if str_off + str_sz > len(data):
        return None
    shstrtab = data[str_off:str_off + str_sz]
    for idx in range(e_shnum):
        off = e_shoff + idx * e_shentsize
        sh_name = struct.unpack_from(endian + "I", data, off)[0]
        if sh_name >= len(shstrtab):
            continue
        nul = shstrtab.find(b"\x00", sh_name)
        if nul == -1:
            continue
        if shstrtab[sh_name:nul] == section_name:
            sh_off, sh_sz = struct.unpack_from(endian + "QQ", data, off + 24)
            if sh_off + sh_sz <= len(data):
                return data[sh_off:sh_off + sh_sz]
            return None
    return None


def _extract_version_vaddr(disasm_stdout):
    """Extracts version string vaddr from x86-64 or AArch64 disassembly."""
    m = LEA_RIP_RE.search(disasm_stdout)
    if m:
        return int(m.group(1), 16)
    m_adrp = AARCH64_ADRP_RE.search(disasm_stdout)
    if m_adrp:
        page = int(m_adrp.group(1), 16)
        m_add = AARCH64_ADD_RE.search(disasm_stdout, m_adrp.end())
        off = int(m_add.group(1), 16) if m_add else 0
        return page + off
    m_adr = AARCH64_ADR_RE.search(disasm_stdout)
    if m_adr:
        return int(m_adr.group(1), 16)
    return None


def _elf64_vaddr_to_offset(data, vaddr):
    """Maps an ELF64 virtual address to file offset via PT_LOAD headers."""
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4] != 2:
        return None
    e_phoff = struct.unpack_from("<Q", data, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 54)
    for idx in range(e_phnum):
        off = e_phoff + idx * e_phentsize
        if off + 56 > len(data):
            break
        p_type = struct.unpack_from("<I", data, off)[0]
        if p_type != 1:
            continue
        p_offset, p_vaddr, _, p_filesz = struct.unpack_from(
            "<QQQQ", data, off + 8
        )
        if p_vaddr <= vaddr < p_vaddr + p_filesz:
            return p_offset + (vaddr - p_vaddr)
    return None


def inspect_linux_so(path, plugin_name):
    """Reads version string from a Linux .so without dlopen/execution."""
    if not os.path.isfile(path):
        return None, "MISSING"
    with open(path, "rb") as fp:
        data = fp.read()

    # 1. Primary: architecture-independent ELF .se_version section
    sec_bytes = _elf64_read_section(data, ELF_VER_SECTION)
    if sec_bytes:
        ver = sec_bytes.split(b"\x00", 1)[0].decode("ascii", "replace").strip()
        if SEMVER_RE.match(ver):
            return ver, "PRESENT"

    # 2. Fallback: read-only ELF extraction from se_plugin_get_version()
    res = subprocess.run(
        ["objdump", "-d", "--disassemble=se_plugin_get_version", path],
        capture_output=True, text=True, check=False,
    )
    if res.returncode == 0:
        vaddr = _extract_version_vaddr(res.stdout)
        if vaddr is not None:
            foff = _elf64_vaddr_to_offset(data, vaddr)
            if foff is not None and foff < len(data):
                end = data.find(b"\x00", foff, foff + 32)
                if end != -1:
                    ver = data[foff:end].decode("ascii", "replace").strip()
                    if SEMVER_RE.match(ver):
                        return ver, "PRESENT"

    # 3. Last-resort fallback: exported symbol + About version tag in .rodata
    nm = subprocess.run(
        ["nm", "-D", "--defined-only", path],
        capture_output=True, text=True, check=False,
    )
    if nm.returncode == 0 and "se_plugin_get_version" in nm.stdout:
        pat = re.compile(
            rf"{re.escape(plugin_name)}\.SO\s+v([0-9]+\.[0-9]+\.[0-9]+)"
            .encode("ascii")
        )
        hit = pat.search(data)
        if hit:
            return hit.group(1).decode("ascii"), "PRESENT"
    return None, "UNVER"


def _find_cpm_binary(plugins_dir, name):
    for ext in (".PRL", ".OVL"):
        cand = os.path.join(plugins_dir, f"{name}{ext}")
        if os.path.isfile(cand):
            return cand, f"{name}{ext}"
    return None, f"{name}.PRL"


def print_binary_summary(reg, target="all", plugins_dir=DEFAULT_PLUGINS_DIR):
    """Prints 80-column built binary version table(s); returns error count."""
    failures = 0

    if target in ("cpm", "all"):
        names = sorted(reg["cpm"].keys())
        print(f"=== Built CP/M Plugin Versions ({len(names)}) ===")
        print("+--------------+---------+------------+---------+--------+")
        print("| Binary       | Bin Ver | Bin Date   | Reg Ver | Status |")
        print("+--------------+---------+------------+---------+--------+")
        for name in names:
            exp = reg["cpm"][name]
            fpath, fname = _find_cpm_binary(plugins_dir, name)
            if fpath is None:
                bver, bdate, state = "--", "--", "MISSING"
                failures += 1
            else:
                ver, dt, st = inspect_cpm_binary(fpath)
                if st != "PRESENT":
                    bver, bdate, state = "--", "--", st
                    failures += 1
                elif ver == exp["version"] and dt == exp["date"]:
                    bver, bdate, state = ver, dt, "OK"
                else:
                    bver, bdate, state = ver, dt or "--", "STALE"
                    failures += 1
            print(
                f"| {fname:<12} | {bver:<7} | {bdate:<10} | "
                f"{exp['version']:<7} | {state:<6} |"
            )
        print("+--------------+---------+------------+---------+--------+")

    if target in ("linux", "all"):
        names = sorted(reg["linux"].keys())
        print(f"=== Built Linux Plugin Versions ({len(names)}) ===")
        print("+--------------+---------+------------+---------+--------+")
        print("| Binary       | Bin Ver | Reg Date   | Reg Ver | Status |")
        print("+--------------+---------+------------+---------+--------+")
        for name in names:
            exp = reg["linux"][name]
            fname = f"{name.lower()}.so"
            fpath = os.path.join(plugins_dir, fname)
            ver, st = inspect_linux_so(fpath, name)
            if st == "MISSING":
                bver, state = "--", "MISSING"
                failures += 1
            elif st != "PRESENT":
                bver, state = "--", "UNVER"
                failures += 1
            elif ver == exp["version"]:
                bver, state = ver, "OK"
            else:
                bver, state = ver, "STALE"
                failures += 1
            print(
                f"| {fname:<12} | {bver:<7} | {exp['date']:<10} | "
                f"{exp['version']:<7} | {state:<6} |"
            )
        print("+--------------+---------+------------+---------+--------+")

    return failures


def print_table(reg):
    """Prints formatted 80-column registry tables for [cpm] and [linux]."""
    for sec in VALID_SECTIONS:
        title = "CP/M (.PRL/.OVL)" if sec == "cpm" else "Linux (.so)"
        print(f"=== Plugin Versions: {title} ({len(reg[sec])}) ===")
        print("+----------+----------+------------+")
        print("| Plugin   | Version  | Date       |")
        print("+----------+----------+------------+")
        for name in sorted(reg[sec].keys()):
            e = reg[sec][name]
            print(f"| {name:<8} | {e['version']:<8} | {e['date']:<10} |")
        print("+----------+----------+------------+")


def main():
    parser = argparse.ArgumentParser(
        description="SE Plugin Version Registry validator and generator."
    )
    parser.add_argument(
        "-r", "--registry", default=DEFAULT_REGISTRY,
        help="Path to VERSIONS.TXT registry"
    )
    parser.add_argument(
        "--list", action="store_true",
        help="Print formatted tables of registered plugin versions"
    )
    parser.add_argument(
        "--check", action="store_true",
        help="Validate registry syntax and completeness"
    )
    parser.add_argument(
        "--gen-headers", action="store_true",
        help="Generate plugins/plugin_versions.h and .inc"
    )
    parser.add_argument(
        "--c-header", default=DEFAULT_C_HEADER,
        help="Output path for generated C header"
    )
    parser.add_argument(
        "--asm-inc", default=DEFAULT_ASM_INC,
        help="Output path for generated Z80 assembly include"
    )
    parser.add_argument(
        "--bump", nargs=3, metavar=("SECTION", "PLUGIN", "PART"),
        help="Bump version: <cpm|linux> <PLUGIN> <major|minor|patch>"
    )
    parser.add_argument(
        "--date", default=None,
        help="Explicit YYYY-MM-DD date for --bump (default: today)"
    )
    parser.add_argument(
        "--summary", nargs="?", const="all",
        choices=("cpm", "linux", "all"),
        help="Inspect built plugin binaries and print version table"
    )
    parser.add_argument(
        "--plugins-dir", default=DEFAULT_PLUGINS_DIR,
        help="Directory containing built .PRL/.OVL/.so binaries"
    )

    args = parser.parse_args()

    if args.bump:
        sec, plugin, part = args.bump
        old_v, new_v, new_d = bump_version(
            sec, plugin, part, path=args.registry, date_str=args.date
        )
        print(f"[+] Bumped [{sec}] {plugin.upper()}: "
              f"{old_v} -> {new_v} ({new_d})")
        return 0

    reg, errors = check_registry(args.registry)
    if args.check:
        if errors:
            for err in errors:
                print(f"[-] {err}", file=sys.stderr)
            return 1
        print(f"[+] Registry check PASSED: {len(reg['cpm'])} [cpm] and "
              f"{len(reg['linux'])} [linux] plugins verified.")

    if args.gen_headers:
        c_p = generate_c_header(reg, out_path=args.c_header)
        a_p = generate_asm_inc(reg, out_path=args.asm_inc)
        print(f"[+] Generated {c_p}")
        print(f"[+] Generated {a_p}")

    if args.summary:
        fails = print_binary_summary(
            reg, target=args.summary, plugins_dir=args.plugins_dir
        )
        return 1 if fails else 0

    if args.list or not (args.check or args.gen_headers):
        print_table(reg)

    return 0


if __name__ == "__main__":
    sys.exit(main())
